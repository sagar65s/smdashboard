"""Additional publishing adapters. Never report request URLs or upstream secrets."""

import asyncio
import re
from urllib.parse import urlsplit
import httpx
from providers import ProviderError, failure
from settings import origin, vault


async def telegram(client, token, method, data=None, files=None):
    sending = method.startswith("send")
    try:
        response = await client.post(
            f"https://api.telegram.org/bot{token}/{method}", data=data, files=files
        )
        body = response.json()
    except (ValueError, httpx.HTTPError):
        raise ProviderError(
            message="Telegram did not confirm the request. Check the channel before retrying.",
            uncertain=sending,
        ) from None
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("result"), dict)
        or not body.get("ok")
        or not response.is_success
    ):
        code = response.status_code
        detail = {
            401: "Check the BotFather token.",
            404: "Check the BotFather token.",
            429: "Wait before sending again.",
            403: "Grant the bot administrator access and Post Messages permission.",
        }.get(
            code,
            "Check the channel ID, admin rights and media."
            if sending
            else "Check the channel ID and add the bot as an administrator.",
        )
        raise ProviderError(
            message=f"Telegram HTTP {code}. {detail}",
            uncertain=sending and (code >= 500 or code == 200),
        )
    return body["result"]


async def telegram_channel(client, key, channel):
    bot = await telegram(client, key, "getMe")
    if not bot.get("is_bot") or str(bot.get("id")) != key.split(":")[0]:
        raise ProviderError(True)
    chat = await telegram(client, key, "getChat", {"chat_id": channel})
    if chat.get("type") != "channel" or not chat.get("id"):
        raise ProviderError(
            message="Choose a Telegram channel. Groups and private chats are unsupported."
        )
    member = await telegram(
        client, key, "getChatMember", {"chat_id": chat["id"], "user_id": bot["id"]}
    )
    if (
        member.get("status") != "administrator"
        or member.get("can_post_messages") is not True
    ):
        raise ProviderError(
            message="Make the bot a channel administrator with Post Messages enabled."
        )
    return {"id": str(chat["id"]), "name": chat.get("title") or str(chat["id"])}


async def send_channel(client, key, channel, path, text):
    fields = {"chat_id": channel}
    if not path:
        result = await telegram(client, key, "sendMessage", dict(fields, text=text))
    else:
        video = path.suffix == ".mp4"
        kind = "video" if video else "photo"
        if video and path.stat().st_size > 50000000:
            raise ProviderError(message="Telegram video exceeds 50 MB.")
        with path.open("rb") as media:
            result = await telegram(
                client,
                key,
                "send" + kind.title(),
                dict(fields, caption=text),
                {
                    kind: (
                        "post" + path.suffix,
                        media,
                        "video/mp4" if video else "image/jpeg",
                    )
                },
            )
    return result.get("message_id")


async def send_threads(api, headers, profile, path, text):
    graph = "https://graph.threads.net/v1.0/"
    fields = {"media_type": "TEXT"}
    if text:
        fields["text"] = text
    if path:
        video = path.suffix == ".mp4"
        fields["media_type"] = "VIDEO" if video else "IMAGE"
        fields["video_url" if video else "image_url"] = (
            origin + "/fetch/" + vault.encrypt(path.name.encode()).decode()
        )
    container = await api.request(
        "POST", graph + profile + "/threads", headers=headers, data=fields
    )
    cid = str(container.get("id") or "")
    if not cid.isdigit():
        raise ProviderError(message="Threads could not prepare the post.")
    for _ in range(30):
        info = await api.request(
            "GET",
            graph + cid,
            headers=headers,
            params={"fields": "status,error_message"},
        )
        state = info.get("status")
        if state == "FINISHED":
            break
        if state == "PUBLISHED":
            raise ProviderError(
                message="Threads reports a published post. Check the profile.",
                uncertain=True,
            )
        if state in ("ERROR", "EXPIRED"):
            raise ProviderError(
                message="Threads rejected the container. Check the text, media format and public HTTPS fetch URL."
            )
        await asyncio.sleep(5)
    else:
        raise ProviderError(
            message="Threads processing timed out before publication. Retry later."
        )
    return (
        await api.request(
            "POST",
            graph + profile + "/threads_publish",
            headers=headers,
            data={"creation_id": cid},
        )
    ).get("id")


async def li_request(client, method, url, headers, *, publishing=False, **kwargs):
    try:
        response = await client.request(
            method, url, headers=headers, follow_redirects=False, **kwargs
        )
    except httpx.HTTPError:
        raise ProviderError(
            message="LinkedIn connection failed. Check the profile before retrying.",
            uncertain=publishing,
        ) from None
    if not response.is_success:
        error = failure(response, {})
        raise ProviderError(
            error.invalid, "LinkedIn · " + str(error), publishing and error.uncertain
        )
    return response


