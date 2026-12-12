"""Read only local totals. Never print post content or keys."""

from pathlib import Path
import sqlite3

root = Path(
    input("Paste the OLD folder path containing main.py: ").strip().strip('"')
).resolve()
seen = False
for mode in ("demo", "live"):
    path = root / "data" / mode / "app.db"
    if not path.is_file():
        continue
    print(mode.upper(), "database")
    seen = True
    try:
        con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            print(
                "Registered users:",
                con.execute("select count(*) from users").fetchone()[0],
            )
            for row in con.execute(
                "select platform,status,count(*) from jobs group by platform,status"
            ):
                print(*row)
        finally:
            con.close()
    except sqlite3.Error:
        print(
            "Cannot read. Stop the old server and check this is the MultiUser Studio folder."
        )
if not seen:
    print("No studio database found. Check the folder or custom CRUX_DATA setting.")
print(
    "simulated = no request sent. submitted = platform issued an ID. failed = no confirmed success. queued = waiting."
)
