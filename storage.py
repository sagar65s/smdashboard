"""Firestore is authoritative. SQLite is a private in-memory query index for one worker."""

import os, json, sqlite3, base64, secrets, re, threading, logging
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from google.cloud import firestore
from google.api_core.exceptions import AlreadyExists, FailedPrecondition, Conflict
from google.auth.credentials import AnonymousCredentials

project = os.getenv("FIREBASE_PROJECT_ID", "").strip()
if not project:
    raise RuntimeError("Set FIREBASE_PROJECT_ID before starting Studio.")
try:
    key = os.environ["CRUX_VAULT_KEY"].strip().encode()
    vault = Fernet(key)
except (KeyError, ValueError):
    raise RuntimeError("Set a stable CRUX_VAULT_KEY as described in README.") from None

folder = Path(os.getenv("CRUX_DATA") or "/tmp/cruxhub") / "live"
folder.mkdir(parents=True, exist_ok=True, mode=0o700)
emulator = os.environ.get("FIRESTORE_EMULATOR_HOST")
if emulator and (not project.startswith("demo-") or os.getenv("RENDER")):
    raise RuntimeError("Firestore emulator allowed only for local demo projects.")
client = firestore.Client(
    project=project, credentials=AnonymousCredentials() if emulator else None
)
root = client.collection("cruxhub_private").document("studio_v1")
records = root.collection("records")
chunks = root.collection("chunks")
lock = threading.RLock()
connection = None
version = None
tables = (
    "users",
    "workspaces",
    "accounts",
    "posts",
    "jobs",
    "sessions",
    "oauth",
    "requests",
    "notices",
    "email_codes",
    "deletion_attempts",
    "studio_media",
)
schema = """
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS users(id integer primary key autoincrement, email text UNIQUE NOT NULL,
      password text DEFAULT '',admin integer DEFAULT 0,blocked integer DEFAULT 0,firebase_uid text UNIQUE);
    CREATE TABLE IF NOT EXISTS workspaces(id integer primary key autoincrement,
      owner integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,name text NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS unique_owner_name ON workspaces(owner,lower(name));
    CREATE TABLE IF NOT EXISTS sessions(sid text PRIMARY KEY,uid integer REFERENCES users(id) ON DELETE CASCADE,expires real);
    CREATE TABLE IF NOT EXISTS oauth(state text PRIMARY KEY,sid text,platform text,verifier text,expires real,
      workspace integer REFERENCES workspaces(id) ON DELETE CASCADE);
    CREATE TABLE IF NOT EXISTS accounts(id integer primary key autoincrement,uid integer NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      platform text,remote text,name text,token blob, UNIQUE(uid,platform,remote));
    CREATE INDEX IF NOT EXISTS account_lookup ON accounts(platform,remote,uid);
    CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
    CREATE INDEX IF NOT EXISTS session_user ON sessions(uid);
    CREATE INDEX IF NOT EXISTS oauth_expiry ON oauth(expires);
    CREATE INDEX IF NOT EXISTS oauth_session ON oauth(sid);
    CREATE TABLE IF NOT EXISTS posts(id integer primary key autoincrement,uid integer NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
      title text,caption text,media text,privacy text,due real,draft integer,created real,kids integer);
    CREATE TABLE IF NOT EXISTS jobs(id integer primary key autoincrement,post integer REFERENCES posts(id) ON DELETE CASCADE,
      account integer,platform text,name text,status text,error text DEFAULT '',remote text,metrics text DEFAULT '{}',started real,UNIQUE(post,account));

    CREATE INDEX IF NOT EXISTS job_status ON jobs(status);
    CREATE INDEX IF NOT EXISTS studio_post_owner ON posts(uid,id);
    CREATE TABLE IF NOT EXISTS requests(uid integer REFERENCES workspaces(id) ON DELETE CASCADE,nonce text,post integer,PRIMARY KEY(uid,nonce));
    CREATE TABLE IF NOT EXISTS notices(sid text PRIMARY KEY,message text);
    CREATE TABLE IF NOT EXISTS email_codes(email text PRIMARY KEY,challenge text UNIQUE,signature blob,created real,remaining integer);

    CREATE TABLE IF NOT EXISTS studio_media(name text PRIMARY KEY,parts integer NOT NULL,secret blob NOT NULL);
    CREATE TABLE IF NOT EXISTS deletion_attempts(owner integer REFERENCES users(id) ON DELETE CASCADE,stamp real);
"""


