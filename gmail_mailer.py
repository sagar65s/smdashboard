"""Send registration codes from the operator's Gmail via HTTPS."""

import base64
import logging
import os
import re
import threading
import time
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate

import httpx
from fastapi import HTTPException

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
_lock = threading.Lock()
_token = ""
_deadline = 0.0
_log = logging.getLogger(__name__)


def _fail(stage, status=0, reason="unknown"):
    # Never log Google's payload, request headers, addresses, codes or credentials.
    _log.warning("Gmail OTP stage=%s status=%d reason=%s", stage, status, reason)
    if stage == "refresh" and reason in {"invalid_grant", "invalid_client"}:
        _log.warning(
            "Reconnect the sender using gmail_setup.py and replace all three GMAIL_ settings together."
        )
        raise HTTPException(
            503,
            "Email verification is unavailable. Contact support to reconnect the Gmail sender.",
        )
    if status == 429 or reason in {
        "rateLimitExceeded",
        "userRateLimitExceeded",
        "dailyLimitExceeded",
    }:
        raise HTTPException(429, "Email sending limit reached. Please try later.")
    raise HTTPException(
        503, "Could not send your code. Try again later or contact support."
    )


def _google(url, stage, **options):
    try:
        response = httpx.post(url, timeout=12, follow_redirects=False, **options)
    except httpx.HTTPError:
        _fail(stage, reason="network")
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    if not response.is_success:
        err = payload.get("error")
        if isinstance(err, dict):
            items = err.get("errors")
            err = (
                items[0].get("reason")
                if isinstance(items, list) and items and isinstance(items[0], dict)
                else err.get("status")
            )
        known = (
            "invalid_grant",
            "invalid_client",
            "unauthorized_client",
            "invalid_scope",
            "insufficientPermissions",
            "accessNotConfigured",
            "authError",
            "rateLimitExceeded",
            "userRateLimitExceeded",
            "dailyLimitExceeded",
            "failedPrecondition",
            "PERMISSION_DENIED",
            "invalidArgument",
        )
        if stage == "send" and response.status_code == 401:
            return None
        _fail(stage, response.status_code, err if err in known else "rejected")
    return payload


def _access(rejected=None):
    global _token, _deadline
    with _lock:
        now = time.monotonic()
        if _token and _token != rejected and now < _deadline:
            return _token
        data = {"grant_type": "refresh_token"}
        for field in ("client_id", "client_secret", "refresh_token"):
            name = "GMAIL_" + field.upper()
            data[field] = os.getenv(name, "").strip().strip("\"'").strip()
            if not data[field]:
                _fail("config", reason=name)
        _token = ""
        result = _google(_TOKEN_URL, "refresh", data=data)
        value = result.get("access_token")
        ttl = result.get("expires_in")
        if (
            not isinstance(value, str)
            or not value
            or not isinstance(ttl, int)
            or ttl <= 0
        ):
            _fail("refresh", reason="invalid_response")
        _token = value
        _deadline = now + min(ttl, 3600) - 60
        return value


def send_email(email, code):
    sender = os.getenv("OTP_FROM_EMAIL", "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9._%+'-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}", sender):
        _fail("config", reason="OTP_FROM_EMAIL")
    msg = EmailMessage(policy=SMTP)
    msg["From"] = f"Cruxhub Studio <{sender}>"
    msg["To"] = email
    msg["Date"] = formatdate(usegmt=True)
    msg["Subject"] = "Verify your Cruxhub Studio email"
    msg.set_content(
        f"Your Cruxhub Studio verification code is {code}.\n\n"
        "Enter this code on the sign-up page within 10 minutes. "
        "Do not share it with anyone. If you did not request this, ignore this email."
    )
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    token = None
    for _ in range(2):
        token = _access(token)
        sent = _google(
            _SEND_URL,
            "send",
            headers={"Authorization": "Bearer " + token},
            json={"raw": raw},
        )
        if sent is None:
            continue  # Retry only an explicit authentication rejection.
        if not sent.get("id"):
            _fail("send", reason="missing_message_id")
        return
    _fail("send", 401, "authError")
