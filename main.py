import asyncio, logging, sqlite3
import ai_agent
import chat_store
from google.api_core.exceptions import GoogleAPICallError
from single_server import exclusive_worker
from google_access import MANUAL, revoke_google
import base64
import hashlib
import hmac
import os
from identity import authenticate, sign_in
from storage import ensure_media, save_media, StorageError
import io
import json
import math
import re
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager, suppress

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

from providers import SocialProviders, ProviderError
from publish import metrics, worker, authorize, wake_queue
from settings import ROOT, cfg, db, folder, origin, seal, vault


@asynccontextmanager
async def life(app):
    with exclusive_worker():
        task = asyncio.create_task(worker())
        creative_task = asyncio.create_task(ai_agent.maintenance())
        try:
            yield
        finally:
            task.cancel()
            creative_task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            with suppress(asyncio.CancelledError):
                await creative_task


# Bot tokens and OAuth credentials can occur in provider request URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"))


@app.get("/privacy")
@app.get("/terms")
@app.get("/delete-data")
def policy(r: Request):
    from html import escape
    from fastapi.responses import HTMLResponse

    contact = escape(
        os.getenv("SUPPORT_EMAIL")
        or "Contact the operator who provided your Studio link"
    )
    html = (ROOT / "policies" / (r.url.path[1:] + ".html")).read_text(encoding="utf8")
    return HTMLResponse(html.replace("{{contact}}", contact))


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/signup")
@app.get("/login")
@app.get("/")
def home(r: Request):
    # Use a single origin for Firebase links, session cookies and OAuth state.
    if r.headers.get("host", "").lower() != origin.split("://", 1)[1].lower():
        return RedirectResponse(origin + r.url.path, status_code=302)
    return FileResponse(ROOT / "static" / "index.html")


@app.middleware("http")
async def security(req: Request, call_next):
    # AgentWorks is not a browser: its result callback uses a shared secret instead.
    callback = req.method == "POST" and req.url.path == "/ai/workflow-callback"
    if callback:
        if not ai_agent.workflow_agent.callback_authorized(req.headers.get("x-crux-callback", "")):
            return JSONResponse({"detail": "Unauthorized"}, 403)
        size = req.headers.get("content-length", "")
        if not size.isdigit() or int(size) > ai_agent.workflow_agent.MAX_RESPONSE:
            return JSONResponse({"detail": "Request too large"}, 413)
    if req.method == "POST" and not callback and (
        req.headers.get("x-crux") != "1" or req.headers.get("origin") != origin
    ):
        return JSONResponse(
            {"detail": "Open dashboard at configured PUBLIC_BASE_URL"}, 403
        )
    if req.method == "POST" and not callback and req.url.path not in ("/posts", "/ai/generate") and (
        not req.headers.get("content-length", "").isdigit()
        or int(req.headers["content-length"]) > 8192
    ):
        return JSONResponse({"detail": "Request too large"}, 413)
    if req.method == "POST" and req.url.path == "/ai/generate" and (
        not req.headers.get("content-length", "").isdigit()
        or int(req.headers["content-length"]) > (50_065_536 if req.headers.get("content-type","").startswith("multipart/form-data") else 8192)
    ):
        return JSONResponse({"detail": "AI attachment too large (max 50 MB)"}, 413)
    if req.method == "POST" and (
        not req.headers.get("content-length", "").isdigit()
        or int(req.headers["content-length"]) > 106000000
    ):
        return JSONResponse({"detail": "Max file size 100 MB"}, 413)
    try:
        res = await call_next(req)
    except Exception as exc:
        trace = secrets.token_hex(5)
        logging.error("Request %s: %s", trace, type(exc).__name__)
        if isinstance(exc, (StorageError, GoogleAPICallError, sqlite3.Error)):
            msg = (
                "Database unavailable. Check storage limits and connection, then retry."
            )
        elif isinstance(exc, OSError):
            msg = "Cannot read or write media. Check disk and permissions."
        else:
            msg = "Request failed. Check Activity before retrying."
        res = JSONResponse({"detail": msg + " Reference " + trace}, 503)
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; media-src 'self' blob:; img-src 'self' blob: data:; script-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'",
        }
    )
    return res


def require(ok, msg="Item unavailable", code=400):
    if not ok:
        raise HTTPException(code, msg)


def digest(x):
    return hashlib.sha256(x.encode()).hexdigest()


def sid(r):
    return digest(r.cookies.get("crux", ""))


def owner(r):
    require(r.cookies.get("crux"), "Please sign in", 401)
    with db() as c:
        return session_user(c, r)


def session_user(c, r):
    # Anonymous page views should never require a round trip to Firestore.
    require(r.cookies.get("crux"), "Please sign in", 401)
    row = c.execute(
        "select users.* from sessions join users on users.id=sessions.uid where sid=? and expires>? and blocked=0",
        (sid(r), time.time()),
    ).fetchone()
    require(row, "Please sign in", 401)
    return row


def workspace(r, wid=None):
    with db() as c:
        return owned_workspace(c, r, session_user(c, r), wid)


