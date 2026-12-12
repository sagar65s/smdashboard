"""One local worker group per media cache, including across ports."""

import os
from contextlib import contextmanager
from settings import folder


@contextmanager
def exclusive_worker():
    with (folder / "server.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(
                "This database already has a running server or a lock could not be acquired. Stop other instances."
            ) from exc
        yield
