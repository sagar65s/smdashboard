import asyncio
import logging
import time
from urllib.parse import urlsplit

import httpx

from media_prep import instagram_delivery_copy
from providers import ProviderError, SocialProviders, failure
from settings import cfg, db, folder, origin, seal, unseal, vault
from storage import ensure_media


async def authorize(api, a):
    p = a["platform"]
    if not cfg.ready(p):
        raise ProviderError(message=" ".join(cfg.issues(p)))
    original = unseal(a["token"])
    token = await api.refresh_if_needed(p, original)
    if token != original:
        with db() as c:
            c.execute(
                "update accounts set token=? where id=? and uid=? and token=?",
                (seal(token), a["id"], a["uid"], a["token"]),
            )
    choices = await api.accounts(p, token)
    selected = next((x for x in choices if x["id"] == a["remote"]), None)
    if not selected or (p == "youtube" and len(choices) != 1):
        raise ProviderError(True)
    if p == "facebook":
        if selected.get("tasks") is not None and not set(
            selected["tasks"]
        ).intersection(
            {
                "CREATE_CONTENT",
                "MANAGE",
                "PROFILE_PLUS_CREATE_CONTENT",
                "PROFILE_PLUS_FULL_CONTROL",
            }
        ):
            raise ProviderError(
                message="Facebook Page missing content creation access. Ask the Page admin, then reconnect."
            )
        if not selected.get("page"):
            raise ProviderError(True)
        token = {"access_token": selected["page"]}
    return {"Authorization": "Bearer " + token["access_token"]}, (
        {}
        if p not in ("facebook", "instagram")
        else {"appsecret_proof": api.app_secret_proof(p, token)}
    )


async def send(api, a, j):
    p = a["platform"]
    headers, proof = await authorize(api, a)
    if p in ("telegram", "linkedin", "threads"):
        from channels import deliver

        return await deliver(
            api, a, j, headers, folder / j["media"] if j["media"] else None
        )
    base = api.facebook + "/" + a["remote"]
    path = folder / j["media"]
    video = path.suffix == ".mp4"
    if p == "youtube":
        meta = {
            "snippet": {"title": j["title"], "description": j["caption"]},
            "status": {
                "privacyStatus": j["privacy"],
                "selfDeclaredMadeForKids": bool(j["kids"]),
            },
        }
        r = await api.client.post(
            "https://www.googleapis.com/upload/youtube/v3/videos",
            params={"part": "snippet,status", "uploadType": "resumable"},
            json=meta,
            headers={
                **headers,
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(path.stat().st_size),
            },
        )
        if not r.is_success:
            try:
                details = r.json()
            except ValueError:
                details = {}
            raise failure(r, details)
        loc = r.headers.get("location", "")
        addr = urlsplit(loc)
        if (
            not r.is_success
            or addr.scheme != "https"
            or not (addr.hostname or "").endswith(".googleapis.com")
        ):
            raise ProviderError()

        async def chunks():
            with path.open("rb") as src:
                while chunk := src.read(524288):
                    yield chunk

        result = await api.request(
            "PUT",
            loc,
            headers={
                **headers,
                "Content-Type": "video/mp4",
                "Content-Length": str(path.stat().st_size),
            },
            content=chunks(),
        )
    elif p == "facebook":
        if not j["media"]:
            result = await api.request(
                "POST",
                base + "/feed",
                headers=headers,
                data={**proof, "message": j["caption"]},
            )
        else:
            endpoint = (
                base.replace("graph.facebook.com", "graph-video.facebook.com")
                + "/videos"
                if video
                else base + "/photos"
            )
            fields = (
                {"description": j["caption"], "title": j["title"]}
                if video
                else {"caption": j["caption"]}
            )
            with path.open("rb") as f:
                result = await api.request(
                    "POST",
                    endpoint,
                    headers=headers,
                    data={**proof, **fields},
                    files={
                        "source": (path.name, f, "video/mp4" if video else "image/jpeg")
                    },
                )
    else:
        async with instagram_delivery_copy(path) as delivery:
            result = await publish_instagram(
                api, base, headers, proof, delivery, j["caption"]
            )
    remote = result.get("post_id") or result.get("id")
    if not remote:
        raise ProviderError(
            message="No post ID received. Verify on platform.", uncertain=True
        )
    return str(remote)


