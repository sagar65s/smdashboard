"""AI Agent chat history in Firestore, kept until the user deletes it.

Kept apart from the Studio records so that chats are not loaded into the in-memory index.
Turns and media are encrypted. The cache assumes one web worker, like the rest of Studio.
"""
import base64
import json
import logging
import secrets
import threading
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from storage import client, folder, root, vault

PART = 768 * 1024
_lock = threading.RLock()
_cache = {}


def _space(owner, space):
    return root.collection("chats").document(f"{int(owner)}-{int(space)}")


def _load(owner, space):
    with _lock:
        key = (int(owner), int(space))
        if key not in _cache:
            records = {}
            for doc in _space(owner, space).collection("turns").stream(timeout=30):
                try:
                    records[doc.id] = json.loads(vault.decrypt(doc.get("data")))
                except Exception:
                    logging.warning("Skipped an unreadable chat record")
            _cache[key] = records
        return _cache[key]


def history(owner, space):
    with _lock:
        return sorted((dict(r["turn"]) for r in _load(owner, space).values()),
                      key=lambda turn: turn.get("created", 0))


def _upload(chunks, path):
    key, secret, part = secrets.token_hex(16), AESGCM.generate_key(bit_length=256), 0
    info = {"key": key, "parts": 0, "ext": path.suffix, "secret": base64.b64encode(secret).decode()}
    try:
        with path.open("rb") as source:
            while data := source.read(PART):
                doc = chunks.document(f"{key}-{part}")
                doc.set({"body": AESGCM(secret).encrypt(part.to_bytes(12, "big"), data, doc.id.encode())}, timeout=60)
                part += 1
                info["parts"] = part
    except Exception:
        _remove_parts(chunks, info)
        raise
    return info


def _remove_parts(chunks, info):
    try:
        for i in range(info["parts"]):
            chunks.document(f"{info['key']}-{i}").delete(timeout=30)
        (folder / f"chat-{info['key']}{info['ext']}").unlink(missing_ok=True)
    except Exception:
        logging.warning("Chat media cleanup incomplete. Check Firestore usage.")


def save(owner, space, turn, files):
    """files maps "media" / "attachment" to local paths. The same path is stored once."""
    ref = _space(owner, space)
    chunks = ref.collection("chunks")
    stored, uploaded = {}, {}
    try:
        for field, path in files.items():
            path = Path(path)
            if path.is_file():
                if path not in uploaded:
                    uploaded[path] = _upload(chunks, path)
                stored[field] = uploaded[path]
        record = {"turn": turn, "files": stored}
        ref.collection("turns").document(turn["id"]).set(
            {"data": vault.encrypt(json.dumps(record).encode())}, timeout=30)
    except Exception:
        for info in uploaded.values():
            _remove_parts(chunks, info)
        raise
    with _lock:
        if (int(owner), int(space)) in _cache:
            _cache[(int(owner), int(space))][turn["id"]] = record


def media(owner, space, turn_id, field):
    """A local decrypted copy of a saved file, or None."""
    with _lock:
        record = _load(owner, space).get(turn_id)
    info = record and record["files"].get(field)
    if not info:
        return None
    path = folder / f"chat-{info['key']}{info['ext']}"
    if path.is_file():
        return path
    chunks = _space(owner, space).collection("chunks")
    cipher = AESGCM(base64.b64decode(info["secret"]))
    temporary = folder / (secrets.token_hex(20) + ".part")
    try:
        with temporary.open("xb") as out:
            for i in range(info["parts"]):
                doc = chunks.document(f"{info['key']}-{i}").get(timeout=60)
                if not doc.exists:
                    return None
                out.write(cipher.decrypt(i.to_bytes(12, "big"), doc.get("body"), doc.id.encode()))
        temporary.replace(path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def delete_turns(owner, space, matches):
    ref = _space(owner, space)
    with _lock:
        records = _load(owner, space)
        for turn_id, record in [(i, r) for i, r in records.items() if matches(r["turn"])]:
            ref.collection("turns").document(turn_id).delete(timeout=30)
            records.pop(turn_id)
            for info in {f["key"]: f for f in record["files"].values()}.values():
                _remove_parts(ref.collection("chunks"), info)
