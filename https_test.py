"""Windows local integration test. No settings or credentials are sent to the console."""

import os
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
URL = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com(?=[\s|/]|$)")


def executable():
    for name in ["cloudflared-windows-amd64.exe", "cloudflared.exe"]:
        if (ROOT / name).is_file():
            return str(ROOT / name)
    return shutil.which("cloudflared")


def address(stream, timeout=75):
    found = queue.Queue()

    def read():
        seen = False
        for line in stream:
            match = URL.search(line)
            if (
                match
                and not seen
                and match[0]
                not in (
                    "https://api.trycloudflare.com",
                    "https://www.trycloudflare.com",
                )
            ):
                seen = True
                found.put(match[0])
        if not seen:
            found.put(None)

    threading.Thread(target=read, daemon=True).start()
    try:
        return found.get(timeout=timeout)
    except queue.Empty:
        return None


def serve(sock, origin, tunnel):
    # Set the process origin before settings.py reads .env. No persistent changes.
    os.environ["PUBLIC_BASE_URL"] = origin
    import uvicorn
    from doctor import report

    report()
    print("\nUse the HTTPS address above, not the local URL in the server log.")
    print("Register each full callback before connecting. Keep this window open.")
    server = uvicorn.Server(
        uvicorn.Config("main:app", access_log=False, proxy_headers=False)
    )
    done = threading.Event()

    def watch():
        while not done.wait(1):
            if tunnel.poll() is not None:
                print("Tunnel stopped. Restart and replace registered callback URLs.")
                server.should_exit = True
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        done.set()


def main():
    os.chdir(ROOT)
    if not (ROOT / "main.py").is_file() or not (ROOT / "settings.py").is_file():
        raise SystemExit("Place these files in the Studio folder with main.py.")
    exe = executable()
    if not exe:
        raise SystemExit(
            "Get the Windows 64-bit executable at https://developers.cloudflare.com/tunnel/downloads/ and put it beside main.py."
        )
    print("This exposes Studio at a temporary PUBLIC Cloudflare URL until you stop it.")
    print("Use only trusted testers and non-sensitive files. Pending jobs can resume.")
    print("No post is created by this launcher. Press Ctrl+C to stop.")
    if input("Type START to continue: ").strip() != "START":
        return
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", 8000))
        except OSError:
            raise SystemExit(
                "Port 8000 is busy. Stop start.bat or the previous server with Ctrl+C first."
            )
        sock.listen(128)
        print("Starting temporary tunnel. Allow up to 75 seconds.")
        proc = subprocess.Popen(
            [exe, "tunnel", "--url", "http://127.0.0.1:8000"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            origin = address(proc.stdout)
            if not origin or proc.poll() is not None:
                raise SystemExit(
                    "No HTTPS URL received. Check internet, Cloudflare connectivity and any conflicting .cloudflared/config.yaml. No URL saved."
                )
            serve(sock, origin, proc)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
