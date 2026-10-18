#!/usr/bin/env python3
"""Backend for the dashboard's Workspace tab.

Chat with the free models, ask about an image, manage API keys and generate
images. Model choice and fallback all go through providers.py; this module
only adds what the browser needs on top of it.

API keys are written to config.env (mode 600) and are never sent back to the
browser: the key panel only learns whether a key is set.

Images are drawn by images.py (NVIDIA FLUX, Pollinations, Hugging Face) and
saved to state/images, which the gallery and /media/<file> serve.
"""
import base64, binascii, json, os, queue, re, secrets, threading, time

import images
import providers
from providers import PROVIDERS, RECOMMEND, TIERS, ProviderError

CONFIG = providers.CONFIG
KEY_RE = re.compile(r"^[A-Za-z0-9._~+/=:-]{8,400}$")
IMAGE_RE = re.compile(r"^data:(image/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=]+)$")
MAX_IMAGE = 8 * 1024 * 1024
SYSTEM = ("You are AGX, a helpful, precise assistant. Answer concisely in Markdown. Put any code "
          "in fenced code blocks with a language tag, and use tables or lists when they help.")
# The same default question router.py see asks.
SEE_DEFAULT = ("Describe what this image shows. If it is a user interface, list concrete "
               "problems with layout, spacing, contrast, alignment and readability.")

