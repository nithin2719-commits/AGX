#!/usr/bin/env python3
"""OpenAI-compatible API for AGX, served by dashboard.py under /v1.

Any OpenAI client (the openai SDK, opencode, Cherry Studio, curl, the agx
terminal client with --remote) can use AGX as one endpoint that picks the
best free model and falls back on its own when one is busy:

  base_url  http://127.0.0.1:8765/v1   (or the tailnet address)
  api_key   the token in ~/agx/state/token

Models (GET /v1/models lists them all)
  agx/auto                 the best free model for the job, falls back on its own
  agx/<task>               code, reason, vision, cyber, quick, write
  agx/small|big|vision     one size
  <provider>/<model>       one exact model, e.g. opencode/big-pickle

Endpoints
  GET  /v1/models
  POST /v1/chat/completions    messages, model, stream, temperature, tools; image_url parts work
  POST /v1/images/generations  prompt, model (auto|quick|flux2-dev|z-image|pollinations|…),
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
MAX_TOOLS, TURNS, TOOL_TURNS = 128, 40, 400            # a coding tool's one task is a long chat of short turns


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


from agx_env.core.net import NoRedirectHandler as _NoRedirect, http_fetch_public as _net_fetch, is_public_host as _public


def _fetch(url):
    try:
        _status, _headers, body, _final_url = _net_fetch(
            url,
            timeout=20.0,
            max_bytes=MAX_IMG + 1,
            max_hops=4,
            headers={"User-Agent": "AGX/4.0"},
        )
        return body
    except urllib.error.HTTPError as e:
        raise ApiError(400, f"could not fetch the image (HTTP {e.code})")
    except (OSError, ValueError) as e:
        msg = str(e)
        if "exceeded max_bytes" in msg:
            return b"0" * (MAX_IMG + 1)
        if "non-public" in msg or "disallowed" in msg or "userinfo" in msg:
            raise ApiError(400, "image URLs must point at a public http(s) address")
        raise ApiError(400, "could not fetch the image")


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


def own_tools(body):
    """The tools the caller sent, checked; [] when there are none or it says not to use them."""
    tools = body.get("tools")
    if not tools or body.get("tool_choice") == "none":
        return []
    if not isinstance(tools, list) or len(tools) > MAX_TOOLS:
        raise ApiError(400, f"tools must be a list of at most {MAX_TOOLS} functions")
    out = []
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if not isinstance(fn, dict) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(fn.get("name") or "")):
            raise ApiError(400, 'each tool must be {"type": "function", "function": {"name": "...", "parameters": {...}}}')
        params = fn.get("parameters")
        out.append({"type": "function", "function": {
            "name": fn["name"], "description": str(fn.get("description") or ""),
            "parameters": params if isinstance(params, dict) and params else {"type": "object", "properties": {}}}})
    return out


def _choice(body, tools):
    """tool_choice as providers take it: auto, required, or one function."""
    want = body.get("tool_choice") or "auto"
    if isinstance(want, dict):
        name = (want.get("function") or {}).get("name")
        if name in [t["function"]["name"] for t in tools]:
            return {"type": "function", "function": {"name": name}}
        raise ApiError(400, f"tool_choice names {name!r}, which is not one of the tools")
    if want not in ("auto", "required"):
        raise ApiError(400, "tool_choice must be none, auto, required or one of the functions")
    return want


def _calls(m):
    """The tool calls in an assistant message, as every provider takes them."""
    out = []
    for c in m.get("tool_calls") or []:
        fn = c.get("function") if isinstance(c, dict) else None
        if isinstance(fn, dict) and fn.get("name"):
            args = fn.get("arguments")
            out.append({"id": str(c.get("id") or ""), "type": "function", "function": {
                "name": str(fn["name"]), "arguments": args if isinstance(args, str) else json.dumps(args or {})}})
    return out


def clean(messages, tools=False):
    """OpenAI messages -> what providers.py sends; (messages, has_image). With tools, calls and their results stay as
    they are; without, they are told in words, for a model that may know nothing of tools."""
    if not isinstance(messages, list) or not messages:
        raise ApiError(400, "messages must be a non-empty list")
    out, has_image = [], False
    # Instructions are kept however long the chat is; only turns are trimmed.
    is_sys = lambda m: isinstance(m, dict) and m.get("role") in ("system", "developer")
    keep = [m for m in messages if is_sys(m)][:4] + [m for m in messages if not is_sys(m)][-(TOOL_TURNS if tools else TURNS):]
    pics, called = 0, {}                      # called: id -> name, of the calls that are still in the chat
    for m in keep:
        if not isinstance(m, dict):
            raise ApiError(400, "each message must be an object")
        role = m.get("role")
        if role == "developer":
            role = "system"
        c = m.get("content")
        if role == "tool" and str(m.get("tool_call_id") or "") in called:       # a result without its call is of no use
            text = c if isinstance(c, str) else "".join(str(p.get("text") or "") for p in c or [] if isinstance(p, dict))
            cid = str(m["tool_call_id"])
            out.append({"role": "tool", "tool_call_id": cid, "content": text} if tools else
                       {"role": "user", "content": f"(What {called[cid]} returned)\n{text}"})
            continue
        if role not in ("system", "user", "assistant"):
            continue
        calls = _calls(m) if role == "assistant" else []
        called.update({x["id"]: x["function"]["name"] for x in calls})
        if calls:
            text = c if isinstance(c, str) else "".join(str(p.get("text") or "") for p in c or [] if isinstance(p, dict))
            told = "\n".join(f"(I called {x['function']['name']} with {x['function']['arguments']})" for x in calls)
            out.append({"role": role, "content": text or None, "tool_calls": calls} if tools else
                       {"role": role, "content": f"{text}\n{told}".strip()})
            continue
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
               sum(len(p.get("text", "")) for p in m["content"] or []) for m in out)
    if text > 400_000:
        raise ApiError(413, "conversation too long")
    return out, has_image


def _tokens(x):
    return max(1, len(x if isinstance(x, str) else json.dumps(x)) // 4)


def _use_tools(msgs, tools, want, prefer, quick, temp, has_image):
    """One turn of a model that may call the caller's tools. AGX runs none of them: ("calls", [...]) hands them back."""
    import agent
    left = agent.tool_models(quick) + agent.local_tool_models()
    if has_image:
        left = [pm for pm in left if re.search(r"vl|omni|vision", pm[1], re.I)]
    if prefer:                                # the one that was asked for, alone; the others only when it cannot answer
        left = [prefer] + [pm for pm in left if pm != prefer]
    names, errors = {t["function"]["name"] for t in tools}, []

    def lost(pm, e):
        providers.failed(*pm, e)
        errors.append(f"{pm[1]}: {providers.short_error(e)}")
        if pm in left:
            left.remove(pm)
    while left:
        said, shown, held, calls = "", 0, False, None
        try:
            for kind, val in agent._quickest(left[:1] if left[0] == prefer else list(left), msgs, tools, quick=quick, lost=lost,
                                             more={"tool_choice": want, "temperature": temp}):
                if kind == "who":
                    yield "model", "/".join(val)
                elif kind == "delta":
                    said += val
                    if not held:              # a few models write a call as text: nothing of that is shown
                        upto, held = agent.shown_upto(said)
                        if upto > shown:
                            yield "delta", said[shown:upto]
                            shown = upto
                else:
                    calls = val
        except ProviderError as e:            # lost() has taken it off the list
            if said:
                yield "error", f"the reply was cut off: {str(e)[:120]}"
                return
            continue
        if not calls and shown < len(said):
            calls = [{"name": n, "arguments": json.dumps(a)} for n, a in agent.text_tool_calls(said[shown:], names)]
            if not calls:
                yield "delta", said[shown:]
        if calls:
            yield "calls", [{"id": c.get("id") or "call_" + uuid.uuid4().hex[:20], "type": "function",
                             "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}} for c in calls]
        yield "done", ""
        return
    yield "error", providers.first_steps() or ("no model that can use tools could answer (" + ("; ".join(errors[-3:]) or
                                               ("none that also sees pictures is free" if has_image else "all are busy")) + ")")


def chat(body):
    """Yield ("model", name) / ("delta", text) / ("calls", tool calls) / ("done", "") / ("error", msg)."""
    tools = own_tools(body)
    want = _choice(body, tools) if tools else None
    msgs, has_image = clean(body.get("messages"), bool(tools))
    tier, prefer, label = route(body.get("model"), has_image)
    try:
        temp = float(body.get("temperature", 0.3))
    except (TypeError, ValueError):
        temp = 0.3
    yield "label", label
    yield "prompt_tokens", sum(_tokens(m["content"] or m["tool_calls"]) for m in msgs) + (_tokens(tools) if tools else 0)
    if tools:                                 # the caller has its own: AGX's are not mixed in
        yield from _use_tools(msgs, tools, want, prefer, tier == "small", temp, has_image)
        return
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
    calls = []
    for kind, val in chat(body):
        if kind == "label":
            label = val
        elif kind == "prompt_tokens":
            ptok = val
        elif kind == "model":
            model = val
        elif kind == "delta":
            text += val
        elif kind == "calls":
            calls, finish = val, "tool_calls"
        elif kind == "error":
            if not text:
                raise ApiError(503, val, "server_error")
            text += f"\n\n[cut off: {val}]"
            finish = "length"                 # tell the client the reply is incomplete
    text = providers._text(text)
    ctok = _tokens(text) + (_tokens(calls) if calls else 0)
    said = {"role": "assistant", "content": text or None, "tool_calls": calls} if calls else {"role": "assistant", "content": text}
    return {"id": cid, "object": "chat.completion", "created": _now(), "model": model or label,
            "choices": [{"index": 0, "message": said, "finish_reason": finish}],
            "usage": {"prompt_tokens": ptok, "completion_tokens": ctok, "total_tokens": ptok + ctok},
            "system_fingerprint": "agx"}


def stream(body):
    """Server-sent events, OpenAI chunk format, ending with [DONE]."""
    cid, created, model, label = "chatcmpl-agx-" + uuid.uuid4().hex[:20], _now(), "", ""

    def event(choices, **more):
        return "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": created, "model": model or label,
                                      "system_fingerprint": "agx", "choices": choices, **more}) + "\n\n"

    def chunk(delta, finish=None):
        return event([{"index": 0, "delta": delta, "finish_reason": finish}])
    first, finish, ptok, said, calls = True, "stop", 0, 0, []
    count = body.get("stream_options")
    count = isinstance(count, dict) and count.get("include_usage")
    for kind, val in chat(body):
        if kind == "label":
            label = val
        elif kind == "prompt_tokens":
            ptok = val
        elif kind == "model":
            model = val
        elif kind in ("delta", "calls"):
            if first:
                yield chunk({"role": "assistant", "content": ""})
                first = False
            if kind == "delta":
                said += len(val)
                yield chunk({"content": val})
            else:
                calls, finish = val, "tool_calls"
                yield chunk({"tool_calls": [{"index": i, **c} for i, c in enumerate(val)]})
        elif kind == "error":
            yield "data: " + json.dumps({"error": {"message": val, "type": "server_error"}}) + "\n\n"
            break
    else:
        yield chunk({}, finish)
        if count:
            ctok = max(1, said // 4) + (_tokens(calls) if calls else 0)
            yield event([], usage={"prompt_tokens": ptok, "completion_tokens": ctok, "total_tokens": ptok + ctok})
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
    engine = model if model == "quick" or model in images.ENGINES or model in images.RETIRED else "auto"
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
    from agx_env import VERSION

    rows = {p: providers.ready(p) for p in PROVIDERS}
    tiers = {}
    for t in TIERS:
        p, m = providers.pick(t)
        tiers[t] = f"{p}/{m}" if p else ""
    ready_cnt = sum(1 for v in rows.values() if v)
    open_cnt = sum(1 for p in PROVIDERS if rows.get(p) and providers.circuit_open(p))
    status_val = "unavailable" if ready_cnt == 0 else ("degraded" if open_cnt > 0 or not tiers.get("small") else "healthy")
    return {
        "ok": status_val == "healthy",
        "status": status_val,
        "version": VERSION,
        "providers": rows,
        "tiers": tiers,
        "images": {e["id"]: e["ready"] and not e["resting"] for e in images.engines()},
    }
