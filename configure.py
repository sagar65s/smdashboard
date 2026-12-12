"""Local interactive configuration. Leaves unknown keys intact."""

import os
import getpass
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from dotenv import dotenv_values, set_key

root = Path(__file__).resolve().parent
path = root / ".env"
existing = dotenv_values(path, interpolate=False) if path.exists() else {}
print(
    "Cruxhub publishing setup. Stop the server first. Enter keeps an existing setting."
)
print(
    "Use the full public HTTPS origin without a callback path. Do not paste access tokens."
)
new = {}


def ask(key, label):
    label += " [saved]" if existing.get(key) else " [empty]"
    value = (getpass.getpass if key.endswith("SECRET") else input)(
        label + " > "
    ).strip()
    if value:
        new[key] = value


if input("Configure Firebase phone login? [y/N] ").strip().lower() == "y":
    for key in (
        "FIREBASE_API_KEY",
        "FIREBASE_AUTH_DOMAIN",
        "FIREBASE_PROJECT_ID",
        "FIREBASE_APP_ID",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "SUPPORT_EMAIL",
    ):
        ask(key, key)
ask("PUBLIC_BASE_URL", "HTTPS address")
address = (
    new.get("PUBLIC_BASE_URL")
    or existing.get("PUBLIC_BASE_URL")
    or "http://127.0.0.1:8000"
)
url = urlsplit(address)
if (
    not url.hostname
    or url.username
    or url.path.strip("/")
    or url.query
    or url.fragment
    or (url.scheme != "https" and address != "http://127.0.0.1:8000")
):
    raise SystemExit("Invalid address. Nothing was saved.")
for p, title in [
    ("FACEBOOK", "Facebook Pages"),
    ("INSTAGRAM", "Instagram Unified Login"),
    ("YOUTUBE", "YouTube"),
]:
    if input("Configure " + title + "? [y/N] ").strip().lower() != "y":
        continue
    prefix = "INSTAGRAM_META_APP" if p == "INSTAGRAM" else p + "_CLIENT"
    ask(prefix + "_ID", "Google Web Client ID" if p == "YOUTUBE" else "Meta App ID")
    ask(
        prefix + "_SECRET",
        "Google Client Secret"
        if p == "YOUTUBE"
        else "Meta App Secret (hidden while typing)",
    )
    if p != "YOUTUBE":
        ask(p + "_CONFIG_ID", "Login Configuration ID, separate from the account ID")
if input("Save and disable any old demo flag? [y/N] ").strip().lower() != "y":
    raise SystemExit("Unchanged")
with tempfile.NamedTemporaryFile(dir=root, delete=False) as t:
    temp = Path(t.name)
    t.write((path if path.exists() else root / ".env.example").read_bytes())
try:
    for key, value in new.items():
        set_key(str(temp), key, value)
    if "DEMO_MODE" in existing:
        set_key(str(temp), "DEMO_MODE", "false")
    os.replace(temp, path)
finally:
    temp.unlink(missing_ok=True)
print("Saved. Restart start.bat after adding these callback URLs.")
from doctor import report

report()