def _load(name):
    try:
        return json.load(open(providers._state(name), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------ overview
def state():
    """Everything the Workspace tab shows. Keys are reported as set or not set,
    never as values."""
    tests = _load("key-tests.json")
    rows = []
    for prov, cfg in PROVIDERS.items():
        rows.append({
            "id": prov, "label": cfg["label"], "blurb": cfg["blurb"],
            "signup": cfg["signup"], "env": cfg["env"], "local": bool(cfg.get("local")),
            "anon": bool(cfg.get("anon")),
            "prefix": cfg["prefix"], "has_key": bool(providers.key_for(prov)),
            "ready": providers.ready(prov), "cooling": providers.cooling(prov),
            "test": tests.get(prov), "cli": bool(cfg.get("cli")),
        })
    tiers = {}
    for t in TIERS:
        p, m = providers.pick(t, fast=True)
        tiers[t] = {"provider": p or "", "model": m or ""}
    tasks = []
    for task, spec in RECOMMEND.items():
        p, m, why = providers.recommend(task)
        tasks.append({"id": task, "label": spec["label"], "provider": p or "",
                      "model": m or "", "pick": f"{p}|{m}" if p else "", "why": why})
    return {"ok": True, "providers": rows, "tiers": tiers,
            "tasks": tasks, "models": choices(), "images": images.engines(),
            "aspects": list(images.ASPECTS), "image_count": len(images.gallery(100000))}


def _matches(prov, tier, avail, caps=None):
    """Models of one provider that fit a tier, best pattern first, newest first."""
    out = []
    for pat in PROVIDERS[prov]["tiers"][tier]:
        hits = [m for m in avail if re.search(pat, m, re.I)]
        if caps is not None:
            need = "vision" if tier == "vision" else "completion"
            hits = [m for m in hits if need in caps.get(m, [])]
        out += [m for m in sorted(hits, key=providers.natkey, reverse=True)[:3] if m not in out]
    return out


def choices():
    """Models you can pick by name in the chat: for every ready provider, the
    models its tier patterns match (so a new glm-5.x shows up on its own)."""
    out = []
    for prov, cfg in PROVIDERS.items():
        if not providers.ready(prov):
            continue
        try:
            avail = providers.models(prov)
        except ProviderError:
            continue
        caps = providers.ollama_models() if cfg.get("local") else None
        seen = {}
        for tier in TIERS:
            for m in _matches(prov, tier, avail, caps):
                seen.setdefault(m, []).append(tier)
        out += [{"provider": prov, "label": cfg["label"], "model": m, "tiers": t,
                 "resting": providers.resting(prov, m)} for m, t in seen.items()]
    return out


# ------------------------------------------------------------------ chat
def _clean_messages(messages):
    if not isinstance(messages, list) or not messages:
        raise ValueError("no message to send")
    out, total = [], 0
    for m in messages[-16:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ValueError("bad message")
        text = str(m.get("content") or "")[:20000]
        total += len(text)
        out.append({"role": m["role"], "content": text})
    if total > 60000:
        raise ValueError("conversation too long - clear it and start again")
    if out[-1]["role"] != "user":
        raise ValueError("the last message must be yours")
    return out


def _image_part(data_url):
    p = images.path_for(os.path.basename(data_url)) if str(data_url).startswith("/media/") else None
    if p:
        raw = open(p, "rb").read()
        data_url = (f"data:image/{images._sniff(raw).replace('jpg', 'jpeg')};base64,"
                    + base64.b64encode(raw).decode())
    m = IMAGE_RE.match(data_url or "")
    if not m:
        raise ValueError("attach a PNG, JPEG, WebP or GIF image")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except binascii.Error:
        raise ValueError("the image is not valid base64")
    if len(raw) > MAX_IMAGE:
        raise ValueError("image too large (8 MB max)")
    return {"type": "image_url", "image_url": {"url": data_url}}


def _picked(value, image):
    """A model chosen by name as (provider, model), or (None, reason)."""
    prov, _, model = value.partition("|")
    if prov not in PROVIDERS or not model:
        return None, "unknown model"
    if not providers.ready(prov):
        return None, f"{PROVIDERS[prov]['label']} is not ready - check its key"
    try:
        avail = providers.models(prov)
    except ProviderError as e:
        return None, f"{prov}: {e}"
    if model not in avail:
        return None, f"{prov} no longer offers {model} - pick another"
    if image:
        caps = providers.ollama_models() if PROVIDERS[prov].get("local") else None
        if model not in _matches(prov, "vision", avail, caps):
            return None, "vision"
    return prov, model


def _resolve(body):
    """Work out (messages, tier, prefer) for a chat, or raise ValueError.

    prefer is (provider, model) to try first, or None to let the tier choose.
    Shared by the streaming and non-streaming paths."""
    tier = body.get("tier", "big")
    if tier not in TIERS:
        raise ValueError("unknown size")
    msgs = _clean_messages(body.get("messages"))
    image = body.get("image")
    if image:
        tier = "vision"
        msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"].strip() or SEE_DEFAULT},
                               _image_part(image)]
    msgs = [{"role": "system", "content": SYSTEM}] + msgs
    task = str(body.get("task") or "")
    prefer = None
    if not image and str(body.get("model") or ""):
        prov, model = _picked(str(body["model"]), image)
        if prov:
            prefer = (prov, model)
        # An unknown or unavailable pick (e.g. a model a saved chat pinned that
        # is no longer served) is not an error here: fall back to the tier so
        # the chat still answers, rather than dead-ending.
    elif not image and task in RECOMMEND:
        prov, model, _ = providers.recommend(task)
        if prov:
            prefer = (prov, model)
        tier = RECOMMEND[task]["tier"]
    return msgs, tier, prefer


# Tools the web chat may use on its own. Reading the user's files and running
# code need the user in the loop (agx asks; the web runs code only on a click);
# a project's own folder, under state/projects, is the one place it may read.
WEB_TOOLS = ("web_search", "read_url", "browser", "remember", "use_skill", "search_chats", "delegate", "make_skill",
             "todo", "mcp")
ASKS = {}                    # aid -> {"ev", "ans"}: a browser click or typing waiting for the page's answer
ASK_SECONDS = 600
WEB_STEPS = 24               # tool steps per message: a browser task takes a dozen
PROJECT_TOOLS = ("list_files", "read_file", "search_files", "find_files", "project_note")


def _sources(name, result):
    if name == "web_search":
        return [{"title": r.get("title", ""), "url": r.get("url", "")} for r in result.get("results", [])[:5]]
    if name == "read_url" and result.get("url"):
        return [{"title": result.get("title") or result["url"], "url": result["url"]}]
    return []


def _run_with_asks(convo, tools, project, sites):
    """agent.run on a thread, so a browser step can stop and ask the page:
    the stream carries {ask} with Yes / Always / No, the page answers with
    ws_answer, and {asked} follows. Sites in `sites` (Always, earlier in the
    chat) are not asked about again."""
    import agent
    q, stop, mine, sites = queue.Queue(), threading.Event(), [], set(map(str, sites))

    def approve(kind, args):
        if kind not in ("browser", "mcp") or stop.is_set():
            return False
        site = args.get("site", "") if kind == "browser" else f"mcp:{args.get('server')}:{args.get('tool')}"
        if site in sites:
            return True
        aid = secrets.token_hex(6)
        box = ASKS[aid] = {"ev": threading.Event(), "ans": ""}
        mine.append(box)
        if kind == "mcp":                          # an outside tool server's tool
            q.put({"ask": {"aid": aid, "site": site, "label": f"{args.get('tool')}",
                           "question": f"May AGX use {args.get('server')}'s {args.get('tool')}?",
                           "said": (args.get("arguments") or "")[:400], "submit": False}})
        else:
            verb = {"click": "click", "type": "type into", "select": "choose in", "check": "tick",
                    "press": "press a key on", "hover": "point at"}.get(args.get("action"), args.get("action", "use"))
            said = args.get("text") if args.get("action") == "type" else args.get("option") or args.get("key")
            q.put({"ask": {"aid": aid, "site": site, "question": f"May AGX {verb} {args.get('element') or 'the page'} "
                                                                   f"on {site or 'this site'}?",
                           "said": (said or "")[:400], "submit": bool(args.get("submit"))}})
        box["ev"].wait(ASK_SECONDS)
        ASKS.pop(aid, None)
        ans = box["ans"] if not stop.is_set() else "n"
        if ans == "a":
            sites.add(site)
        q.put({"asked": {"aid": aid, "answer": ans or "", "site": site}})
        return ans in ("y", "a")

    def work():
        try:
            for item in agent.run(convo, tools=tools, project=project, approve=approve, max_steps=WEB_STEPS):
                if stop.is_set():
                    break
                q.put(item)
        except Exception as e:
            q.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            q.put(None)
    threading.Thread(target=work, daemon=True, name="web-agent").start()
    try:
        while True:
            item = q.get()
            if item is None:
                return
            if isinstance(item, dict):
                yield item
                continue
            kind, val = item
            if kind == "model":
                yield {"model": val}
            elif kind == "delta":
                yield {"delta": val}
            elif kind == "tool":
                yield {"tool": {"name": val["name"], "args": {k: str(v)[:200] for k, v in val["args"].items()}}}
            elif kind == "tool_done":
                res = val.get("result") or {}
                yield {"tool_done": {"name": val["name"], "summary": val["summary"], "error": val["error"],
                                     "sources": _sources(val["name"], res),
                                     **({"media": res["media"]} if isinstance(res, dict) and res.get("media") else {})}}
            elif kind == "done":
                yield {"done": True}
            elif kind == "error":
                yield {"error": val}
    finally:                                     # the page went away or the reply ended: nobody is asked any more
        stop.set()
        for box in mine:
            box["ev"].set()


def answer(body):
    """ws_answer: the page's Yes / Always / No to a browser step."""
    box = ASKS.get(str(body.get("aid") or ""))
    if not box:
        return {"ok": False, "msg": "that question has expired"}
    ans = str(body.get("answer") or "n")[:1]
    box["ans"] = ans if ans in ("y", "a", "n") else "n"
    box["ev"].set()
    return {"ok": True}


def chat_stream(body):
    """Yield dicts for a streamed reply: {model}, then {delta}, then {done} or
    {error}. On Auto, with no picture, the assistant has tools (agent.py) and
    also yields {tool} when one starts and {tool_done} with a summary."""
    try:
        msgs, tier, prefer = _resolve(body)
    except ValueError as e:
        yield {"error": str(e)}
        return
    import agent
    skill = str(body.get("skill") or "")
    sk = agent.skills().get(skill) if skill else None
    if sk:
        msgs.insert(1, {"role": "system", "content": f"Follow the '{skill}' skill for this request:\n{sk['body']}"})
    proj = agent.get_project(str(body.get("project") or "")) if body.get("project") else None
    if body.get("tools", True) and not body.get("image") and not body.get("model") and not body.get("task") \
            and agent.tool_models():
        convo = [m for m in msgs if not (m["role"] == "system" and m["content"] == SYSTEM)]
        # In a project the assistant also reads its folder (only that folder)
        # and keeps its notes; agent.run adds the project's brief.
        tools = WEB_TOOLS + (PROJECT_TOOLS if proj else ())
        yield from _run_with_asks(convo, tools, proj["slug"] if proj else None, body.get("sites") or [])
        return
    if proj:
        msgs.insert(1, {"role": "system", "content": agent.project_brief(proj["slug"])})
    for kind, val in providers.chat_stream(msgs, tier=tier, prefer=prefer):
        if kind == "model":
            yield {"model": val}
        elif kind == "delta":
            yield {"delta": val}
        elif kind == "done":
            yield {"done": True}
        elif kind == "error":
            yield {"error": val}


# ------------------------------------------------------------------ compare
COMPARE_MAX = 4


def _short_err(e):
    """A provider error in a few plain words, for a compare column."""
    s = str(e).lower()
    if "402" in s or "credit" in s:
        return "out of free credits on this tier"
    if "429" in s or "rate" in s:
        return "rate limited right now"
    if "404" in s or "410" in s:
        return "model not available"
    if "timed out" in s or "timeout" in s:
        return "took too long to start"
    if "403" in s:
        return "the key was refused"
    return str(e)[:90]


def _compare_models(body):
    """The (provider, model) columns for a comparison: the user's picks, or
    distinct auto-picked ones. Returns [(prov, model), ...] or raises."""
    tier = body.get("tier") if body.get("tier") in TIERS else "big"
    picks, seen = [], set()
    for value in (body.get("picks") or [])[:COMPARE_MAX]:
        prov, model = _picked(str(value), None)
        if prov and (prov, model) not in seen:
            seen.add((prov, model))
            picks.append((prov, model))
    want = max(2, min(int(body.get("n") or 3), COMPARE_MAX))
    base = lambda m: re.sub(r":free$|^.*/", "", m).lower()   # nvidia/x:free -> x, to compare different models
    names = {base(m) for _, m in picks}
    tried = set()
    # pick(fast=True) gives each provider's best responsive model (skipping ones
    # that hang, like glm-5.3); dedup by model name so columns differ.
    for _ in range(len(providers.ORDER[tier]) + COMPARE_MAX):
        if len(picks) >= want:
            break
        prov, model = providers.pick(tier, exclude=tried, fast=True)
        if not prov:
            break
        tried.add(prov)
        if base(model) not in names and (prov, model) not in seen:
            seen.add((prov, model))
            names.add(base(model))
            picks.append((prov, model))
    if len(picks) < 2:
        raise ValueError("need at least two ready models to compare - add a key, or pick them by name")
    exact = {(p, m) for value in (body.get("picks") or []) for p, m in [_picked(str(value), None)] if p}
    return [(p, m, (p, m) not in exact) for p, m in picks], tier


def compare_stream(body):
    """Run the same prompt on several models at once and stream their answers
    side by side. Yields {"cols": [...]} first, then {"col", "delta"} pieces,
    {"col", "done", "secs", "tokens"} as each finishes, and {"done": True} at
    the end. Plain chat only (no tools, no image)."""
    import queue as _q
    import threading
    try:
        msgs = [{"role": "system", "content": SYSTEM}] + _clean_messages(body.get("messages"))
        cols, tier = _compare_models(body)
    except ValueError as e:
        yield {"error": str(e)}
        return
    yield {"cols": [{"provider": p, "model": m, "label": PROVIDERS[p]["label"]} for p, m, _ in cols]}
    q = _q.Queue()

    def run(i, prov, model, robust):
        # An auto-picked column falls through its provider's other models if the
        # first one hangs, and reports the model that actually answered; a model
        # the user named exactly runs on its own, blank if it fails.
        tries = [model] + ([m for m in providers.candidates(prov, tier) if m != model][:2] if robust else [])
        t0, text, used = time.time(), "", model
        for attempt in tries:
            text = ""
            try:
                for piece in providers.call_stream(prov, attempt, msgs, timeout=providers.FIRST_WORD):
                    if not text:
                        used = attempt
                        if attempt != model:
                            q.put({"col": i, "model": f"{prov}/{attempt}"})
                    text += piece
                    q.put({"col": i, "delta": piece})
            except Exception as e:
                if text:                             # failed mid-answer: stop, keep what came
                    break
                q.put({"col": i, "note": _short_err(e)})
                continue
            if text.strip():
                break
        q.put({"col": i, "done": True, "secs": round(time.time() - t0, 1),
               "tokens": max(1, len(text) // 4), "empty": not text.strip(), "model": f"{prov}/{used}"})
    threads = [threading.Thread(target=run, args=(i, p, m, r), daemon=True) for i, (p, m, r) in enumerate(cols)]
    for t in threads:
        t.start()
    left = len(cols)
    while left:
        piece = q.get()
        if piece.get("done"):
            left -= 1
        yield piece
    yield {"done": True}


def chat(body):
    tier = body.get("tier", "big")
    if tier not in TIERS:
        return {"ok": False, "msg": "unknown tier"}
    try:
        msgs = _clean_messages(body.get("messages"))
        image = body.get("image")
        if image:
            # An image goes to the vision tier, like router.py see, unless the
            # model picked by name can see images itself.
            tier = "vision"
            last = msgs[-1]
            last["content"] = [{"type": "text", "text": last["content"].strip() or SEE_DEFAULT},
                               _image_part(image)]
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    msgs = [{"role": "system", "content": SYSTEM}] + msgs
    note = ""
    task = str(body.get("task") or "")
    # An exact model chosen from the list is used on its own. Otherwise a task
    # (Code, Cyber, ...) resolves to its recommended model live, so it stays
    # right as models rest, and falls back to the tier chain if that model is
    # down. An image always overrides both with a vision model.
    if not image and str(body.get("model") or ""):
        prov, model = _picked(str(body["model"]), image)
        if prov:
            try:
                return {"ok": True, "reply": providers.call(prov, model, msgs) or "(empty reply)",
                        "model": f"{prov}/{model}", "tier": "your pick"}
            except providers.RateLimited as e:
                providers.cool(prov, min(max(e.retry_after, 30), 3600))
                return {"ok": False, "msg": f"{prov}/{model} is busy - try again or pick Any"}
            except ProviderError as e:
                return {"ok": False, "msg": f"{prov}/{model}: {str(e)[:300]}"}
        if model != "vision":
            return {"ok": False, "msg": model}
        note = "the picked model cannot see images, so a vision model answered"
    elif not image and task in RECOMMEND:
        prov, model, _ = providers.recommend(task)
        if prov:
            try:
                return {"ok": True, "reply": providers.call(prov, model, msgs) or "(empty reply)",
                        "model": f"{prov}/{model}", "tier": f"for {RECOMMEND[task]['label']}"}
            except providers.RateLimited as e:
                providers.cool(prov, min(max(e.retry_after, 30), 3600))
            except ProviderError:
                pass                        # the model rested itself; the tier takes over
        tier = RECOMMEND[task]["tier"]
        note = f"picked for {RECOMMEND[task]['label']}"
    try:
        text, model = providers.chat(msgs, tier=tier)
    except ProviderError as e:
        return {"ok": False, "msg": f"{e} - add a key in the panel, or start Ollama"}
    return {"ok": True, "reply": text or "(empty reply)", "model": model,
            "tier": (note or f"{tier} tier")}


# ------------------------------------------------------------------ keys
def save_key(body):
    prov = body.get("provider", "")
    cfg = PROVIDERS.get(prov)
    if not cfg or not cfg["env"]:
        return {"ok": False, "msg": "this provider does not take a key"}
    key = (body.get("key") or "").strip()
    if not KEY_RE.match(key):
        return {"ok": False, "msg": "that does not look like an API key"}
    if cfg["prefix"] and not key.startswith(cfg["prefix"]):
        return {"ok": False, "msg": f"{cfg['label']} keys start with {cfg['prefix']}"}
    var = cfg["env"]
    try:
        lines = open(CONFIG, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        lines = []
    # Replace any earlier line for this variable, commented or not, as
    # set-key.sh does. KEY_RE keeps quotes, $ and spaces out, so the line
    # stays safe for the scripts that source config.env.
    old = re.compile(rf"^\s*#?\s*(export\s+)?{var}=")
    lines = [l for l in lines if not old.match(l)] + [f'export {var}="{key}"']
    tmp = CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG)
    os.environ[var] = key
    providers.cool(prov, 0)        # a rejected old key must not bench the new one
    return {"ok": True, "msg": f"saved {var} to config.env - press TEST to check it"}


def _probe_all(prov, avail):
    """Ask every model the tiers would pick a one-word question at once. A
    model that is listed but not served, or never starts answering, rests in
    providers.py, so routing skips it from the first real chat on."""
    from concurrent.futures import ThreadPoolExecutor
    cands = sorted({m for t in TIERS for m in _matches(prov, t, avail)})

    def one(m):
        try:
            providers.call(prov, m, [{"role": "user", "content": "Reply with exactly: OK"}], timeout=30)
            return True
        except ProviderError:
            return False
    with ThreadPoolExecutor(8) as ex:
        ok = sum(ex.map(one, cands))
    return f"; {ok} of {len(cands)} candidate models answered" if cands else ""


def test_key(body):
    """One tiny call, and the model this provider would serve for each tier."""
    prov = body.get("provider", "")
    if prov not in PROVIDERS:
        return {"ok": False, "msg": "unknown provider"}
    cfg = PROVIDERS[prov]
    res = {"ok": False, "tiers": {}, "at": time.strftime("%Y-%m-%d %H:%M")}
    if not providers.ready(prov):
        res["msg"] = ("Ollama is not running" if cfg.get("local")
                      else "opencode is not installed" if cfg.get("cli")
                      else f"no key saved for {cfg['label']}")
    else:
        try:
            avail = providers.models(prov, refresh=True)
            # Probing asks every candidate at once: free for NVIDIA, but a fifth
            # of OpenRouter's 50 free requests a day, and it would load every
            # local model into memory. Those learn on first use instead.
            probed = ("" if cfg.get("local") or cfg.get("free_only") or cfg.get("cli")
                      else _probe_all(prov, avail))
            res["tiers"] = {t: providers.resolve(prov, t, avail) or "" for t in TIERS}
            model = res["tiers"]["small"] or res["tiers"]["big"]
            if not model:
                res["msg"] = f"the key works ({len(avail)} models) but no preferred model matched"
            else:
                t0 = time.time()
                out = providers.call(prov, model, [{"role": "user", "content": "Reply with exactly: OK"}],
                                     timeout=60)
                res.update(ok=True, msg=f"{model} replied {out[:40]!r} in {time.time() - t0:.1f}s "
                                        f"({len(avail)} models listed{probed})")
        except ProviderError as e:
            res["msg"] = f"key rejected or provider down: {str(e)[:200]}"
    tests = _load("key-tests.json")
    tests[prov] = res
    providers._save("key-tests.json", tests)
    return dict(res, msg=f"{cfg['label']}: {res['msg']}")


# ------------------------------------------------------------------ images
def make_image(body):
    """Draw a picture, or remix one (body.remix is a data: URL or a gallery
    file). Returns the saved image's metadata; the browser shows its url."""
    try:
        if body.get("remix"):
            meta = images.remix(str(body["remix"]), str(body.get("prompt") or ""),
                                engine=str(body.get("engine") or "auto"),
                                aspect=body.get("aspect") or None, source="web")
        else:
            meta = images.generate(str(body.get("prompt") or "")[:2000],
                                   engine=str(body.get("engine") or "auto"),
                                   aspect=str(body.get("aspect") or "1:1"),
                                   seed=body.get("seed"), improve=bool(body.get("enhance")),
                                   source="web")
    except images.ImageError as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": True, "image": meta, "msg": f"drawn by {meta['engine_label']} in {meta['seconds']} s"}


def gallery(body):
    return {"ok": True, "images": images.gallery(int(body.get("limit") or 120))}


def delete_image(body):
    ok = images.delete(str(body.get("id") or ""))
    return {"ok": ok, "msg": "deleted" if ok else "no such image"}


# ------------------------------------------------------------------ chats, code, memory, skills
def _agent():
    import agent
    return agent


def chat_list(body):
    return {"ok": True, "chats": _agent().list_chats(int(body.get("limit") or 200))}


def chat_get(body):
    c = _agent().get_chat(str(body.get("id") or ""))
    return {"ok": bool(c), "chat": c, "msg": "" if c else "no such chat"}


def chat_save(body):
    c = body.get("chat") or {}
    try:
        rec = _agent().save_chat(dict(c, source=c.get("source") or "web"))
    except (ValueError, KeyError) as e:
        return {"ok": False, "msg": f"could not save: {e}"}
    return {"ok": True, "id": rec["id"], "title": rec["title"]}


def chat_delete(body):
    return {"ok": _agent().delete_chat(str(body.get("id") or ""))}


def run_code(body):
    """Run a code block the user clicked Run on, in the sandbox."""
    code = str(body.get("code") or "")
    if not code.strip() or len(code) > 200_000:
        return {"ok": False, "msg": "nothing to run"}
    r = _agent().run_code(str(body.get("language") or ""), code, str(body.get("stdin") or "")[:100_000])
    return dict(r, ok="error" not in r, msg=r.get("error", ""))


def assistant_state(body):
    A = _agent()
    return {"ok": True, "memory": A.memory(), "search": A.search_backend(),
            "skills": [{"name": k, "description": v["description"]} for k, v in A.skills().items()],
            "tools": bool(A.tool_models()), "sandbox": bool(__import__("shutil").which("bwrap"))}


def memory_edit(body):
    A = _agent()
    if body.get("add"):
        A.remember(str(body["add"]))
    if body.get("forget"):
        A.forget(int(body["forget"]))
    return assistant_state(body)


# ------------------------------------------------------------------ projects
# The same projects agx opens (agent.py, state/projects/<slug>): a goal, notes,
# a folder of files and the chats tagged with it.
NOTE_AT = re.compile(r"^(.*?)\s*\((\d{4}-\d\d-\d\d \d\d:\d\d)\)$")


def _note(line):
    m = NOTE_AT.match(line)
    return {"text": m.group(1), "at": m.group(2)} if m else {"text": line, "at": ""}


def _files(A, rec):
    out = []
    for line in A.list_files(".", rec["files"]).get("files", []) if os.path.isdir(rec["files"]) else []:
        m = re.match(r"^(.*)  \((\d+) bytes\)$", line)
        out.append({"path": m.group(1), "size": int(m.group(2))} if m else {"path": line, "size": 0})
    return out


def _proj_card(A, rec, chats):
    return {"slug": rec["slug"], "name": rec["name"], "goal": rec.get("goal", ""), "created": rec.get("created"),
            "updated": rec.get("updated"), "notes": len(A.project_notes(rec["slug"])),
            "files": len(_files(A, rec)), "chats": sum(1 for c in chats if c.get("project") == rec["slug"])}


def projects_list(body):
    A = _agent()
    chats = A.list_chats(100000)
    return {"ok": True, "projects": [_proj_card(A, r, chats) for r in A.list_projects()]}


def project_get(body):
    A, R = _agent(), _routines()
    rec = A.get_project(str(body.get("slug") or ""))
    if not rec:
        return {"ok": False, "msg": "no such project"}
    chats = A.list_chats(100000)
    return {"ok": True, "project": _proj_card(A, rec, chats), "folder": rec["files"],
            "notes": [_note(n) for n in A.project_notes(rec["slug"])], "files": _files(A, rec),
            "chats": [c for c in chats if c.get("project") == rec["slug"]][:60],
            "routines": [_routine_card(R, r) for r in R.list_all() if r.get("project") == rec["slug"]]}


def project_save(body):
    """Create a project, or change the goal of one."""
    A = _agent()
    slug, goal = str(body.get("slug") or ""), str(body.get("goal") or "")
    if slug and not A.get_project(slug):
        return {"ok": False, "msg": "no such project"}
    try:
        if slug:
            A.set_project_goal(slug, goal)
            rec = A.get_project(slug)
        else:
            rec = A.create_project(str(body.get("name") or ""), goal)
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": True, "slug": rec["slug"], "name": rec["name"]}


def project_note(body):
    r = _agent().add_project_note(str(body.get("slug") or ""), str(body.get("note") or ""))
    return {"ok": "error" not in r, "msg": r.get("error", "")}


def project_delete(body):
    ok = _agent().delete_project(str(body.get("slug") or ""))
    return {"ok": ok, "msg": "" if ok else "no such project"}


def project_file(body):
    A = _agent()
    rec = A.get_project(str(body.get("slug") or ""))
    if not rec:
        return {"ok": False, "msg": "no such project"}
    r = A.read_file(str(body.get("path") or ""), root=rec["files"])
    return {"ok": "error" not in r, "msg": r.get("error", ""), "text": r.get("text", ""),
            "truncated": r.get("truncated", False)}


# ------------------------------------------------------------------ routines
def _routines():
    import routines
    return routines


def _routine_card(R, rec):
    return {"slug": rec["slug"], "name": rec["name"], "schedule": R.describe(rec["schedule"]),
            "manual": rec["schedule"].get("kind") == "manual", "prompt": rec.get("prompt", ""),
            "project": rec.get("project"), "enabled": rec.get("enabled", True), "next_run": rec.get("next_run"),
            "last_run": rec.get("last_run"), "last_status": rec.get("last_status"), "runs": rec.get("runs", 0),
            "running": R.running(rec["slug"])}


def routines_list(body):
    R = _routines()
    return {"ok": True, "routines": [_routine_card(R, r) for r in R.list_all()],
            "projects": [{"slug": p["slug"], "name": p["name"]} for p in _agent().list_projects()]}


def routine_parse(body):
    """What a schedule means, as the user types it."""
    R = _routines()
    try:
        s = R.parse_schedule(str(body.get("schedule") or ""))
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": True, "schedule": R.describe(s), "next_run": R.next_run(s)}


def routine_save(body):
    R = _routines()
    try:
        rec = R.add(str(body.get("name") or ""), str(body.get("schedule") or ""), str(body.get("prompt") or ""),
                    str(body.get("project") or "") or None)
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    if body.get("enabled") is False:
        R.set_enabled(rec["slug"], False)
    return {"ok": True, "slug": rec["slug"]}


def routine_toggle(body):
    ok = _routines().set_enabled(str(body.get("slug") or ""), bool(body.get("on")))
    return {"ok": ok, "msg": "" if ok else "no such routine"}


def routine_delete(body):
    ok = _routines().remove(str(body.get("slug") or ""))
    return {"ok": ok, "msg": "" if ok else "no such routine"}


def routine_run(body):
    """Start a routine now, in the background; its report lands like a scheduled run's."""
    import threading
    R = _routines()
    rec = R.get(str(body.get("slug") or ""))
    if not rec:
        return {"ok": False, "msg": "no such routine"}
    if R.running(rec["slug"]):
        return {"ok": False, "msg": f"{rec['name']} is already running"}
    threading.Thread(target=R.run_now, args=(rec["slug"],), daemon=True).start()
    return {"ok": True, "msg": f"{rec['name']} started"}


def routine_reports(body):
    """A routine's saved reports, newest first; with `file`, that one's text."""
    R = _routines()
    rec = R.get(str(body.get("slug") or ""))
    if not rec:
        return {"ok": False, "msg": "no such routine"}
    paths = R.reports(rec["slug"], 60)
    want = os.path.basename(str(body.get("file") or ""))
    if want:
        p = next((p for p in paths if os.path.basename(p) == want), None)
        if not p:
            return {"ok": False, "msg": "no such report"}
        with open(p, encoding="utf-8", errors="replace") as f:
            return {"ok": True, "file": want, "text": f.read(200000)}
    out = []
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                head = [next(f, ""), next(f, ""), next(f, "")]
        except OSError:
            continue
        meta = head[2].strip()
        out.append({"file": os.path.basename(p), "at": os.path.getmtime(p), "meta": meta,
                    "status": meta.rsplit("·", 1)[-1].strip() if "·" in meta else ""})
    return {"ok": True, "reports": out}


ACTIONS = {"ws_state": lambda b: state(), "ws_chat": chat, "ws_key_save": save_key,
           "chat_list": chat_list, "chat_get": chat_get, "chat_save": chat_save, "chat_delete": chat_delete,
           "run_code": run_code, "assistant": assistant_state, "memory_edit": memory_edit,
           "ws_key_test": test_key, "ws_image": make_image, "ws_gallery": gallery,
           "ws_image_delete": delete_image,
           "ws_projects": projects_list, "ws_project": project_get, "ws_project_save": project_save,
           "ws_project_note": project_note, "ws_project_delete": project_delete, "ws_project_file": project_file,
           "ws_routines": routines_list, "ws_routine_parse": routine_parse, "ws_routine_save": routine_save,
           "ws_routine_toggle": routine_toggle, "ws_routine_delete": routine_delete, "ws_routine_run": routine_run,
           "ws_routine_reports": routine_reports, "ws_answer": answer}
