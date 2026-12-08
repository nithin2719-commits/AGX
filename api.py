#!/usr/bin/env python3
"""OpenAI-compatible API for AGX, served by dashboard.py under /v1.

Any OpenAI client (the openai SDK, opencode, Cherry Studio, curl, the agx
terminal client with --remote) can use AGX as one endpoint that picks the
best free model and falls back on its own when one is busy:

  base_url  http://127.0.0.1:8765/v1   (or the tailnet address)
  api_key   the token in ~/agent-team/state/token

Models (GET /v1/models lists them all)
  agx/auto                 the best free model for the job, falls back on its own
  agx/<task>               code, reason, vision, cyber, quick, write
  agx/small|big|vision     one size
  <provider>/<model>       one exact model, e.g. opencode/big-pickle

Endpoints
  GET  /v1/models
  POST /v1/chat/completions    messages, model, stream, temperature; image_url parts work
  POST /v1/images/generations  prompt, model (auto|flux-fast|flux-dev|pollinations|hf-flux),
                               size ("1344x768") or aspect ("16:9"), response_format, seed
  POST /v1/images/edits        JSON: image (data: URL or /media/ path), prompt - a remix
  GET  /v1/images              the gallery, newest first
  GET  /v1/health              what is ready right now
"""
import base64, binascii, ipaddress, json, re, socket, time, urllib.error, urllib.parse, urllib.request, uuid

import images
import providers
from providers import PROVIDERS, RECOMMEND, TIERS, ProviderError

SYSTEM = ("You are AGX, a helpful, precise assistant. Answer concisely in Markdown. Put any code "
          "in fenced code blocks with a language tag, and use tables or lists when they help.")
MAX_IMG = 8 * 1024 * 1024


class ApiError(Exception):
    def __init__(self, code, msg, kind="invalid_request_error"):
        super().__init__(msg)
        self.code, self.kind = code, kind

    def body(self):
        return {"error": {"message": str(self), "type": self.kind, "code": self.code}}


def _now():
    return int(time.time())


# ------------------------------------------------------------------ models
def models():
    out = [{"id": "agx/auto", "object": "model", "created": 0, "owned_by": "agx",
            "description": "best free model for the job, with automatic fallback"},
           {"id": "agx/agent", "object": "model", "created": 0, "owned_by": "agx",
            "description": "the assistant with tools: web search, page reading, memory and skills"}]
    out += [{"id": f"agx/{t}", "object": "model", "created": 0, "owned_by": "agx",
             "description": f"the {t} tier"} for t in TIERS]
    out += [{"id": f"agx/{k}", "object": "model", "created": 0, "owned_by": "agx",
             "description": v["blurb"]} for k, v in RECOMMEND.items() if k != "vision"]
    import workspace
    for m in workspace.choices():
        out.append({"id": f"{m['provider']}/{m['model']}", "object": "model", "created": 0,
                    "owned_by": m["provider"], "tiers": m["tiers"]})
    out += [{"id": e["id"], "object": "model", "created": 0, "owned_by": "agx-images",
             "description": f"{e['label']} image engine ({e['note']})", "ready": e["ready"]}
            for e in images.engines()]
    return {"object": "list", "data": out}


def route(model, has_image):
    """(tier, prefer, label) for a requested model name."""
    model = (model or "").strip()
    name = model[4:] if model.startswith("agx/") else model
    if name in ("", "auto", "default"):
        return ("vision" if has_image else "big"), None, "agx/auto"
    if name == "agent" and not has_image:      # the assistant with web search, memory and skills
        return "big", None, "agx/agent"
    if name in TIERS:
        return ("vision" if has_image else name), None, f"agx/{name}"
    if name in RECOMMEND and not has_image:
        prov, m, _ = providers.recommend(name)
        return RECOMMEND[name]["tier"], ((prov, m) if prov else None), f"agx/{name}"
    if name in RECOMMEND:
        return "vision", None, f"agx/{name}"
    prov, _, rest = name.partition("/")
    if prov in PROVIDERS and rest:
        if not providers.ready(prov):
            raise ApiError(400, f"{PROVIDERS[prov]['label']} is not ready (no key, or not running)")
        return ("vision" if has_image else "big"), (prov, rest), name
    raise ApiError(404, f"unknown model {model!r}; GET /v1/models lists them", "model_not_found")


# ------------------------------------------------------------------ chat
DATA_RE = re.compile(r"^data:image/(png|jpeg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$")
CGNAT = ipaddress.ip_network("100.64.0.0/10")        # Tailscale addresses


def _public(host):
    """True only if every address the name resolves to is on the public
    internet, so an image URL cannot reach this machine, the LAN or the
    tailnet. (Reviewed with Antigravity: server-side fetches are SSRF.)"""
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
                or ip.is_unspecified or (ip.version == 4 and ip in CGNAT)):
            return False
    return bool(infos)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None                      # every hop is checked by _fetch instead