def owned_workspace(c, r, account, wid=None):
    if wid is None:
        wid = r.query_params.get("workspace")
    require(
        str(wid).isascii() and str(wid).isdigit() and len(str(wid)) <= 18,
        "Choose one of your workspaces first.",
        403,
    )
    wid = int(wid)
    row = c.execute(
        "select id,name from workspaces where id=? and owner=?",
        (wid, account["id"]),
    ).fetchone()
    require(row, "Choose one of your workspaces first.", 403)
    return row


@app.get("/workspaces")
def spaces(r: Request):
    require(r.cookies.get("crux"), "Please sign in", 401)
    with db() as c:
        account = session_user(c, r)
        return [
            dict(row)
            for row in c.execute(
                "select id,name from workspaces where owner=? order by id",
                (account["id"],),
            )
        ]


async def json_object(r):
    try:
        body = await r.json()
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid form submission.")
    require(isinstance(body, dict), "Invalid form submission.")
    return body


@app.post("/workspaces")
async def create_space(r: Request):
    account = owner(r)
    require(int(r.headers["content-length"]) <= 1024)
    name = (await json_object(r)).get("name")
    require(
        isinstance(name, str) and 1 <= len(name.strip()) <= 60 and name.isprintable(),
        "Enter a workspace name of up to 60 characters.",
    )
    with db() as c:
        result = c.execute(
            "insert into workspaces(owner,name) values(?,?) on conflict do nothing returning id",
            (account["id"], name.strip()),
        )
        row = result.fetchone()
        require(row, "You already have a workspace with that name.")
        return {"id": row[0]}


attempts = defaultdict(list)


def legacy_password(password, stored):
    if not stored or not re.fullmatch(r"[a-fA-F0-9]+:[a-fA-F0-9]{128}", stored):
        return False
    salt, _, _ = stored.partition(":")
    if len(salt) % 2:
        return False
    value = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, maxmem=67108864
    )
    return hmac.compare_digest(salt + ":" + value.hex(), stored)


@app.post("/auth/{action}")
async def auth(action: str, r: Request):
    if action == "logout":
        with db() as c:
            c.execute("delete from sessions where sid=?", (sid(r),))
            c.execute("delete from oauth where sid=?", (sid(r),))
        res = JSONResponse({})
        res.delete_cookie("crux")
        return res
    require(
        action in ("register", "resend", "login", "reset"), "Use email sign-in.", 403
    )
    require(int(r.headers["content-length"]) < 4096, "Invalid login request")
    now = time.time()
    ip = r.client.host if r.client else "unknown"
    if len(attempts) > 2048:
        for address, stamps in list(attempts.items()):
            if not stamps or now - stamps[-1] >= 60:
                attempts.pop(address, None)
    body = await json_object(r)
    # A shared office connection can serve many different people.
    address = digest(str(body.get("email", "")).strip().lower())
    for key, limit in ((ip, 120), ((ip, address), 15)):
        attempts[key] = [t for t in attempts[key] if now - t < 60]
        require(len(attempts[key]) < limit, "Too many attempts. Wait a minute.", 429)
        attempts[key].append(now)
    legacy = None
    if action in ("register", "login", "resend") and isinstance(body.get("email"), str):
        legacy = await asyncio.to_thread(find_legacy, body["email"].strip().lower())
        if legacy and action != "login":
            require(
                isinstance(body.get("password"), str)
                and await asyncio.to_thread(
                    legacy_password, body["password"], legacy["password"]
                ),
                "Use your previous Studio password to keep your workspace.",
                403,
            )
    result = await asyncio.to_thread(authenticate, action, body)
    if action != "login":
        return result
    return await asyncio.to_thread(start_session, r, body, legacy, result)


def find_legacy(email):
    with db() as c:
        return c.execute("select * from users where email=? and firebase_uid is null", (email,)).fetchone()


def start_session(r, body, legacy, result):
    now = time.time()
    email, firebase_uid = result
    # A verified Firebase account can outlive the SQLite installation.
    # Restore only an empty, non-admin profile. Never link by email alone.
    require(isinstance(firebase_uid, str) and firebase_uid, "Invalid identity.", 403)
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.serialize()
        row = c.execute("select * from users where email=?", (email,)).fetchone()
        if row:
            require(not row["blocked"], "Account disabled.", 403)
            if row["firebase_uid"] is None:
                require(
                    legacy
                    and legacy["id"] == row["id"]
                    and legacy["password"] == row["password"]
                    and legacy_password(body.get("password", ""), row["password"]),
                    "Use your previous Studio password or contact support to upgrade your account.",
                    409,
                )
                c.execute(
                    "update users set firebase_uid=?,password='' where id=?",
                    (firebase_uid, row["id"]),
                )
            else:
                require(
                    row["firebase_uid"] == firebase_uid,
                    "Account identity mismatch. Contact support.",
                    403,
                )
            uid = row["id"]
        else:
            require(
                not c.execute(
                    "select 1 from users where firebase_uid=?", (firebase_uid,)
                ).fetchone(),
                "Contact support to migrate your existing identity.",
                409,
            )
            uid = c.execute(
                "insert into users(email,password,firebase_uid) values(?,'',?) returning id",
                (email, firebase_uid),
            ).fetchone()[0]
            # Only for a brand new verified identity. Preserve existing/legacy workspaces.
            if body.get("create_workspace") is True:
                c.execute("insert into workspaces(owner,name) values(?,?)", (uid, "My workspace"))
        c.execute("delete from oauth where sid=? or rowid in (select rowid from oauth where expires<? limit 50)", (sid(r), now))
        c.execute("delete from sessions where sid=?", (sid(r),))
        # Bound cleanup writes even after long periods of inactivity.
        c.execute("delete from sessions where rowid in (select rowid from sessions where expires<? limit 50)", (now,))
        c.execute("delete from notices where rowid in (select rowid from notices where substr(sid,1,64) not in (select sid from sessions) limit 50)")
        c.execute(
            "insert into sessions values(?,?,?)", (digest(token), uid, now + 28800)
        )
    res = JSONResponse({"signed_in": True})
    res.set_cookie(
        "crux",
        token,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=28800,
    )
    return res


