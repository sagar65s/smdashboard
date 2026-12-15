"""Run against a fresh, disposable local Cloud Firestore emulator."""
import os
import secrets
import subprocess
import sys
from pathlib import Path
from cryptography.fernet import Fernet

if __name__ == "__main__":
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "PATH","SYSTEMROOT","USERPROFILE","HOME","TEMP","TMP","LOCALAPPDATA",
        "LD_LIBRARY_PATH","LANG","APPDATA","VIRTUAL_ENV","PYTHONPATH"
    }}
    port = int(os.getenv("TEST_FIRESTORE_PORT","8080"))
    env.update(FIRESTORE_EMULATOR_HOST=f"127.0.0.1:{port}",
               FIREBASE_PROJECT_ID="demo-studio-"+secrets.token_hex(5),
               PYTHON_DOTENV_DISABLED="1", NO_PROXY="127.0.0.1,localhost",
               CRUX_VAULT_KEY=Fernet.generate_key().decode())
    sys.exit(subprocess.call([sys.executable,"-m","unittest","discover","-s","tests","-q"],
                             cwd=Path(__file__).resolve().parent,env=env))