class StorageError(RuntimeError):
    pass


def encode(value):
    if isinstance(value, bytes):
        return {"b": base64.b64encode(value).decode()}
    raise TypeError()


def pack(doc_id, row):
    data = json.dumps([doc_id, row], default=encode, separators=(",", ":")).encode()
    return vault.encrypt(data)


def unpack(doc_id, blob):
    doc, row = json.loads(
        vault.decrypt(blob), object_hook=lambda x: base64.b64decode(x["b"])
    )
    if doc != doc_id:
        raise StorageError("Invalid record binding.")
    return row


def header():
    ref = root.get(timeout=12)
    if not ref.exists:
        if version is not None or next(records.limit(1).stream(), None):
            raise StorageError("Missing Firestore header. Restore the database.")
        try:
            root.create(
                {"key": vault.encrypt(project.encode()), "sequences": {}, "revision": 0}
            )
        except AlreadyExists:
            pass
        ref = root.get(timeout=12)
    try:
        if vault.decrypt(ref.get("key")) != project.encode():
            raise InvalidToken
    except InvalidToken:
        raise StorageError(
            "Wrong CRUX_VAULT_KEY. Restore the original secret."
        ) from None
    return ref


def hydrate(ref):
    # Rebuild in isolation, then swap only if no other deployment wrote during the read.
    global connection, version
    con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(schema)
        con.execute("begin")
        con.execute("pragma defer_foreign_keys=on")
        for doc in records.stream(timeout=60):
            table, num = doc.id.rsplit("-", 1)
            if table not in tables or not num.isdigit():
                raise StorageError("Invalid Firestore record.")
            values = unpack(doc.id, doc.get("data"))
            labels = [col[1] for col in con.execute(f"pragma table_info({table})")]
            if len(labels) != len(values):
                raise StorageError("Unexpected schema. Check the Studio version.")
            marks = ",".join("?" for _ in labels)
            con.execute(
                f"insert into {table}(rowid,{','.join(labels)}) values(?,{marks})",
                (int(num), *values),
            )
        con.execute("delete from sqlite_sequence")
        for table, value in ref.get("sequences").items():
            if table in tables:
                con.execute("insert into sqlite_sequence values(?,?)", (table, value))
        con.commit()
        con.execute("create temp table changed(t text,n integer,primary key(t,n))")
        for table in tables:
            for event, which in (
                ("insert", "new"),
                ("update", "new"),
                ("delete", "old"),
            ):
                con.execute(f"""create temp trigger {table}_{event} after {event} on {table}
                begin insert into changed values('{table}',{which}.rowid) on conflict do nothing; end""")
        if root.get(timeout=12).update_time != ref.update_time:
            raise StorageError("Database changed while loading. Retry.")
    except Exception:
        con.close()
        raise
    if connection is not None:
        connection.close()
    connection = con
    version = ref.update_time


def commit(store, ref):
    changes = connection.execute("select * from changed").fetchall()
    if not changes:
        return
    batch = client.batch()
    seq = dict(connection.execute("select name,seq from sqlite_sequence"))
    batch.update(
        root,
        {"revision": ref.get("revision") + 1, "sequences": seq},
        option=client.write_option(last_update_time=ref.update_time),
    )
    for table, n in changes:
        doc = records.document(f"{table}-{n}")
        row = connection.execute(
            f"select * from {table} where rowid=?", (n,)
        ).fetchone()
        if row is None:
            batch.delete(doc)
        else:
            batch.set(doc, {"data": pack(doc.id, list(row))})
    connection.execute("delete from changed")
    try:
        return batch.commit(timeout=60)[0].update_time
    except (Conflict, FailedPrecondition):
        raise StorageError("Concurrent database update. Reload and retry.") from None


