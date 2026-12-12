"""Email verification and Firebase Email/Password authentication."""

import logging
import hmac
import os
import re
import secrets
import threading
import time

import httpx
from fastapi import HTTPException
from firebase_admin import auth, get_app, initialize_app

from gmail_mailer import send_email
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


def service_error(stage, reason):
    # Log only fixed codes or exception class names. Never include request data.
    logging.warning("Firebase auth stage=%s reason=%s", stage, reason)
    raise HTTPException(503, "Sign-in service unavailable. Please try later or contact support.")


def sign_in(email, password):
    try:
        app = firebase()
        response = httpx.post(
            "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
            params={"key": os.environ["FIREBASE_API_KEY"]},
            json={"email": email, "password": password, "returnSecureToken": True},
            timeout=15,
        )
        if response.status_code >= 400:
            err = response.json().get("error", {})
            reason = str(err.get("message", "")).split(" : ")[0]
            if reason in ("INVALID_PASSWORD", "EMAIL_NOT_FOUND", "INVALID_LOGIN_CREDENTIALS", "INVALID_EMAIL"):
                raise HTTPException(403, "Email or password is incorrect. Try again.")
            if reason == "USER_DISABLED":
                raise HTTPException(403, "This account is disabled. Contact support.")
            if response.status_code == 429 or reason.startswith("TOO_MANY_ATTEMPTS"):
                raise HTTPException(429, "Too many sign-in attempts. Wait and try again.")
            if reason in ("OPERATION_NOT_ALLOWED", "CONFIGURATION_NOT_FOUND", "API_KEY_INVALID", "PROJECT_NOT_FOUND"):
                service_error("password", reason)
            service_error("password", "HTTP_" + str(response.status_code))
        response.raise_for_status()
        claims = auth.verify_id_token(
            response.json()["idToken"], app=app, check_revoked=True, clock_skew_seconds=5
        )
    except HTTPException:
        raise
    except (auth.UserDisabledError, auth.RevokedIdTokenError):
        raise HTTPException(403, "This sign-in is no longer valid. Contact support.") from None
    except Exception as exc:
        service_error("password-or-token", type(exc).__name__)
    if (
        claims.get("email", "").lower() != email
        or claims.get("email_verified") is not True
        or claims.get("firebase", {}).get("sign_in_provider") != "password"
        or not claims.get("uid")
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
    except Exception as exc:
        logging.warning("Firebase auth stage=register reason=%s", type(exc).__name__)
        raise HTTPException(
            503,
            "Could not finish registration. Try signing in if the account was created, or contact support.",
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
        or not (1 if action == "login" else 10) <= len(password) <= 128
        or "\0" in password
    ):
        raise HTTPException(
            400, "Enter a valid email and password." if action == "login" else "Enter a valid email and a password of 10–128 characters."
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