@app.get("/state")
def state(r: Request):
    with db() as c:
        u = session_user(c, r)
        uid = owned_workspace(c, r, u)["id"]
        event = c.execute(
            "delete from notices where sid=? returning message", (sid(r) + str(uid),)
        ).fetchone()
        notice = event[0] if event else ""
        accounts = [
            dict(x)
            for x in c.execute(
                "select id,name,remote,platform from accounts where uid=?", (uid,)
            )
        ]
        posts = [
            dict(x)
            for x in c.execute(
                "select * from posts where uid=? order by id desc", (uid,)
            )
        ]
        by_id = {post["id"]: post for post in posts}
        for post in posts:
            post["jobs"] = []
        for job_row in c.execute(
            "select j.* from jobs j join posts p on j.post=p.id where p.uid=? order by j.id",
            (uid,),
        ):
            if job_row["post"] in by_id:
                by_id[job_row["post"]]["jobs"].append(dict(job_row))
        users = (
            [dict(x) for x in c.execute("select id,email,blocked,admin from users")]
            if u["admin"]
            else []
        )
    return dict(
        email=u["email"],
        accounts=accounts,
        posts=posts,
        setup={
            p: dict(
                issues=cfg.issues(p),
                client_id=cfg.oauth_credentials(p)[0] or "",
                config_id=getattr(cfg, p + "_config", None) or "",
                callback=cfg.callback(p),
            )
            for p in cfg.credentials if u["admin"]
        },
        notice=notice,
        users=users,
        ready=[p for p in cfg.credentials if cfg.ready(p)],
    )


@app.post("/block/{uid}")
async def block(uid: int, r: Request):
    require(owner(r)["admin"], "Admin only", 403)
    with db() as c:
        require(
            c.execute(
                "update users set blocked=1-blocked where id=? and admin=0", (uid,)
            ).rowcount
        )
        c.execute("delete from sessions where uid=?", (uid,))
    wake_queue()
    return {}


def elsewhere(c, uid, p, remote):
    # Each Studio user must supply their own grant. Never copy another user's token.
    return c.execute(
        """select 1 from accounts a join workspaces w on w.id=a.uid
           where a.platform=? and a.remote=? and a.uid<>?
           and w.owner=(select owner from workspaces where id=?)""",
        (p, remote, uid, uid),
    ).fetchone()


def add(c, uid, p, remote, name, token):
    require(not elsewhere(c, uid, p, remote), "Already linked to another of your workspaces.")
    c.execute(
        """insert into accounts(uid,platform,remote,name,token) values(?,?,?,?,?)
    on conflict(uid,platform,remote) do update set name=excluded.name,token=excluded.token""",
        (uid, p, remote, name, seal(token)),
    )


@app.post("/connect/telegram")
async def connect_channel(r: Request):
    from channels import telegram_channel

    uid = workspace(r)["id"]
    require(
        int(r.headers.get("content-length", "0")) < 2048, "Invalid channel settings."
    )
    body = await json_object(r)
    key = str(body.get("token", "")).strip()
    channel = str(body.get("channel", "")).strip()
    require(
        re.fullmatch(r"[0-9]{5,16}:[a-zA-Z0-9_-]{25,100}", key),
        "Enter the complete bot token from BotFather.",
    )
    require(
        re.fullmatch(r"@[a-zA-Z][a-zA-Z0-9_]{3,31}|-100[0-9]{5,17}", channel),
        "Use @channelname or a numeric -100… channel ID.",
    )
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            info = await telegram_channel(client, key, channel)
    except ProviderError as exc:
        raise HTTPException(400, str(exc))
    with db() as c:
        require(
            c.execute(
                "select 1 from workspaces w join sessions s on s.uid=w.owner join users u on u.id=w.owner where w.id=? and s.sid=? and s.expires>? and u.blocked=0",
                (uid, sid(r), time.time()),
            ).fetchone(),
            "Session expired.",
            403,
        )
        add(
            c,
            uid,
            "telegram",
            info["id"],
            info["name"],
            {"access_token": key, "channel": info["id"], "expires_at": None},
        )
    return {"message": "Channel connected."}


