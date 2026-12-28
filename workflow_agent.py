"""AgentWorks text webhook adapter. No publishing, no credentials in responses."""
import asyncio
import hmac
import json
import logging
import os
import re
import secrets
from urllib.parse import urlsplit

import httpx

PLATFORMS = ("instagram", "facebook", "youtube")
MAX_RESPONSE = 512_000
WRAPPERS = ("result","output","data","body","response","final_output","outputs","text")
logger = logging.getLogger("studio.workflow")
CALLBACK_WAIT = 180
# Runs waiting for the workflow to POST its result back. In memory: one web worker.
pending = {}


class WorkflowError(Exception):
    pass


def configured():
    return bool(os.getenv("ONEINFER_WORKFLOW_URL", "").strip())


def webhook_url():
    raw = os.getenv("ONEINFER_WORKFLOW_URL", "").strip()
    try:
        u = urlsplit(raw)
        host = (u.hostname or "").lower()
        if (not raw or len(raw) > 8192 or any(c.isspace() or ord(c)<32 for c in raw)
                or u.scheme != "https" or u.username or u.password or u.fragment
                or u.port not in (None, 443) or not u.path.strip("/")
                or not any(host == domain or host.endswith("." + domain)
                           for domain in ("oneinfer.ai", "oneinfer.com"))):
            raise ValueError()
        return raw
    except ValueError:
        raise WorkflowError("Set the full private HTTPS OneInfer workflow webhook URL in ONEINFER_WORKFLOW_URL.") from None


def usable():
    try:
        webhook_url()
        token = os.getenv("ONEINFER_WORKFLOW_TOKEN", "")
        return len(token) <= 8192 and not any(ord(c)<32 or ord(c)>126 for c in token)
    except WorkflowError:
        return False


def callback_secret():
    value = os.getenv("ONEINFER_CALLBACK_SECRET", "").strip()
    return value if len(value) >= 16 else ""


def callback_authorized(value):
    secret = callback_secret()
    return bool(secret) and hmac.compare_digest(str(value).encode(), secret.encode())


def deliver(request_id, result):
    """Hand a called-back result to its waiting run. Each ID is accepted once."""
    waiting = pending.get(request_id) if isinstance(request_id, str) else None
    if waiting is None or waiting.done():
        return False
    waiting.set_result(result)
    return True


def request_body(options, has_attachment=False):
    # Match the tested AgentWorks trigger: body.prompt and body.platforms.
    prompt = options["prompt"]
    history = []
    for turn in options.get("context", [])[-2:]:
        copy = turn.get("creative") or {}
        history.append({"prompt":str(turn.get("prompt",""))[:220],
                        "response":str(turn.get("reply",""))[:180],
                        "caption":str(copy.get("caption",""))[:450]})
    if history:
        prompt = ("Previous chat context (reference only): " + json.dumps(history,ensure_ascii=False)
                  + "\nLatest request: " + prompt)
    if has_attachment:
        prompt += "\nThe user attached their own media locally. Write caption text from their description only; do not claim to have seen the attachment."
    return {"prompt":prompt, "platforms":list(PLATFORMS)}


def as_object(value):
    """A dict, or a dict serialized as text (optionally inside a code fence)."""
    if isinstance(value, str):
        text = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", value.strip(), flags=re.I)
        if text.startswith("{"):
            try:
                value = json.loads(text)
            except ValueError:
                return None
    return value if isinstance(value, dict) else None


def nested_output(obj):
    keys = list(WRAPPERS) + [k for k in obj if re.sub(r"[^a-z]", "", str(k).lower()) == "returntext"]
    return next((found for found in (as_object(obj.get(k)) for k in keys) if found is not None), None)


def unwrap(payload):
    """Recognize final JSON directly or through common explicit output wrappers.
    Do not search execution traces, guess polling endpoints or count a run receipt as success.
    """
    obj = as_object(payload)
    if obj is None:
        raise WorkflowError("Workflow response must be a JSON object.")
    seen = [obj]
    for _ in range(6):
        if str(obj.get("status","")).lower() in ("failed","error","failure") or obj.get("error") and not obj.get("generation_type"):
            raise WorkflowError("The workflow reported an error. Inspect the run in OneInfer.")
        if "generation_type" in obj:
            return obj
        obj = nested_output(obj)
        if obj is None:
            break
        seen.append(obj)
    states = {str(o.get("status","")).lower() for o in seen}
    has_run = any(k in o for o in seen for k in ("run_id","execution_id","runId","executionId"))
    finished = states & {"completed","complete","success","succeeded"}
    if states & {"queued","running","accepted","pending","processing","started","in_progress"} or has_run and len(seen) == 1 and not finished:
        raise WorkflowError("OneInfer accepted the run but did not return its final JSON. Inspect the run in AgentWorks; configure the webhook to return the completed output. Do not retry blindly.")
    raise WorkflowError("The webhook replied, but no final draft JSON was found in the response. Ask your administrator to check the server log for the response fields. Do not retry blindly.")


