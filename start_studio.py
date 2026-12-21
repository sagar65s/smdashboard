"""Docker entry point. Report configuration problems without printing secrets."""
import os
import json
from pathlib import Path


def validate():
    missing = [key for key in ("PUBLIC_BASE_URL", "CRUX_VAULT_KEY", "FIREBASE_PROJECT_ID",
                               "FIREBASE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS")
               if not os.getenv(key, "").strip()]
    if missing:
        raise SystemExit("Missing configuration: " + ", ".join(missing))
    try:
        account = json.loads(Path(os.environ["GOOGLE_APPLICATION_CREDENTIALS"]).read_text(encoding="utf-8-sig"))
        if not isinstance(account, dict) or not all(account.get(k) for k in
                ("client_email", "private_key", "project_id")):
            raise ValueError()
    except (OSError, ValueError):
        raise SystemExit("Check the Firebase Admin JSON file and read access for UID 10001.") from None
    if account["project_id"] != os.environ["FIREBASE_PROJECT_ID"].strip():
        raise SystemExit("Use a service account from the configured Firebase project.")


if __name__ == "__main__":
    validate()
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, workers=1, access_log=False)