@app.post("/connect/{p}")
def connect(p: str, r: Request):
    require(p in cfg.credentials and p != "telegram")
    with db() as c:
        wid = owned_workspace(c, r, session_user(c, r))["id"]
        require(cfg.ready(p), " ".join(cfg.issues(p)))
        nonce = secrets.token_urlsafe(28)
        v = secrets.token_urlsafe(48)
        c.execute("delete from oauth where rowid in (select rowid from oauth where expires<? limit 50)", (time.time(),))
        c.execute(
            "insert into oauth values(?,?,?,?,?,?)",
            (digest(nonce), sid(r), p, v, time.time() + 600, wid),
        )
    challenge = base64.urlsafe_b64encode(bytes.fromhex(digest(v))).decode().rstrip("=")
    return {"url": SocialProviders(cfg, None).authorization(p, nonce, challenge)}


EMPTY_ACCOUNT_HINTS = {
    "threads": "No Threads profile returned.",
    "linkedin": "No LinkedIn member profile returned.",
    "facebook": (
        "No Facebook Pages were returned. Use a Facebook profile with Page access, "
        "select the Page during consent, and check pages_show_list."
    ),
    "instagram": (
        "No Instagram accounts were returned. Select the correct business portfolio "
        "and share an Instagram Professional account with this configuration."
    ),
    "youtube": (
        "No YouTube channel was returned. Open YouTube Studio with the same Google "
        "account to check channel access, then connect again."
    ),
}


def connection_notice(r: Request, platform: str, message: str):
    with db() as c:
        c.execute(
            "insert into notices values(?,?) on conflict(sid) do update set message=excluded.message",
            (sid(r) + str(r.state.workspace), platform + " · " + message),
        )


@app.get("/api/social/{p}/callback")
async def callback(
    p: str, r: Request, state: str = "", code: str = "", error: str = ""
):
    with db() as c:
        user = session_user(c, r)
        saved = c.execute(
            "delete from oauth where state=? and sid=? and platform=? and expires>? returning verifier,workspace",
            (digest(state), sid(r), p, time.time()),
        ).fetchone()
        require(saved and p in cfg.credentials and cfg.ready(p), "Login expired. Start again.")
        u = owned_workspace(c, r, user, saved["workspace"])
    r.state.workspace = u["id"]

    def back(result):
        return RedirectResponse(f"/?result={result}&workspace={u['id']}")

    if not code:
        if error == "access_denied":
            connection_notice(
                r,
                p,
                "Access was declined or blocked by the provider. "
                + {
                    "youtube": "Check the selected Google account and permissions. The operator may need to complete Google OAuth review.",
                    "linkedin": "Approve profile and posting access. The operator should check LinkedIn products.",
                    "threads": "Check Threads permissions and app review status with the operator.",
                }.get(p, "Check Page access and consent. The operator may need Meta App Review for external accounts."),
            )
            return back("failed")
        if error:
            connection_notice(
                r,
                p,
                "Provider did not authorize the app. Check the callback, "
                "login configuration and permissions.",
            )
            return back("failed")
        return back("cancelled")
    step = "Token exchange"
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            api = SocialProviders(cfg, client)
            token = await api.exchange(p, code, saved[0])
            step = "Account lookup"
            choices = await api.accounts(p, token)
            if not choices:
                connection_notice(r, p, EMPTY_ACCOUNT_HINTS[p])
                return back("empty")
            if p == "youtube" and len(choices) > 1:
                return back("chooseOne")
            step = "Save connection"
            with db() as c:
                c.serialize()
                require(
                    c.execute(
                        """select 1 from workspaces w join sessions s on s.uid=w.owner
                  join users u on u.id=w.owner where w.id=? and s.sid=? and s.expires>? and u.blocked=0""",
                        (u["id"], sid(r), time.time()),
                    ).fetchone(),
                    "Session expired.",
                    403,
                )
                # A provider can return both previously linked and newly selected Pages.
                available = [a for a in choices if not elsewhere(c, u["id"], p, a["id"])]
                require(available, "These accounts are already linked to another of your workspaces.")
                for a in available:
                    add(c, u["id"], p, a["id"], a["name"], token)
                skipped = len(choices) - len(available)
                if skipped:
                    c.execute("insert into notices values(?,?) on conflict(sid) do update set message=excluded.message",
                              (sid(r) + str(u["id"]), f"Connected or renewed {len(available)}. Skipped {skipped} already linked in your other workspaces."))
    except Exception as exc:
        reason = (
            exc.detail
            if isinstance(exc, HTTPException)
            else str(exc)
            if isinstance(exc, ProviderError)
            else "Verify callback, credentials and network access."
        )
        logging.warning("Connect %s · %s: %s", p, step, type(exc).__name__)
        connection_notice(r, p, step + " · " + reason)
        return back("failed")
    return back("connected")


