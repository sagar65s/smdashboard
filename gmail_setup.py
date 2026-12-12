"""Run locally to authorize a single Gmail sender. Requires only Python."""

import base64, getpass, hashlib, hmac, json, os, secrets, time, webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import urlopen
from pathlib import Path

REDIRECT = "http://127.0.0.1:8765/callback"
SCOPE = "https://www.googleapis.com/auth/gmail.send"


def exchange(fields):
    with urlopen(
        "https://oauth2.googleapis.com/token",
        data=urlencode(fields).encode(),
        timeout=20,
    ) as response:
        return json.load(response)


def main():
    client = input("Gmail web client ID: ").strip()
    secret = getpass.getpass("Matching client secret (hidden): ").strip()
    if (
        not client.endswith(".apps.googleusercontent.com")
        or not secret
        or any(c.isspace() for c in secret + client)
    ):
        raise SystemExit("Check the OAuth web client ID and secret.")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    params = dict(
        client_id=client,
        redirect_uri=REDIRECT,
        response_type="code",
        scope=SCOPE,
        access_type="offline",
        prompt="select_account consent",
        state=state,
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parts = urlsplit(self.path)
            args = parse_qs(parts.query)
            if (
                parts.path != "/callback"
                or self.headers.get("Host") != "127.0.0.1:8765"
                or not hmac.compare_digest(
                    args.get("state", [""])[0].encode(), state.encode()
                )
            ):
                self.send_error(404)
                return
            result["code"] = args.get("code", [""])[0]
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "text/plain")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Close this tab and check your terminal for the result.")

    with HTTPServer(("127.0.0.1", 8765), Handler) as server:
        server.timeout = 1
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)
        print("Authorize only your OTP sender account in the browser.")
        if not webbrowser.open(url):
            print("Open this private link locally:", url)
        deadline = time.monotonic() + 300
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if not result.get("code"):
        raise SystemExit("Authorization cancelled or timed out.")
    auth = dict(client_id=client, client_secret=secret)
    grant = exchange(
        dict(
            auth,
            code=result["code"],
            redirect_uri=REDIRECT,
            grant_type="authorization_code",
            code_verifier=verifier,
        )
    )
    token = grant.get("refresh_token")
    if not token or SCOPE not in grant.get("scope", "").split():
        raise SystemExit("No usable send grant. Check gmail.send and repeat consent.")
    refreshed = exchange(dict(auth, refresh_token=token, grant_type="refresh_token"))
    if not refreshed.get("access_token"):
        raise SystemExit("Refresh check failed.")
    target = Path(__file__).resolve().with_name(".env.gmail")
    temp = target.with_name(".env.gmail." + secrets.token_hex(8))
    with os.fdopen(
        os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as out:
        for k, v in dict(
            auth, refresh_token=refreshed.get("refresh_token") or token
        ).items():
            out.write(f"GMAIL_{k.upper()}={v}\n")
    os.replace(temp, target)
    print(
        "Refresh verified. Copy the three private values from .env.gmail to Render. Set OTP_FROM_EMAIL to the chosen sender. Delete the local file after saving."
    )
    if grant.get("refresh_token_expires_in"):
        print(
            "Google issued a time-limited grant. Check the sender project's Audience setting."
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(
            f"Setup failed ({type(exc).__name__}). Check the client, redirect, network and local port. Do not reuse old credentials."
        ) from None
