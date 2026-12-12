"""Server-side validation for a single configured Firebase project."""

import os
import time
import threading

from fastapi import HTTPException
from firebase_admin import auth, get_app, initialize_app

_lock = threading.Lock()


def web_config():
    return {
        "apiKey": os.getenv("FIREBASE_API_KEY"),
        "authDomain": os.getenv("FIREBASE_AUTH_DOMAIN"),
        "projectId": os.getenv("FIREBASE_PROJECT_ID"),
        "appId": os.getenv("FIREBASE_APP_ID"),
    }


def verify_phone(token):
    config = web_config()
    if not all(config.values()) or os.getenv("FIREBASE_AUTH_EMULATOR_HOST"):
        raise HTTPException(503, "Firebase phone sign-in needs server configuration.")
    try:
        with _lock:
            try:
                app = get_app()
            except ValueError:
                app = initialize_app(
                    options={"projectId": config["projectId"], "httpTimeout": 12}
                )
        claims = auth.verify_id_token(token, app=app, check_revoked=True)
    except (
        auth.InvalidIdTokenError,
        auth.UserDisabledError,
        auth.UserNotFoundError,
        ValueError,
    ):
        raise HTTPException(403, "Phone verification expired. Request another code.")
    except Exception:
        raise HTTPException(
            503, "Could not verify sign-in. Check Firebase Admin credentials."
        )
    if (
        claims.get("firebase", {}).get("sign_in_provider") != "phone"
        or not claims.get("phone_number")
        or not -60 <= time.time() - claims.get("auth_time", 0) <= 300
    ):
        raise HTTPException(403, "Verify your phone again with a fresh SMS code.")
    return claims["uid"], claims["phone_number"]