@app.post("/check/{aid}")
async def check(aid: int, r: Request):
    uid = workspace(r)["id"]
    with db() as c:
        a = c.execute(
            "select * from accounts where uid=? and id=?", (uid, aid)
        ).fetchone()
    require(a, "Unknown account", 404)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            api = SocialProviders(cfg, client)
            await authorize(api, a)
            if a["platform"] == "facebook":
                from settings import unseal

                with db() as c:
                    latest = c.execute(
                        "select token from accounts where uid=? and id=?", (uid, aid)
                    ).fetchone()
                require(latest)
                token = unseal(latest[0])
                result = await api.request(
                    "GET",
                    api.facebook + "/me/permissions",
                    headers={"Authorization": "Bearer " + token["access_token"]},
                    params={"appsecret_proof": api.app_secret_proof("facebook", token)},
                )
                missing = {
                    "pages_manage_posts",
                    "pages_read_engagement",
                    "pages_show_list",
                } - {
                    i["permission"]
                    for i in result["data"]
                    if i.get("status") == "granted"
                }
                require(
                    not missing,
                    "Missing permissions: "
                    + ", ".join(sorted(missing))
                    + ". Update the Meta configuration and reconnect.",
                )
    except ProviderError as e:
        raise HTTPException(400, str(e))
    return {
        "message": "Account reachable. Check publishing scopes and Activity for actual delivery."
    }


@app.post("/disconnect/{aid}")
async def disconnect(aid: int, r: Request):
    uid = workspace(r)["id"]
    with db() as c:
        c.serialize()
        require(
            not c.execute(
                "select 1 from jobs join posts on posts.id=jobs.post where uid=? and account=? and status='sending'",
                (uid, aid),
            ).fetchone(),
            "Wait until sending ends",
        )
        row = c.execute(
            "delete from accounts where id=? and uid=? returning platform,token", (aid, uid)
        ).fetchone()
        require(row)
        if row["platform"] == "youtube":
            c.execute(
                """update jobs set name='Disconnected YouTube channel', remote=NULL,
                   metrics='{}', error='' where account=? and platform='youtube'""", (aid,)
            )
            c.execute("delete from oauth where workspace=? and platform='youtube'", (uid,))
        c.execute(
            "update jobs set status='cancelled' where account=? and status in ('queued','failed','draft')",
            (aid,),
        )
    if row["platform"] == "youtube":
        if not await revoke_google(row["token"]):
            return {"warning": MANUAL}
        return {"message": "YouTube disconnected and Google access revoked."}
    return {}


def store(raw):
    if raw[4:8] == b"ftyp" and raw[8:12] in (
        b"isom",
        b"iso2",
        b"mp41",
        b"mp42",
        b"avc1",
        b"M4V ",
        b"dash",
    ):
        offset = 0
        boxes = set()
        while offset + 8 <= len(raw):
            size = int.from_bytes(raw[offset : offset + 4], "big")
            kind = raw[offset + 4 : offset + 8]
            header = 8
            if size == 1:
                header = 16
                size = int.from_bytes(raw[offset + 8 : offset + 16], "big")
            elif size == 0:
                size = len(raw) - offset
            require(
                header <= size <= len(raw) - offset,
                "Broken MP4 box. Export the video as MP4 again.",
            )
            boxes.add(kind)
            offset += size
        require(
            {b"moov", b"mdat"} <= boxes and offset == len(raw),
            "Incomplete MP4. Export the video as MP4 again.",
        )
        ext = ".mp4"
    else:
        try:
            with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG")) as im:
                if im.width * im.height > 24000000:
                    raise ValueError()
                out = io.BytesIO()
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((1920, 1920))
                im.save(out, "JPEG", quality=91)
                raw = out.getvalue()
                ext = ".jpg"
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(400, "Choose JPG, PNG (up to 24 MP) or MP4")
    name = secrets.token_hex(22) + ext
    (folder / name).write_bytes(raw)
    return name


@app.api_route("/fetch/{ticket}", methods=["GET", "HEAD"])
def fetch(ticket: str):
    try:
        name = vault.decrypt(ticket.encode(), ttl=1800).decode()
    except Exception:
        raise HTTPException(404)
    require(
        re.fullmatch("[0-9a-f]{44}\\.(jpg|mp4)", name) and (folder / name).is_file(),
        "Expired",
        404,
    )
    return FileResponse(
        folder / name, media_type="video/mp4" if name.endswith(".mp4") else "image/jpeg"
    )


@app.get("/preview/{pid}")
def preview(pid: int, r: Request):
    uid = workspace(r)["id"]
    with db() as c:
        row = c.execute(
            "select media from posts where id=? and uid=?", (pid, uid)
        ).fetchone()
    require(row and row[0], "Unavailable", 404)
    require(ensure_media(row[0]), "Media unavailable.", 404)
    return FileResponse(folder / row[0])


