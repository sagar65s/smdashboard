"""AgentWorks text webhook adapter. No publishing, no credentials in responses."""
import json
import os
import re
from urllib.parse import urlsplit

import httpx

PLATFORMS = ("instagram", "facebook", "youtube")
MAX_RESPONSE = 512_000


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


def unwrap(payload):
    """Recognize final JSON directly or through common explicit output wrappers.
    Do not search execution traces, guess polling endpoints or count a run receipt as success.
    """
    if not isinstance(payload, dict):
        raise WorkflowError("Workflow response must be a JSON object.")
    obj = payload
    for _ in range(5):
        if obj.get("status") in ("failed","error","failure") or obj.get("error") and not obj.get("generation_type"):
            raise WorkflowError("The workflow reported an error. Inspect the run in OneInfer.")
        if "generation_type" in obj:
            return obj
        nested = next((obj[k] for k in ("result","output","data","body") if isinstance(obj.get(k),dict)),None)
        if nested is None:
            break
        obj = nested
    if any(k in payload or k in obj for k in ("run_id","execution_id","runId","executionId")) or str(obj.get("status","")).lower() in ("queued","running","accepted","pending"):
        raise WorkflowError("OneInfer accepted the run but did not return its final JSON. Inspect the run in AgentWorks; configure the webhook to return the completed output. Do not retry blindly.")
    raise WorkflowError("The webhook did not return the expected final workflow JSON. Inspect the external response and workflow output.")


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
            async with client.stream("POST",url,json=request_body(options,attachment),headers=headers) as response:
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

    # Temporary safe diagnostics for AgentWorks response
    diagnostic_obj = payload if isinstance(payload, dict) else {}

    for _ in range(5):
        nested = next(
            (
                diagnostic_obj.get(key)
                for key in ("result", "output", "data", "body")
                if isinstance(diagnostic_obj.get(key), dict)
            ),
            None,
        )
        if nested is None:
            break
        diagnostic_obj = nested

    if "generation_type" not in diagnostic_obj:
        run_keys = ("run_id", "execution_id", "runId", "executionId")

        print(
            "[AgentWorks response diagnostic] "
            + json.dumps(
                {
                    "http_status": code,
                    "content_type": response.headers.get("content-type", ""),
                    "response_status": diagnostic_obj.get("status"),
                    "response_keys": sorted(diagnostic_obj.keys())[:25],
                    "run_reference_fields": [
                        key for key in run_keys
                        if key in payload or key in diagnostic_obj
                    ],
                },
                ensure_ascii=True,
            )
        )

    return parse_result(payload)