async def li_media(client, headers, author, path):
    video = path.suffix == ".mp4"
    kind = "video" if video else "image"
    base = "https://api.linkedin.com/rest/" + kind + "s"
    req = {"owner": author}
    size = path.stat().st_size
    if video:
        req.update(fileSizeBytes=size, uploadCaptions=False, uploadThumbnail=False)
    start = await li_request(
        client,
        "POST",
        base + "?action=initializeUpload",
        headers,
        json={"initializeUploadRequest": req},
    )
    info = start.json()["value"]
    urn = info[kind]
    parts = (
        info["uploadInstructions"]
        if video
        else [{"uploadUrl": info["uploadUrl"], "firstByte": 0, "lastByte": size - 1}]
    )
    tags = []
    with path.open("rb") as source:
        for part in parts:
            url = part["uploadUrl"]
            target = urlsplit(url)
            if (
                target.scheme != "https"
                or target.hostname
                not in ("www.linkedin.com", "api.linkedin.com", "linkedin.com")
                or target.port not in (443, None)
                or target.username
            ):
                raise ProviderError(
                    message="LinkedIn returned an unexpected upload host."
                )
            first, last = int(part["firstByte"]), min(int(part["lastByte"]), size - 1)
            if first != source.tell() or last < first:
                raise ProviderError(message="Invalid LinkedIn upload range.")
            raw = source.read(last - first + 1)
            upload_headers = {"Content-Type": "application/octet-stream"}
            if not video:
                upload_headers["Authorization"] = headers["Authorization"]
            reply = await li_request(client, "PUT", url, upload_headers, content=raw)
            if video:
                tag = reply.headers.get("etag", "").strip('"')
                if not tag:
                    raise ProviderError(
                        message="LinkedIn did not confirm a video part."
                    )
                tags.append(tag)
        if source.tell() != size:
            raise ProviderError(message="LinkedIn did not request the full file.")
    if video:
        final = {
            "video": urn,
            "uploadToken": info.get("uploadToken", ""),
            "uploadedPartIds": tags,
        }
        await li_request(
            client,
            "POST",
            base + "?action=finalizeUpload",
            headers,
            json={"finalizeUploadRequest": final},
        )
        # Some member-only grants allow writing but prohibit reading asset state.
        for _ in range(30):
            try:
                status = await client.get(base + "/" + urn, headers=headers)
            except httpx.HTTPError:
                raise ProviderError(
                    message="LinkedIn video processing could not be confirmed."
                ) from None
            if status.status_code == 403:
                await asyncio.sleep(5)
                break
            if not status.is_success:
                raise failure(status, {})
            state = status.json().get("status")
            if state == "AVAILABLE":
                break
            if state in ("PROCESSING_FAILED", "FAILED"):
                raise ProviderError(message="LinkedIn could not process this MP4.")
            await asyncio.sleep(5)
        else:
            raise ProviderError(message="LinkedIn processing timed out. Retry later.")
    return urn


async def send_linkedin(api, headers, remote, path, text):
    headers = {
        **headers,
        "LinkedIn-Version": api.settings.linkedin_version,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    author = "urn:li:person:" + remote
    # Escape Rest.li little-text markup so captions remain literal.
    commentary = re.sub(r"([\\|{}@\[\]()<>#*~_])", lambda m: "\\" + m[0], text)
    post = {
        "author": author,
        "commentary": commentary,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if path:
        urn = await li_media(api.client, headers, author, path)
        post["content"] = {"media": {"id": urn}}
    response = await li_request(
        api.client,
        "POST",
        "https://api.linkedin.com/rest/posts",
        headers,
        publishing=True,
        json=post,
    )
    return response.headers.get("x-restli-id")


async def deliver(api, account, job, headers, path):
    platform = account["platform"]
    remote = account["remote"]
    text = job["caption"]
    if platform == "telegram":
        result = await send_channel(
            api.client,
            headers["Authorization"].removeprefix("Bearer "),
            remote,
            path,
            text,
        )
    elif platform == "linkedin":
        result = await send_linkedin(api, headers, remote, path, text)
    elif platform == "threads":
        result = await send_threads(api, headers, remote, path, text)
    else:
        raise ProviderError(message="Unknown destination.")
    if not result:
        raise ProviderError(
            message="No post ID received. Check the destination before retrying.",
            uncertain=True,
        )
    return str(result)