@app.post("/posts")
async def create(r: Request):
    uid = workspace(r)["id"]
    async with r.form(max_files=1, max_fields=40) as f:
        title = str(f.get("title", "")).strip()
        caption = str(f.get("caption", "")).strip()
        privacy = f.get("privacy", "private")
        kids = f.get("kids", "")
        require(
            f.get("action") in ("draft", "publish"),
            "Choose Save draft or Publish explicitly",
        )
        draft = int(f.get("action") == "draft")
        nonce = str(f.get("request_id", ""))
        require(
            re.fullmatch("[0-9a-f-]{32,40}", nonce),
            "Missing request ID. Reload this page.",
        )
        with db() as c:
            existing = c.execute(
                "select post from requests where uid=? and nonce=?", (uid, nonce)
            ).fetchone()
            if existing:
                return {"id": existing[0], "duplicate": True}
        try:
            ids = set(map(int, f.getlist("account")))
            due = float(f.get("due") or time.time())
            edit = int(f.get("edit") or 0)
        except Exception:
            raise HTTPException(400, "Check account and date")
        require(
            ids and len(ids) <= 25 and math.isfinite(due) and 0 < due < 4102444800,
            "Select 1–25 accounts and a valid date",
        )
        require(
            len(title) <= 100
            and len(caption) <= 5000
            and privacy in ("public", "private", "unlisted"),
            "Check title, caption and visibility",
        )
        with db() as c:
            selected = [
                a
                for a in c.execute("select * from accounts where uid=?", (uid,))
                if a["id"] in ids
            ]
            require(len(selected) == len(ids), "Select your own connected accounts")
            previous = c.execute(
                "select * from posts where id=? and uid=? and draft=1", (edit, uid)
            ).fetchone()
            require(not edit or previous, "Draft unavailable")
        media = previous["media"] if previous and not f.get("remove") else ""
        file = f.get("file")
        raw = await file.read(100000001) if getattr(file, "filename", None) else b""
        require(len(raw) <= 100000000, "Max file size 100 MB")
        platforms = {a["platform"] for a in selected}
        video = raw[4:8] == b"ftyp" if raw else media.endswith(".mp4")
        if not draft:
            for p in platforms:
                require(cfg.ready(p), " ".join(cfg.issues(p)))
        if "linkedin" in platforms:
            require(len(caption) <= 3000, "LinkedIn accepts up to 3,000 characters.")
        if "threads" in platforms:
            require(len(caption) <= 500, "Threads accepts up to 500 characters.")
        if "telegram" in platforms:
            maximum = 1024 if raw or media else 4096
            require(
                len(caption) <= maximum,
                f"Telegram accepts up to {maximum} characters for this post.",
            )
            if video:
                size = (
                    len(raw)
                    if raw
                    else (folder / media).stat().st_size
                    if await asyncio.to_thread(ensure_media, media)
                    else 0
                )
                require(
                    0 < size <= 50000000,
                    "Telegram needs an available video up to 50 MB.",
                )
        if "youtube" in platforms:
            require(video, "Attach an MP4 video for YouTube.")
            require(bool(title), "Enter a YouTube video title.")
            require(
                kids in ("yes", "no"),
                "Select whether the YouTube video is made for kids.",
            )
            require(
                len(caption.encode()) <= 5000,
                "Shorten the YouTube description to 5,000 bytes.",
            )
            require(
                not re.search("[<>]", title), "Remove < and > from the YouTube title."
            )
            require(
                not re.search("[<>]", caption),
                "Remove < and > from the YouTube description.",
            )
        if "instagram" in platforms:
            require(media or raw, "Attach a JPG, PNG or MP4 for Instagram.")
            require(
                len(caption) <= 2200,
                "Shorten the Instagram caption to 2,200 characters.",
            )
        require(caption or media or raw, "Write post text or attach a photo or video.")
        old = previous["media"] if previous else ""
        if raw:
            media = await asyncio.to_thread(store, raw)
        elif media:
            require(
                await asyncio.to_thread(ensure_media, media),
                "Draft file missing. Attach the file again.",
            )

        def persist_post():
            with db() as c:
                c.serialize()
                require(
                    c.execute(
                        "insert into requests values(?,?,null) on conflict do nothing",
                        (uid, nonce),
                    ).rowcount,
                    "Already submitted. Check Activity.",
                    409,
                )
                require(
                    ids.issubset(
                        {
                            a[0]
                            for a in c.execute(
                                "select id from accounts where uid=?", (uid,)
                            )
                        }
                    )
                )
                if raw:
                    save_media(c, media)
                if old and old != media:
                    c.execute("delete from studio_media where name=?", (old,))
                if edit:
                    require(
                        c.execute(
                            "delete from posts where id=? and uid=? and draft=1",
                            (edit, uid),
                        ).rowcount
                    )
                    c.execute("delete from jobs where post=?", (edit,))
                pid = c.execute(
                    "insert into posts(uid,title,caption,media,privacy,due,draft,created,kids) values(?,?,?,?,?,?,?,?,?) returning id",
                    (
                        uid,
                        title,
                        caption,
                        media,
                        privacy,
                        due,
                        draft,
                        time.time(),
                        int(kids == "yes"),
                    ),
                ).fetchone()[0]
                c.execute(
                    "update requests set post=? where uid=? and nonce=?",
                    (pid, uid, nonce),
                )
                for a in selected:
                    c.execute(
                        "insert into jobs(post,account,platform,name,status) values(?,?,?,?,?)",
                        (
                            pid,
                            a["id"],
                            a["platform"],
                            a["name"],
                            "draft" if draft else "queued",
                        ),
                    )
            return pid

        try:
            pid = await asyncio.to_thread(persist_post)
        except Exception:
            if raw:
                (folder / media).unlink(missing_ok=True)
            raise
        if old and old != media:
            (folder / old).unlink(missing_ok=True)
    wake_queue()
    return {"id": pid}


