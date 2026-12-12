import json
import os, re, ipaddress


from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
get = os.getenv


def public_address():
    h = url.hostname or ""
    if (
        url.scheme != "https"
        or h in ("localhost", "127.0.0.1")
        or h.endswith((".localhost", ".local", ".example", ".invalid", "example.com"))
    ):
        return False
    try:
        return ipaddress.ip_address(h).is_global
    except ValueError:
        return "." in h


origin = (
    (get("PUBLIC_BASE_URL") or get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
)
url = urlsplit(origin)
if (
    not url.hostname
    or url.path
    or url.query
    or url.fragment
    or "@" in url.netloc
    or not public_address()
):
    raise RuntimeError(
        "Set PUBLIC_BASE_URL to the public Render HTTPS URL without a path."
    )
from storage import db as db, folder as folder, key as key, vault


def seal(obj):
    return vault.encrypt(json.dumps(obj).encode())


def unseal(blob):
    return json.loads(vault.decrypt(blob))


class Settings:
    graph_version = get("META_GRAPH_VERSION", "v27.0")
    facebook_config = get("FACEBOOK_CONFIG_ID")
    instagram_config = get("INSTAGRAM_CONFIG_ID")
    credentials = {
        p: (get(p.upper() + "_CLIENT_ID"), get(p.upper() + "_CLIENT_SECRET"))
        for p in ("facebook", "youtube")
    }
    credentials["instagram"] = (
        get("INSTAGRAM_META_APP_ID"),
        get("INSTAGRAM_META_APP_SECRET"),
    )

    credentials["linkedin"] = (get("LINKEDIN_CLIENT_ID"), get("LINKEDIN_CLIENT_SECRET"))
    credentials["threads"] = (get("THREADS_CLIENT_ID"), get("THREADS_CLIENT_SECRET"))
    credentials["telegram"] = (None, None)
    linkedin_version = get("LINKEDIN_VERSION", "202609")

    def oauth_credentials(self, p):
        return self.credentials[p]

    def callback(self, p):
        if p == "telegram":
            return "Use a dedicated channel bot. No redirect URL needed."
        return origin + "/api/social/" + p + "/callback"

    def issues(self, p):
        problems = []
        if get("DEMO_MODE", "false").lower() != "false":
            problems.append(
                "Remove DEMO_MODE=true from the old .env. Simulated publishing was removed."
            )
        if p == "telegram":
            return problems
        if p in ("linkedin", "threads"):
            cid, secret = self.credentials[p]
            if not cid or not re.fullmatch(
                r"[a-zA-Z0-9_-]+" if p == "linkedin" else r"[0-9]+", cid
            ):
                problems.append("Check " + p.upper() + "_CLIENT_ID")
            if not secret or secret.startswith(("your_", "<")):
                problems.append("Check " + p.upper() + "_CLIENT_SECRET")
            if p == "linkedin" and not re.fullmatch(
                r"20[0-9]{2}(0[1-9]|1[0-2])", self.linkedin_version
            ):
                problems.append("Check LINKEDIN_VERSION")
            return problems
        prefix = "INSTAGRAM_META_APP" if p == "instagram" else p.upper() + "_CLIENT"
        client_id, secret = self.credentials[p]
        if (
            not client_id
            or (p != "youtube" and not client_id.isdigit())
            or (
                p == "youtube" and not client_id.endswith(".apps.googleusercontent.com")
            )
        ):
            problems.append("Check " + prefix + "_ID")
        if not secret or secret.startswith(("your_", "<")):
            problems.append("Check " + prefix + "_SECRET")
        if p != "youtube":
            conf = getattr(self, p + "_config") or ""
            if not conf.isdigit() or conf == client_id:
                problems.append(
                    "Check " + p.upper() + "_CONFIG_ID (different from App ID)"
                )
            if not re.fullmatch(r"v[0-9]+[.][0-9]+", self.graph_version):
                problems.append("Check META_GRAPH_VERSION")
        return problems

    def ready(self, p):
        return not self.issues(p)


cfg = Settings()