def response_shape(value, depth=0):
    """Field names and value types only. Values can hold private content, so never log them."""
    obj = as_object(value)
    if obj is None:
        return type(value).__name__
    if depth >= 3:
        return "object"
    shape = {re.sub(r"[^\w -]", "", str(k))[:30]: response_shape(v, depth+1) for k, v in list(obj.items())[:15]}
    return {"json_text": shape} if isinstance(value, str) else shape


def clean(value, limit):
    return value.strip().replace("<","").replace(">","")[:limit] if isinstance(value,str) else ""


def tags(values, limit=20, hashtag=True):
    if not isinstance(values,list):
        return ""
    out = []
    for value in values[:limit]:
        if not isinstance(value,str):
            continue
        if hashtag:
            word = re.sub(r"[^\w]", "", value.lstrip("#"))[:40]
            value = "#" + word if word else ""
        else:
            value = clean(value,80)
        if value and value not in out:
            out.append(value)
    return (" " if hashtag else ", ").join(out)[:400]


def parse_result(payload):
    obj = unwrap(payload)
    if obj.get("status") != "success":
        raise WorkflowError("The workflow did not report a successful final result.")
    if obj.get("published") is not False:
        raise WorkflowError("Unexpected workflow publishing status. The workflow must generate drafts only.")
    kind = obj.get("generation_type")
    if kind not in ("content","image","video","combined"):
        raise WorkflowError("The workflow returned an unsupported generation type.")
    content = obj.get("content")
    if not isinstance(content,dict):
        if kind != "content":
            return {}, "Image and video generation are not enabled in this workflow integration yet. Ask for text content or upload your own media."
        raise WorkflowError("Workflow output has no platform content.")
    topic = clean(obj.get("topic"),100) or "Social media draft"
    variants = {}
    for key, value in content.items():
        platform = str(key).lower()
        if platform not in PLATFORMS or not isinstance(value,dict):
            continue
        caption = clean(value.get({"instagram":"caption","facebook":"post_text","youtube":"description"}[platform]),5000)
        if not caption:
            continue
        title = clean(value.get("title"),100) or topic
        variants[platform] = {
            "title":title,"caption":caption,"hashtags":tags(value.get("hashtags"),10),
            "cta":clean(value.get("cta"),100),"visual_prompt":"",
            "keywords":tags(value.get("tags"),20,False) if platform=="youtube" else "",
        }
    if not variants:
        if kind in ("image","video","combined"):
            return {}, "Media generation is not enabled yet. Ask for text content or upload your own media."
        raise WorkflowError("The workflow returned no usable Instagram, Facebook or YouTube draft.")
    reply = "Your draft content is ready. Review a platform version before publishing."
    if kind != "content":
        reply += " Only text was imported; generated image and video output are not supported yet."
    return variants, reply


async def invoke(options, attachment=False, transport=None):
    body = request_body(options, attachment)
    request_id = ""
    if callback_secret():
        request_id = body["request_id"] = secrets.token_hex(16)
        # Registered before sending: the callback can arrive before the receipt.
        pending[request_id] = asyncio.get_running_loop().create_future()
    try:
        return await run(body, pending.get(request_id), transport)
    finally:
        pending.pop(request_id, None)


async def run(body, waiting, transport):
    url = webhook_url()
    if not usable():
        raise WorkflowError("Invalid workflow authentication configuration.")
    token = os.getenv("ONEINFER_WORKFLOW_TOKEN","").strip()
    headers = {"Accept":"application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180,connect=15),trust_env=False,
                                     follow_redirects=False,transport=transport) as client:
            async with client.stream("POST",url,json=body,headers=headers) as response:
                code = response.status_code
                if code in (401,403):
                    raise WorkflowError("Webhook authorization failed. Verify its URL, activation and required authentication.")
                if code == 402:
                    raise WorkflowError("Insufficient OneInfer credits. Contact your organization administrator.")
                if code == 429:
                    raise WorkflowError("Workflow rate limit reached. Try again later.")
                if code in (404,410):
                    raise WorkflowError("Workflow webhook is unavailable. Verify the active URL in AgentWorks.")
                if code in (400,422):
                    raise WorkflowError("Workflow rejected the input. Check its webhook prompt and platforms mapping.")
                if not 200 <= code < 300:
                    raise WorkflowError(f"Workflow returned HTTP {code}. Inspect its execution before retrying.")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data)>MAX_RESPONSE:
                        raise WorkflowError("Workflow output exceeds the supported response size.")
    except (httpx.HTTPError, TimeoutError):
        raise WorkflowError("Webhook connection interrupted or timed out. Check AgentWorks history before retrying; no automatic retry was made.") from None
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeError):
        raise WorkflowError(
            "The webhook did not return valid JSON. "
            "Inspect the response in AgentWorks."
        ) from None

    if waiting is not None and code == 202:
        try:
            payload = await asyncio.wait_for(waiting, CALLBACK_WAIT)
        except TimeoutError:
            raise WorkflowError("The workflow started but did not send its result back. Check its HTTP Request step in AgentWorks before retrying.") from None
    try:
        return parse_result(payload)
    except WorkflowError:
        logger.warning("AgentWorks response not usable: HTTP %s, fields %s", code, json.dumps(response_shape(payload)))
        raise
