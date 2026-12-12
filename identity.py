"""Email verification and Firebase Email/Password authentication."""

import hashlib
import hmac
import os
import re
import secrets
import threading
import time

import httpx
from fastapi import HTTPException
from firebase_admin import auth, get_app, initialize_app

from settings import db, key

_lock = threading.Lock()
_otp_key = hmac.digest(key.read_bytes(), b"studio-registration-v1", "sha256")


def firebase():
    project = os.getenv("FIREBASE_PROJECT_ID")
    if (
        not project
        or not os.getenv("FIREBASE_API_KEY")
        or os.getenv("FIREBASE_AUTH_EMULATOR_HOST")
    ):
        raise HTTPException(503, "Configure Firebase Email/Password on the server.")
    with _lock:
        try:
            return get_app()
        except ValueError:
            return initialize_app(options={"projectId": project, "httpTimeout": 12})


def send_email(email, code):
    sender = os.getenv("OTP_FROM_EMAIL")
    api_key = os.getenv("RESEND_API_KEY")
    if not sender or not api_key:
        raise HTTPException(
            503, "Email verification needs a sender and Resend API key."
        )
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": "Bearer " + api_key},
            json={
                "from": sender,
                "to": [email],
                "subject": "Verify your Cruxhub email",
                "text": f"Your Cruxhub verification code is {code}. It expires in 10 minutes. Do not share it. If you did not request this, ignore this email.",
            },
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(
            503, "Could not send the code. Check the email sender setup and retry."
        )


def signature(challenge, email, password, code):
    payload = "\0".join([challenge, email, password, code]).encode()
    return hmac.digest(_otp_key, payload, "sha256")


def issue(email, password):
    now = time.time()
    code = f"{secrets.randbelow(1000000):06d}"
    challenge = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("begin immediate")
        c.execute("delete from email_codes where created<=?", (now - 600,))
        c.execute("delete from email_sends where sent<=?", (now - 3600,))
        count, last = c.execute(
            "select count(*),max(sent) from email_sends where email=?", (email,)
        ).fetchone()
        if count >= 5 or (last and now - last < 60):
            raise HTTPException(
                429, "Wait one minute between codes. Limit 5 codes per email per hour."
            )
        if (
            c.execute(
                "select count(*) from email_sends where sent>?", (now - 60,)
            ).fetchone()[0]
            >= 30
        ):
            raise HTTPException(429, "Email limit reached. Try later.")
        c.execute("insert into email_sends values(?,?)", (email, now))
        c.execute(
            "insert or replace into email_codes values(?,?,?,?,5)",
            (email, challenge, signature(challenge, email, password, code), now),
        )
    try:
        send_email(email, code)
    except Exception:
        with db() as c:
            c.execute("delete from email_codes where challenge=?", (challenge,))
        raise
    return challenge


def consume(email, password, challenge, code):
    valid = False
    with db() as c:
        c.execute("begin immediate")
        row = c.execute(
            "select * from email_codes where email=? and challenge=? and created>?",
            (email, challenge, time.time() - 600),
        ).fetchone()
        if row:
            valid = hmac.compare_digest(
                row["signature"], signature(challenge, email, password, code)
            )
            if valid or row["remaining"] <= 1:
                c.execute("delete from email_codes where email=?", (email,))
            else:
                c.execute(
                    "update email_codes set remaining=remaining-1 where email=?",
                    (email,),
                )
    if not valid:
        raise HTTPException(
            403, "Incorrect or expired code. Request a new one after five attempts."
        )


def sign_in(email, password):
    app = firebase()
    try:
        response = httpx.post(
            "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
            params={"key": os.environ["FIREBASE_API_KEY"]},
            json={"email": email, "password": password, "returnSecureToken": True},
            timeout=15,
        )
        if response.status_code == 400:
            raise HTTPException(
                403,
                "Check your email and password. New users must verify their email first.",
            )
        response.raise_for_status()
        claims = auth.verify_id_token(
            response.json()["idToken"], app=app, check_revoked=True
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            503, "Unable to verify login. Check Firebase server credentials."
        )
    if (
        claims.get("email", "").lower() != email
        or claims.get("email_verified") is not True
        or claims.get("firebase", {}).get("sign_in_provider") != "password"
    ):
        raise HTTPException(403, "A verified email and password are required.")
    return claims["uid"]


def register(email, password):
    try:
        return auth.create_user(
            email=email, password=password, email_verified=True, app=firebase()
        ).uid
    except auth.EmailAlreadyExistsError:
        return sign_in(email, password)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            503,
            "Account creation failed. Check Firebase credentials and password policy.",
        )


def authenticate(action, body):
    email = body.get("email")
    password = body.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        raise HTTPException(400, "Enter your email and password.")
    email = email.strip().lower()
    if (
        len(email) > 254
        or not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,63}", email)
        or not 10 <= len(password) <= 128
        or "\0" in password
    ):
        raise HTTPException(
            400, "Enter a valid email and a password of 10–128 characters."
        )
    if action == "login":
        return email, sign_in(email, password)
    if body.get("accepted") is not True:
        raise HTTPException(400, "Accept the terms and privacy policy.")
    if action == "send-code":
        return {"challenge": issue(email, password)}
    challenge, code = body.get("challenge"), body.get("code")
    if (
        not isinstance(challenge, str)
        or not isinstance(code, str)
        or not re.fullmatch("[0-9]{6}", code)
    ):
        raise HTTPException(400, "Enter the six digits from your email.")
    consume(email, password, challenge, code)
    return email, register(email, password)