@app.post("/job/{jid}/{action}")
async def job(jid: int, action: str, r: Request):
    uid = workspace(r)["id"]
    with db() as c:
        c.serialize()
        j = c.execute(
            "select jobs.* from jobs join posts on posts.id=jobs.post where jobs.id=? and uid=?",
            (jid, uid),
        ).fetchone()
        require(j)
        if action == "cancel" and j["status"] == "queued":
            c.execute("update jobs set status='cancelled' where id=?", (jid,))
            return {}
        a = c.execute(
            "select * from accounts where id=? and uid=?", (j["account"], uid)
        ).fetchone()
        require(a, "Account disconnected")
        if (action == "retry" and j["status"] == "failed") or (
            action == "resend" and j["status"] == "verify"
        ):
            require(cfg.ready(a["platform"]), "Check the account setup first.")
            c.execute("update jobs set status='queued',error='' where id=?", (jid,))
            wake_queue()
            return {}
        require(action == "stats" and j["status"] == "submitted")
        require(
            a["platform"] in ("facebook", "instagram", "youtube"),
            "Metrics are unavailable for this connection.",
        )
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            data = await metrics(SocialProviders(cfg, client), a, j["remote"])
    except ProviderError as exc:
        raise HTTPException(400, str(exc))
    except Exception:
        raise HTTPException(
            400, "Metrics unavailable. Check permissions and processing status."
        )
    with db() as c:
        require(c.execute(
            """update jobs set metrics=? where id=? and account=?
               and exists(select 1 from accounts where id=? and uid=?)""",
            (json.dumps(data), jid, a["id"], a["id"], uid)
        ).rowcount, "Account disconnected", 409)
    return {}


@app.post("/delete/{pid}")
def delete(pid: int, r: Request):
    uid = workspace(r)["id"]
    with db() as c:
        c.serialize()
        row = c.execute(
            "select media from posts where id=? and uid=?", (pid, uid)
        ).fetchone()
        require(
            row
            and not c.execute(
                "select 1 from jobs where post=? and status in ('sending','queued')",
                (pid,),
            ).fetchone(),
            "Cancel queued deliveries first",
        )
        c.execute("delete from jobs where post=?", (pid,))
        c.execute("delete from posts where id=?", (pid,))
        if row[0]:
            c.execute("delete from studio_media where name=?", (row[0],))
    if row[0]:
        (folder / row[0]).unlink(missing_ok=True)
    return {}


@app.post("/workspaces/{wid}/delete")
async def remove_workspace(wid: int, r: Request):
    require(int(r.headers["content-length"]) < 4096, "Invalid deletion request.")
    account = owner(r)
    space = workspace(r, wid)
    body = await json_object(r)
    password = body.get("password")
    require(body.get("name") == space["name"], "Type the exact workspace name.", 400)
    require(
        isinstance(password, str) and 0 < len(password) <= 128,
        "Enter your current password.",
    )
    with db() as c:
        c.serialize()
        c.execute("delete from deletion_attempts where stamp<?", (time.time() - 900,))
        require(
            c.execute(
                "select count(*) from deletion_attempts where owner=?", (account["id"],)
            ).fetchone()[0]
            < 5,
            "Too many attempts. Wait up to 15 minutes.",
            429,
        )
        c.execute(
            "insert into deletion_attempts values(?,?)", (account["id"], time.time())
        )
    firebase_uid = await asyncio.to_thread(sign_in, account["email"], password)
    files = []
    with db() as c:
        c.serialize()
        # Check the exact owner, active session and name again after the network call.
        row = c.execute(
            """select w.id from workspaces w join users u on w.owner=u.id
            join sessions s on s.uid=u.id where w.id=? and w.name=? and u.id=?
            and u.firebase_uid=? and u.blocked=0 and s.sid=? and s.expires>?""",
            (wid, body["name"], account["id"], firebase_uid, sid(r), time.time()),
        ).fetchone()
        require(row, "Workspace or session unavailable.", 403)
        require(
            not c.execute(
                """select 1 from jobs j join posts p on p.id=j.post
            where p.uid=? and j.status='sending'""",
                (wid,),
            ).fetchone(),
            "A post is being delivered. Wait for it to finish, then try again.",
            409,
        )
        grants = [item[0] for item in c.execute(
            "select token from accounts where uid=? and platform='youtube'", (wid,)
        )]
        files = [
            x[0]
            for x in c.execute(
                "select media from posts where uid=? and media<>''", (wid,)
            )
        ]
        c.execute(
            "delete from studio_media where name in (select media from posts where uid=?)",
            (wid,),
        )
        c.execute("delete from notices where substr(sid,65)=?", (str(wid),))
        c.execute("delete from workspaces where id=? and owner=?", (wid, account["id"]))
        c.execute("delete from deletion_attempts where owner=?", (account["id"],))
    try:
        await asyncio.to_thread(chat_store.delete_turns, account["id"], int(wid), lambda t: True)
    except Exception:
        logging.warning("Chat history cleanup incomplete for a deleted workspace")
    for name in files:
        try:
            if re.fullmatch(r"[a-f0-9]{44}\.(jpg|mp4)", name):
                (folder / name).unlink(missing_ok=True)
        except OSError:
            logging.warning("Temporary media cleanup failed")
    wake_queue()
    if grants and not all(await asyncio.gather(*(revoke_google(g) for g in grants))):
        return {"deleted": True, "warning": MANUAL}
    return {"deleted": True}


