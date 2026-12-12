"""One-time, offline import of an intact saved Studio live directory into an empty database."""

import sqlite3
import sys
from pathlib import Path
from cryptography.fernet import Fernet
from settings import db
from storage import vault, save_media, valid_name


def migrate(directory):
    root = Path(directory).resolve(strict=True)
    old = Fernet((root / "vault.key").read_bytes().strip())
    source = sqlite3.connect((root / "app.db").as_uri() + "?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    columns = {
        "users": "id,email,password,admin,blocked,firebase_uid",
        "workspaces": "id,owner,name",
        "accounts": "id,uid,platform,remote,name,token",
        "posts": "id,uid,title,caption,media,privacy,due,draft,created,kids",
        "jobs": "id,post,account,platform,name,status,error,remote,metrics",
    }
    try:
        if source.execute("pragma quick_check").fetchone()[0] != "ok":
            raise ValueError("Backup integrity check failed.")
        with db() as c:
            c.serialize()
            if c.execute("select 1 from users limit 1").fetchone():
                raise ValueError("Import requires an empty target. No data changed.")
            for table, fields in columns.items():
                marks = ",".join("?" for _ in fields.split(","))
                for row in source.execute(f"select {fields} from {table}"):
                    values = dict(row)
                    if table == "accounts":
                        values["token"] = vault.encrypt(old.decrypt(values["token"]))
                    if table == "posts" and row["media"]:
                        valid_name(row["media"])
                        media = root / row["media"]
                        if media.is_symlink():
                            raise ValueError("Unexpected media link")
                        save_media(c, row["media"], media)
                    if table == "jobs" and row["status"] in ("sending", "queued"):
                        values.update(
                            status="verify",
                            error="Imported from backup. Check destination before sending again.",
                        )
                    c.execute(
                        f"insert into {table}({fields}) values({marks})",
                        tuple(values.values()),
                    )
    finally:
        source.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Use python import_backup.py PATH_TO_SAVED_LIVE_FOLDER")
    migrate(sys.argv[1])
    print("Import complete. Review Activity before re-sending any imported jobs.")