class Store:
    def __init__(self):
        self.removed = []
        self.created = []

    def serialize(self):
        # db() acquires the process lock and starts a transaction before yielding.
        pass

    def execute(self, sql, args=()):
        if sql.startswith("delete from studio_media where "):
            self.removed.extend(
                connection.execute(
                    sql.replace("delete from", "select name,parts from", 1), args
                ).fetchall()
            )
        return connection.execute(sql, args)


@contextmanager
def db():
    global version
    with lock:
        if connection is not None and connection.in_transaction:
            raise StorageError("Nested database access")
        ref = header()
        if version != ref.update_time or connection is None:
            hydrate(ref)
        store = Store()
        connection.execute("begin immediate")
        pending = True
        try:
            yield store
            pending = False
            new_version = commit(store, ref)
            connection.commit()
            if new_version is not None:
                version = new_version
        except BaseException:
            connection.rollback()
            # A lost commit acknowledgement may still mean success. Preserve those chunks.
            if pending:
                for name, parts in store.created:
                    cleanup(name, parts)
            raise
    for name, parts in store.removed:
        cleanup(name, parts)


def valid_name(name):
    if not re.fullmatch(r"[0-9a-f]{44}\.(jpg|mp4)", name):
        raise ValueError("Invalid media name")
    return folder / name


def cleanup(name, parts):
    try:
        batch = client.batch()
        for i in range(parts):
            batch.delete(chunks.document(f"{name}-{i}"))
        batch.commit(timeout=30)
    except Exception:
        logging.warning("Encrypted chunk cleanup incomplete. Check Firestore usage.")


def save_media(c, name, path=None):
    local = valid_name(name)
    secret = AESGCM.generate_key(bit_length=256)
    cipher = AESGCM(secret)
    committed = 0
    part = 0
    # Write immutable chunks first. Only the encrypted manifest exposes their key.
    try:
        with (path or local).open("rb") as source:
            batch = client.batch()
            while data := source.read(768 * 1024):
                doc = chunks.document(f"{name}-{part}")
                batch.create(
                    doc,
                    {
                        "body": cipher.encrypt(
                            part.to_bytes(12, "big"), data, doc.id.encode()
                        )
                    },
                )
                part += 1
                if part % 8 == 0:
                    batch.commit(timeout=60)
                    committed = part
                    batch = client.batch()
            if part % 8:
                batch.commit(timeout=60)
                committed = part
        if not part:
            raise ValueError("Empty upload.")
        c.execute("insert into studio_media values(?,?,?)", (name, part, secret))
        c.created.append((name, part))
    except Exception:
        if committed:
            cleanup(name, committed)
        raise


def ensure_media(name):
    path = valid_name(name)
    if path.is_file():
        return True
    with db() as c:
        meta = c.execute(
            "select parts,secret from studio_media where name=?", (name,)
        ).fetchone()
    if not meta:
        return False
    cipher = AESGCM(meta["secret"])
    tmp = folder / (secrets.token_hex(20) + ".part")
    try:
        with tmp.open("xb") as out:
            for start in range(0, meta["parts"], 8):
                refs = [
                    chunks.document(f"{name}-{i}")
                    for i in range(start, min(start + 8, meta["parts"]))
                ]
                docs = {d.id: d for d in client.get_all(refs, timeout=60)}
                for i, ref in enumerate(refs, start):
                    if ref.id not in docs or not docs[ref.id].exists:
                        return False
                    out.write(
                        cipher.decrypt(
                            i.to_bytes(12, "big"),
                            docs[ref.id].get("body"),
                            ref.id.encode(),
                        )
                    )
        tmp.replace(path)
        return True
    finally:
        tmp.unlink(missing_ok=True)


with db():
    pass