def _fetch(url):
    opener = urllib.request.build_opener(_NoRedirect)
    for _ in range(4):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or not _public(u.hostname):
            raise ApiError(400, "image URLs must point at a public http(s) address")
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": "AGX/1.0"}), timeout=20) as r:
                return r.read(MAX_IMG + 1)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            raise ApiError(400, f"could not fetch the image (HTTP {e.code})")
        except (OSError, ValueError):
            raise ApiError(400, "could not fetch the image")
    raise ApiError(400, "could not fetch the image (too many redirects)")


def _data_url(url):
    m = DATA_RE.match(url or "")
    if m:
        try:
            raw = base64.b64decode(re.sub(r"\s", "", m.group(2)), validate=True)
        except binascii.Error:
            raise ApiError(400, "the data: image is not valid base64")
    elif url.startswith("data:"):
        raise ApiError(400, "data: images must be PNG, JPEG, WebP or GIF in base64")
    elif url.startswith("/media/"):
        p = images.path_for(url.rsplit("/", 1)[-1])
        if not p:
            raise ApiError(400, "no such gallery image")
        with open(p, "rb") as f:
            raw = f.read()
    elif re.match(r"^https?://", url):
        raw = _fetch(url)
    else:
        raise ApiError(400, "image_url must be a data: URL, an http(s) URL or a /media/ path")
    if len(raw) > MAX_IMG:
        raise ApiError(413, "image too large (8 MB max)")
    kind = images._sniff(raw) or ("gif" if raw[:3] == b"GIF" else "")
    if not kind:
        raise ApiError(400, "that is not a PNG, JPEG, WebP or GIF image")
    return f"data:image/{kind.replace('jpg', 'jpeg')};base64," + base64.b64encode(raw).decode()


def clean(messages):
    """OpenAI messages -> what providers.py sends; (messages, has_image)."""
    if not isinstance(messages, list) or not messages:
        raise ApiError(400, "messages must be a non-empty list")
    out, has_image = [], False
    # Instructions are kept however long the chat is; only turns are trimmed.
    is_sys = lambda m: isinstance(m, dict) and m.get("role") in ("system", "developer")
    keep = [m for m in messages if is_sys(m)][:4] + [m for m in messages if not is_sys(m)][-40:]
    pics = 0
    for m in keep:
        if not isinstance(m, dict):
            raise ApiError(400, "each message must be an object")
        role = m.get("role")
        if role == "developer":
            role = "system"
        if role not in ("system", "user", "assistant"):
            continue                          # tool results and the like
        c = m.get("content")
        if isinstance(c, list):
            parts = []
            for p in c:
                if not isinstance(p, dict):
                    continue
                if p.get("type") in ("text", "input_text"):
                    parts.append({"type": "text", "text": str(p.get("text") or "")})
                elif p.get("type") == "image_url" and role == "user":
                    pics += 1
                    if pics > 6:
                        raise ApiError(400, "at most 6 images per conversation")
                    u = p.get("image_url")
                    u = u.get("url") if isinstance(u, dict) else u
                    parts.append({"type": "image_url", "image_url": {"url": _data_url(str(u or ""))}})
                    has_image = True
            if role != "user":                # only user turns carry pictures
                parts = [{"type": "text", "text": "".join(p.get("text", "") for p in parts)}]
            out.append({"role": role, "content": parts if any(p["type"] == "image_url" for p in parts)
                        else "".join(p.get("text", "") for p in parts)})
        else:
            out.append({"role": role, "content": str(c or "")})
    if not any(m["role"] == "user" for m in out):
        raise ApiError(400, "there is no user message")
    if not any(m["role"] == "system" for m in out):
        out.insert(0, {"role": "system", "content": SYSTEM})
    text = sum(len(m["content"]) if isinstance(m["content"], str) else
               sum(len(p.get("text", "")) for p in m["content"]) for m in out)
    if text > 400_000:
        raise ApiError(413, "conversation too long")
    return out, has_image


