"""Firebase manages passwords, verification links and password resets."""

import logging
import os
import re
import threading
import httpx
from fastapi import HTTPException
from firebase_admin import auth, get_app, initialize_app
from settings import origin

_lock = threading.Lock()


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


def unavailable(stage, reason):
    logging.warning("Firebase auth stage=%s reason=%s", stage, reason)
    if stage == "sendOobCode":
        raise HTTPException(
            503,
            "Could not confirm email delivery. Check your inbox and Spam. If needed, request another link.",
        )
    raise HTTPException(
        503, "Sign-in service unavailable. Please try later or contact support."
    )


def request(method, **payload):
    firebase()
    try:
        response = httpx.post(
            "https://identitytoolkit.googleapis.com/v1/accounts:" + method,
            params={"key": os.environ["FIREBASE_API_KEY"].strip()},
            json=payload,
            timeout=15,
            follow_redirects=False,
        )
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
    except (httpx.HTTPError, ValueError) as e:
        unavailable(method, type(e).__name__)
    if response.is_success and "error" not in data:
        return data
    err = data.get("error")
    reason = str(err.get("message", "") if isinstance(err, dict) else "").split(" : ")[
        0
    ]
    if response.status_code == 429 or reason.startswith(
        ("TOO_MANY_ATTEMPTS", "QUOTA_EXCEEDED")
    ):
        raise HTTPException(
            429, "Firebase has temporarily limited requests. Wait before trying again."
        )
    if reason == "ADMIN_ONLY_OPERATION" and method == "signUp":
        raise HTTPException(503, "Registration is disabled in Firebase. Ask the operator to enable end-user signup.")
    if reason == "OPERATION_NOT_ALLOWED":
        raise HTTPException(503, "Email sign-in is unavailable. Ask the operator to enable Firebase Email/Password.")
    if method == "signUp" and reason == "EMAIL_EXISTS":
        raise HTTPException(
            409,
            "Account already registered. Sign in or choose Resend verification link.",
        )
    if reason == "EMAIL_NOT_FOUND" and payload.get("requestType") == "PASSWORD_RESET":
        return {}
    if reason in (
        "INVALID_PASSWORD",
        "EMAIL_NOT_FOUND",
        "INVALID_LOGIN_CREDENTIALS",
        "INVALID_EMAIL",
    ):
        raise HTTPException(403, "Email or password is incorrect. Try again.")
    if reason == "USER_DISABLED":
        raise HTTPException(403, "This account is disabled. Contact support.")
    if reason in ("WEAK_PASSWORD", "PASSWORD_DOES_NOT_MEET_REQUIREMENTS"):
        raise HTTPException(
            400,
            "Use a stronger password with upper and lower case letters, numbers and symbols.",
        )
    if reason in (
        "UNAUTHORIZED_DOMAIN",
        "INVALID_CONTINUE_URI",
        "INVALID_CONTINUE_URL",
        "UNAUTHORIZED_CONTINUE_URI",
    ):
        logging.warning(
            "Firebase email link needs an authorized domain for PUBLIC_BASE_URL"
        )
        raise HTTPException(
            503,
            "Email links need setup. Ask the administrator to add the Studio hostname to Firebase Authorized domains.",
        )
    allowed = {
        "OPERATION_NOT_ALLOWED",
        "CONFIGURATION_NOT_FOUND",
        "API_KEY_INVALID",
        "PROJECT_NOT_FOUND",
        "INVALID_ID_TOKEN",
        "INVALID_REQ_TYPE",
        "INVALID_API_KEY",
        "EMAIL_NOT_ALLOWED",
        "ADMIN_ONLY_OPERATION",
    }
    unavailable(
        method, reason if reason in allowed else "HTTP_" + str(response.status_code)
    )


def credentials(email, password, create=False):
    result = request(
        "signUp" if create else "signInWithPassword",
        email=email,
        password=password,
        returnSecureToken=True,
    )
    try:
        token = result["idToken"]
        claims = auth.verify_id_token(
            token, app=firebase(), check_revoked=True, clock_skew_seconds=5
        )
    except (auth.UserDisabledError, auth.RevokedIdTokenError):
        raise HTTPException(
            403, "This sign-in is no longer valid. Contact support."
        ) from None
    except Exception as e:
        unavailable("verify-token", type(e).__name__)
    if (
        claims.get("firebase", {}).get("tenant") is not None
        or claims.get("email", "").lower() != email
        or claims.get("firebase", {}).get("sign_in_provider") != "password"
        or not claims.get("uid")
    ):
        raise HTTPException(403, "Use the email and password for this account.")
    return token, claims


def sign_in(email, password):
    _, claims = credentials(email, password)
    if claims.get("email_verified") is not True:
        raise HTTPException(
            403,
            "Open the Firebase verification link in your email first. Check Spam or choose Resend verification link.",
        )
    return claims["uid"]


def authenticate(action, body):
    email = body.get("email")
    if not isinstance(email, str):
        raise HTTPException(400, "Enter your email address.")
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(
        r"[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,63}", email
    ):
        raise HTTPException(400, "Enter a valid email address.")
    if action == "reset":
        request(
            "sendOobCode",
            requestType="PASSWORD_RESET",
            email=email,
            continueUrl=origin + "/",
        )
        return {
            "message": "If the account exists, check your email for the password reset link."
        }
    password = body.get("password")
    if (
        not isinstance(password, str)
        or not (10 if action == "register" else 1) <= len(password) <= 128
        or "\0" in password
    ):
        raise HTTPException(
            400,
            "Use 10–128 characters for a new password."
            if action == "register"
            else "Enter your password.",
        )
    if action == "login":
        return email, sign_in(email, password)
    if action not in ("register", "resend"):
        raise HTTPException(403, "Invalid sign-in request.")
    if action == "register" and body.get("accepted") is not True:
        raise HTTPException(400, "Accept the terms and privacy policy.")
    token, claims = credentials(email, password, create=action == "register")
    if claims.get("email_verified") is True:
        return {
            "message": "Your email is already verified. Sign in with your password."
        }
    request(
        "sendOobCode",
        requestType="VERIFY_EMAIL",
        idToken=token,
        continueUrl=origin + "/",
    )
    return {
        "message": "Open the verification link sent to "
        + email
        + ". Then return here and sign in. Check Spam if it’s missing."
    }
