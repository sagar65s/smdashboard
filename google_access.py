"""Revoke Google authorization after a successful local removal."""
import httpx
from cryptography.fernet import InvalidToken
from settings import unseal

REVOKE_URL = "https://oauth2.googleapis.com/revoke"
MANUAL = ("Local removal completed. Google revocation was not confirmed. "
          "Remove Cruxhub Studio in Google Account connections at "
          "https://myaccount.google.com/connections")


async def revoke_google(blob):
    # No token in URLs, response messages or application logs.
    try:
        grant = unseal(blob)
        token = grant.get("refresh_token") or grant.get("access_token")
        if not isinstance(token, str) or not token:
            return False
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            response = await client.post(REVOKE_URL, data={"token": token})
        return response.status_code == 200
    except (InvalidToken, ValueError, TypeError, AttributeError, httpx.HTTPError):
        return False
