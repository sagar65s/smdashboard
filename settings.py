import json
import os, secrets, re, ipaddress
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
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
    get("PUBLIC_BASE_URL") or get("RENDER_EXTERNAL_URL") or ""
).strip().rstrip("/")
url = urlsplit(origin)
if (
    not url.hostname
    or url.path
    or url.query
    or url.fragment
    or "@" in url.netloc
    or not public_address()
):
    raise RuntimeError("Set PUBLIC_BASE_URL to the public Render HTTPS URL without a path.")
folder = Path(get("CRUX_DATA") or ROOT / "data") / "live"
folder.mkdir(parents=True, exist_ok=True)
key = folder / "vault.key"
if not key.exists():
    if (folder / "app.db").exists():
        raise RuntimeError("Restore missing vault.key")
    with key.open("xb") as f:
        f.write(Fernet.generate_key())
    key.chmod(0o600)
vault = Fernet(key.read_bytes())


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

    def oauth_credentials(self, p):
        return self.credentials[p]

    def callback(self, p):
        return origin + "/api/social/" + p + "/callback"

    def issues(self, p):
        problems = []
        if get("DEMO_MODE", "false").lower() != "false":
            problems.append(
                "Remove DEMO_MODE=true from the old .env. Simulated publishing was removed."
            )
        prefix = "INSTAGRAM_META_APP" if p == "instagram" else p.upper() + "_CLIENT"
        key, secret = self.credentials[p]
        if (
            not key
            or (p != "youtube" and not key.isdigit())
            or (p == "youtube" and not key.endswith(".apps.googleusercontent.com"))
        ):
            problems.append("Check " + prefix + "_ID")
        if not secret or secret.startswith(("your_", "<")):
            problems.append("Check " + prefix + "_SECRET")
        if p != "youtube":
            conf = getattr(self, p + "_config") or ""
            if not conf.isdigit() or conf == key:
                problems.append(
                    "Check " + p.upper() + "_CONFIG_ID (different from App ID)"
                )
            if not re.fullmatch(r"v[0-9]+[.][0-9]+", self.graph_version):
                problems.append("Check META_GRAPH_VERSION")
        return problems

    def ready(self, p):
        return not self.issues(p)


cfg = Settings()


@contextmanager
def db():
    con = sqlite3.connect(folder / "app.db", timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


with db() as c:
    c.executescript("""
    pragma journal_mode=WAL;
    create table if not exists requests(uid integer, nonce text,post integer,primary key(uid,nonce));
    create table if not exists notices(sid text primary key, message text);

    create table if not exists users(id integer primary key,email text unique,password text,admin integer default 0,blocked integer default 0);
    create table if not exists sessions(sid text primary key,uid integer,expires real);
    create table if not exists oauth(state text primary key,sid text,platform text,verifier text,expires real);
    create table if not exists accounts(id integer primary key autoincrement,uid integer,platform text,remote text,name text,token blob,unique(uid,platform,remote));
    create table if not exists posts(id integer primary key autoincrement,uid integer,title text,caption text,media text,privacy text,due real,draft integer,created real,kids integer);
    create table if not exists jobs(id integer primary key autoincrement,post integer,account integer,platform text,name text,status text,error text default '',remote text,metrics text default '{}',unique(post,account));
    create index if not exists job_status on jobs(status);
    create index if not exists owner on posts(uid,id);
    """)

# Existing uid columns on accounts, posts and requests now refer to workspaces.
# Give each legacy owner one workspace with the same ID before creating new IDs.
with db() as c:
    c.execute("begin immediate")
    if not c.execute("select 1 from sqlite_master where name='workspaces'").fetchone():
        c.execute("""create table workspaces(
            id integer primary key autoincrement, owner integer not null,
            name text not null collate nocase, unique(owner,name))""")
        c.execute("insert into workspaces select id,id,'My workspace' from users")
        c.execute("alter table users add column firebase_uid text")
        c.execute("create unique index firebase_identity on users(firebase_uid)")
        c.execute("alter table oauth add column workspace integer")
        for table in ("oauth", "notices", "sessions"):
            c.execute(f"delete from {table}")
    c.execute(
        "create table if not exists used_logins(hash text primary key, expires real)"
    )

with db() as c:
    c.execute("begin immediate")
    if not c.execute("select 1 from sqlite_master where name='email_codes'").fetchone():
        c.execute("""create table email_codes(email text primary key, challenge text unique,
            signature blob, created real, remaining integer)""")
        c.execute("create table email_sends(email text, sent real)")
        c.execute("delete from sessions")
        c.execute("delete from oauth")