def _tokens(x):
    return max(1, len(x if isinstance(x, str) else json.dumps(x)) // 4)


def chat(body):
    """Yield ("model", name) / ("delta", text) / ("done", "") / ("error", msg)."""
    msgs, has_image = clean(body.get("messages"))
    tier, prefer, label = route(body.get("model"), has_image)
    try:
        temp = float(body.get("temperature", 0.3))
    except (TypeError, ValueError):
        temp = 0.3
    yield "label", label
    yield "prompt_tokens", sum(_tokens(m["content"]) for m in msgs)
    if label == "agx/agent":
        import agent
        for kind, val in agent.run(msgs, tools=("web_search", "read_url", "remember", "use_skill")):
            if kind in ("model", "delta", "done", "error"):
                yield kind, val
        return
    yield from providers.chat_stream(msgs, tier=tier, prefer=prefer, temperature=temp)


def completion(body):
    """A whole (non-streamed) chat.completion object, or raise ApiError."""
    cid, text, model, ptok, label, finish = "chatcmpl-agx-" + uuid.uuid4().hex[:20], "", "", 0, "", "stop"
    for kind, val in chat(body):
        if kind == "label":
            label = val
        elif kind == "prompt_tokens":
            ptok = val
        elif kind == "model":
            model = val
        elif kind == "delta":
            text += val
        elif kind == "error":
            if not text:
                raise ApiError(503, val, "server_error")
            text += f"\n\n[cut off: {val}]"
            finish = "length"                 # tell the client the reply is incomplete
    text = providers._text(text)
    ctok = _tokens(text)
    return {"id": cid, "object": "chat.completion", "created": _now(), "model": model or label,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                         "finish_reason": finish}],
            "usage": {"prompt_tokens": ptok, "completion_tokens": ctok, "total_tokens": ptok + ctok},
            "system_fingerprint": "agx"}


def stream(body):
    """Server-sent events, OpenAI chunk format, ending with [DONE]."""
    cid, created, model, label = "chatcmpl-agx-" + uuid.uuid4().hex[:20], _now(), "", ""

    def chunk(delta, finish=None):
        return "data: " + json.dumps({
            "id": cid, "object": "chat.completion.chunk", "created": created,
            "model": model or label, "system_fingerprint": "agx",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"
    first = True
    for kind, val in chat(body):
        if kind == "label":
            label = val
        elif kind == "model":
            model = val
        elif kind == "delta":
            if first:
                yield chunk({"role": "assistant", "content": ""})
                first = False
            yield chunk({"content": val})
        elif kind == "error":
            yield "data: " + json.dumps({"error": {"message": val, "type": "server_error"}}) + "\n\n"
            break
    else:
        yield chunk({}, "stop")
    yield "data: [DONE]\n\n"


# ------------------------------------------------------------------ images
def _aspect(body):
    a = str(body.get("aspect") or "")
    if a in images.ASPECTS:
        return a
    m = re.match(r"^(\d+)x(\d+)$", str(body.get("size") or ""))
    return images.nearest_aspect(int(m.group(1)), int(m.group(2))) if m else "1:1"


def _image_out(meta, body, base):
    if body.get("response_format") == "url":
        item = {"url": base + meta["url"]}
    else:
        with open(meta["path"], "rb") as img_f:
            item = {"b64_json": base64.b64encode(img_f.read()).decode()}
    item["revised_prompt"] = meta.get("final_prompt") or meta.get("prompt")
    return dict(item, agx={k: meta.get(k) for k in ("id", "url", "engine", "model", "width",
                                                     "height", "seed", "seconds")})


def generations(body, base):
    try:
        n = max(1, min(int(body.get("n") or 1), 4))
    except (TypeError, ValueError):
        n = 1
    model = str(body.get("model") or "auto")
    engine = model if model in images.ENGINES else "auto"
    out = []
    for i in range(n):
        try:
            seed = body.get("seed")
            meta = images.generate(str(body.get("prompt") or "")[:2000], engine, _aspect(body),
                                   seed=(int(seed) + i) if str(seed or "").isdigit() else None,
                                   improve=bool(body.get("enhance")), source="api")
        except images.ImageError as e:
            if not out:
                raise ApiError(503 if "no image engine" in str(e) else 400, str(e), "server_error")
            break
        out.append(_image_out(meta, body, base))
    return {"created": _now(), "data": out}


def edits(body, base):
    img = body.get("image")
    if isinstance(img, list):
        img = img[0] if img else ""
    if isinstance(img, dict):
        img = img.get("url") or img.get("image_url") or ""
    try:
        meta = images.remix(_data_url(str(img or "")), str(body.get("prompt") or ""),
                            engine=str(body.get("model") or "auto") if body.get("model") in images.ENGINES else "auto",
                            aspect=body.get("aspect") if body.get("aspect") in images.ASPECTS else None,
                            source="api")
    except images.ImageError as e:
        raise ApiError(503, str(e), "server_error")
    return {"created": _now(), "data": [_image_out(meta, body, base)]}


def health():
    rows = {p: providers.ready(p) for p in PROVIDERS}
    tiers = {}
    for t in TIERS:
        p, m = providers.pick(t)
        tiers[t] = f"{p}/{m}" if p else ""
    return {"ok": True, "providers": rows, "tiers": tiers,
            "images": {e["id"]: e["ready"] and not e["resting"] for e in images.engines()}}