def ai_context(r):
    with db() as c:
        account = session_user(c, r)
        space = owned_workspace(c, r, account)
        return account["id"], space["id"], account["email"]


@app.get("/ai/jobs")
async def ai_jobs(r: Request):
    owner_id, space_id, email = ai_context(r)
    return {"enabled": ai_agent.available(email), "mode":"workflow" if ai_agent.workflow_agent.configured() else "direct", "image_enabled": not ai_agent.workflow_agent.configured() or ai_agent.workflow_agent.media_enabled("image"),
            "video_enabled": (not ai_agent.workflow_agent.configured() or ai_agent.workflow_agent.media_enabled("video")) and ai_agent.cap("ONEINFER_VIDEO_DAILY_LIMIT", 5, 500)>0,
            "models": ai_agent.model_labels(), "video_options": ai_agent.video_options(),
            "jobs": await asyncio.to_thread(ai_agent.all_turns, owner_id, space_id)}


@app.post("/ai/generate")
async def ai_generate(r: Request):
    owner_id, space_id, email = ai_context(r)
    require(ai_agent.available(email), "AI Studio is not enabled for your account.", 403)
    try:
        if r.headers.get("content-type","").startswith("multipart/form-data"):
            async with r.form(max_files=1,max_fields=1,max_part_size=8192) as f:
                try:
                    body = json.loads(f.get("options",""))
                except (ValueError,TypeError):
                    raise ai_agent.AgentError("Invalid attachment request.") from None
                options = ai_agent.validate_options(body)
                upload = f.get("attachment")
                require(getattr(upload,"filename",None), "Choose a photo or MP4 attachment.")
                raw = await upload.read(ai_agent.MAX_MEDIA+1)
                require(len(raw)<=ai_agent.MAX_MEDIA, "Attachment exceeds 50 MB.",413)
                result = await ai_agent.start(owner_id,space_id,options,(raw,upload.filename))
        else:
            options = ai_agent.validate_options(await json_object(r))
            result = await ai_agent.start(owner_id,space_id,options)
        return ai_agent.snapshot(result)
    except ai_agent.AgentError as exc:
        raise HTTPException(400,str(exc)) from None


@app.post("/ai/workflow-callback")
async def ai_workflow_callback(r: Request):
    body = await json_object(r)
    require(ai_agent.workflow_agent.deliver(body.get("request_id"), body.get("result", body)),
            "Unknown or finished request.", 404)
    return {}


async def ai_file(owner_id, space_id, job_id, field):
    """From the running server if still there, otherwise from saved history."""
    job = next((j for j in ai_agent.owned_jobs(owner_id,space_id) if j["id"]==job_id),None)
    if job and job.get(field) and job[field].is_file():
        return job[field]
    return await asyncio.to_thread(chat_store.media, owner_id, space_id, job_id, field)


@app.post("/ai/chats/{conversation_id}/delete")
async def ai_delete_chat(conversation_id: str, r: Request):
    owner_id, space_id, _ = ai_context(r)
    require(re.fullmatch(r"[a-f0-9]{32}", conversation_id), "Unknown chat.", 404)
    mine = [j for j in ai_agent.owned_jobs(owner_id,space_id)
            if j.get("conversation_id", ai_agent.LEGACY_CHAT)==conversation_id]
    require(all(j["status"]!="running" for j in mine), "Wait for this chat to finish replying.", 409)
    await asyncio.to_thread(chat_store.delete_turns, owner_id, space_id,
                            lambda t: t["conversation_id"]==conversation_id)
    for job in mine:
        if job.get("dir"):
            job["dir"].cleanup()
        ai_agent.jobs.pop(job["id"],None)
    return {}


@app.get("/ai/media/{job_id}")
async def ai_media(job_id: str, r: Request):
    owner_id, space_id, _ = ai_context(r)
    path = await ai_file(owner_id,space_id,job_id,"media")
    require(path, "Creative preview expired or unavailable.",404)
    return FileResponse(path,media_type="video/mp4" if path.suffix==".mp4" else "image/jpeg")


@app.get("/ai/attachment/{job_id}")
async def ai_attachment(job_id: str, r: Request):
    owner_id, space_id, _ = ai_context(r)
    path = await ai_file(owner_id,space_id,job_id,"attachment")
    require(path, "Attachment expired or unavailable.",404)
    return FileResponse(path,media_type="video/mp4" if path.suffix==".mp4" else "image/jpeg")


@app.post("/ai/discard/{job_id}")
async def ai_discard(job_id: str, r: Request):
    owner_id, space_id, _ = ai_context(r)
    result = next((j for j in ai_agent.owned_jobs(owner_id,space_id) if j["id"]==job_id),None)
    require(result and result["status"]!="running", "Creative unavailable or still generating.",404)
    if result.get("dir"):
        result["dir"].cleanup()
    await asyncio.to_thread(chat_store.delete_turns, owner_id, space_id, lambda t: t["id"]==job_id)
    ai_agent.jobs.pop(job_id,None)
    return {}
