"""Run in the service environment. Never displays credentials or sends requests."""
import json
import os
import sys
from pathlib import Path


def main():
    try:
        from settings import cfg, origin
    except Exception as exc:
        print("Startup failed:",type(exc).__name__,
              "Check dependencies, HTTPS origin, vault key, Firebase ID and service credentials.")
        return 1
    print("Registration:",origin+"/signup")
    print("Login:",origin+"/login")
    missing=[k for k in ("FIREBASE_API_KEY","FIREBASE_PROJECT_ID","CRUX_VAULT_KEY")
             if not os.getenv(k,"").strip()]
    path=os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if path:
        try:
            info=json.loads(Path(path).read_text(encoding="utf-8"))
            if info.get("project_id") != os.getenv("FIREBASE_PROJECT_ID"):
                missing.append("service account project mismatch (check IAM)")
        except (OSError,ValueError,AttributeError):
            missing.append("GOOGLE_APPLICATION_CREDENTIALS file unreadable")
    else:
        print("Check that application default credentials have Firebase and Firestore access.")
    if os.getenv("FIREBASE_AUTH_EMULATOR_HOST") or os.getenv("FIRESTORE_EMULATOR_HOST"):
        missing.append("local emulator configured")
    for p in cfg.credentials:
        problems=cfg.issues(p)
        print(p, " | ".join(problems) if problems else "local configuration present")
        print(" ",cfg.callback(p))
        if problems:
            missing.append(p)
    import workflow_agent
    print("OneInfer AI Studio:", ("AgentWorks webhook configured (live access not checked)" if workflow_agent.usable() else "Invalid AgentWorks webhook configuration") if workflow_agent.configured() else ("Direct API key configured (live access not checked)" if os.getenv("ONEINFER_API_KEY", "").strip() else "optional; disabled"))
    print("This check cannot verify provider approval, consent, API quotas or email delivery.")
    if missing:
        print("Review:",", ".join(missing))
    return int(bool(missing))


if __name__=="__main__":
    sys.exit(main())