async def publish_instagram(api, base, headers, proof, path, caption):
    video = path.suffix == ".mp4"
    link = origin + "/fetch/" + vault.encrypt(path.name.encode()).decode()
    try:
        async with api.client.stream(
            "GET", link, headers={"Range": "bytes=0-63"}, timeout=18
        ) as check:
            if check.status_code not in (200, 206) or not check.headers.get(
                "content-type", ""
            ).startswith("video/mp4" if video else "image/jpeg"):
                raise ProviderError(
                    message=f"Instagram media URL failed (HTTP {check.status_code}). Remove login, redirect or warning pages on /fetch/."
                )
            async for part in check.aiter_bytes(64):
                if not (
                    part[4:8] == b"ftyp"
                    if video
                    else part.startswith(bytes.fromhex("ffd8"))
                ):
                    raise ProviderError(
                        message="Media URL returned the wrong file. Check the HTTPS proxy."
                    )
                break
            else:
                raise ProviderError(message="Public media response was empty.")
    except httpx.HTTPError as exc:
        raise ProviderError(
            message="Cannot reach Instagram media URL. Check HTTPS, public hostname, certificate and /fetch/ route."
        ) from exc
    fields = (
        {"video_url": link, "media_type": "REELS"} if video else {"image_url": link}
    )
    container = await api.request(
        "POST",
        base + "/media",
        headers=headers,
        data={**fields, **proof, "caption": caption},
    )
    cid = container["id"]
    for i in range(12):
        status = await api.request(
            "GET",
            api.facebook + "/" + cid,
            headers=headers,
            params={**proof, "fields": "status_code"},
        )
        if status["status_code"] == "FINISHED":
            break
        if status["status_code"] in ("ERROR", "EXPIRED"):
            raise ProviderError(
                message="Instagram processing "
                + status["status_code"]
                + ". Check JPEG or Reel format and public media access."
            )
        await asyncio.sleep(25)
    else:
        raise ProviderError(
            message="Instagram processing did not finish in 5 minutes. No publish request sent."
        )
    return await api.request(
        "POST",
        base + "/media_publish",
        headers=headers,
        data={**proof, "creation_id": cid},
    )


async def metrics(api, a, remote):
    headers, proof = await authorize(api, a)
    p = a["platform"]
    if p == "youtube":
        data = await api.request(
            "GET",
            "https://www.googleapis.com/youtube/v3/videos",
            headers=headers,
            params={"id": remote, "part": "statistics,status"},
        )
        item = data["items"][0]
        return {
            **item["statistics"],
            "visibility": item["status"]["privacyStatus"],
            "processing": item["status"]["uploadStatus"],
        }
    fields = (
        "like_count,comments_count"
        if p == "instagram"
        else "reactions.limit(0).summary(true),comments.limit(0).summary(true)"
    )
    data = await api.request(
        "GET",
        api.facebook + "/" + remote,
        headers=headers,
        params={**proof, "fields": fields},
    )
    return {
        k: (v.get("summary", {}).get("total_count") if isinstance(v, dict) else v)
        for k, v in data.items()
        if k != "id"
    }


async def work(platform=None):
    with db() as c:
        c.serialize()
        j = c.execute(
            """select posts.*,jobs.id jid,jobs.account from jobs join posts on posts.id=jobs.post join workspaces on workspaces.id=posts.uid join users on users.id=workspaces.owner
        where blocked=0 and (cast(? as text) is null or jobs.platform=?) and status='queued' and due<=? order by due,jobs.id limit 1""",
            (platform, platform, time.time()),
        ).fetchone()
        if not j:
            return False
        a = c.execute(
            "select * from accounts where id=? and uid=?", (j["account"], j["uid"])
        ).fetchone()
        c.execute(
            "update jobs set status='sending',started=? where id=?",
            (time.time(), j["jid"]),
        )
    status, error, remote = "failed", "Account unavailable", None
    if a:
        try:
            if j["media"] and not await asyncio.to_thread(ensure_media, j["media"]):
                raise ProviderError(
                    message="Uploaded file is missing. Restore the media or create a new post."
                )
            async with httpx.AsyncClient(timeout=180) as client:
                remote = await send(SocialProviders(cfg, client), a, j)
            status, error = "submitted", ""
        except ProviderError as e:
            error = str(e)
            if e.uncertain:
                status = "verify"
        except Exception as exc:
            logging.error(
                "Delivery %s job %d: %s", a["platform"], j["jid"], type(exc).__name__
            )
            status, error = (
                "verify",
                "Result unknown. Check the destination before resending.",
            )
    with db() as c:
        c.execute(
            "update jobs set status=?,error=?,remote=? where id=?",
            (status, error, remote, j["jid"]),
        )
    return True


_signal = None


def wake_queue():
    if _signal is not None:
        _signal.set()


def next_delay(enabled):
    with db() as c:
        c.serialize()
        # Do not interrupt a delivery still running on the previous Render instance.
        c.execute(
            "update jobs set status='verify',error='Interrupted. Check destination before retry.' where status='sending' and started<?",
            (time.time() - 3600,),
        )
        if not enabled:
            return 3600
        marks = ",".join("?" for _ in enabled)
        due = c.execute(
            f"""select min(p.due) from jobs j join posts p on j.post=p.id
            join workspaces w on p.uid=w.id join users u on w.owner=u.id
            where u.blocked=0 and j.status='queued' and j.platform in ({marks})""",
            tuple(enabled),
        ).fetchone()[0]
        return max(0, due - time.time()) if due is not None else 3600


async def worker():
    global _signal
    _signal = asyncio.Event()
    enabled = [p for p in cfg.credentials if cfg.ready(p)]
    try:
        while True:
            _signal.clear()
            try:
                delay = await asyncio.to_thread(next_delay, enabled)
                if delay <= 0:
                    await asyncio.gather(*(work(p) for p in enabled))
                    continue
            except Exception as exc:
                logging.warning("Queue unavailable: %s", type(exc).__name__)
                delay = 30
            try:
                await asyncio.wait_for(_signal.wait(), timeout=min(3600, delay))
            except asyncio.TimeoutError:
                pass
    finally:
        _signal = None
