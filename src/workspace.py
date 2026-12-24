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
import base64, binascii, json, os, queue, re, secrets, sys, threading, time

import images
import providers
from agx_env.platforms.session import POWER, call_off, later, lock_screen, power_question, session_env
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
        with open(providers._state(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------ overview
def tilde(path):
    """A path the way people type it: ~/agx, not /home/somebody/agx."""
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path == h or path.startswith(h + os.sep) else path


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
            "limits": {"turns": TURNS, "message_chars": MSG_CHARS, "total_chars": TOTAL_CHARS},
            "tasks": tasks, "models": choices(), "images": images.engines(),
            "aspects": list(images.ASPECTS), "image_count": len(images.gallery(100000)),
            "setup": not providers.is_offline() and bool(providers.first_steps()),        # nothing to talk to yet: the page says what to do
            "guest": providers.guest(),                                                     # only models that everybody shares
            "dir": tilde(providers.BASE), "token_file": tilde(os.path.join(providers.STATE, "token"))}


def _ollama_caps(prov):
    """What the installed Ollama models can do, for Ollama itself. A local OpenAI-compatible endpoint
    (LM Studio, llama.cpp, vLLM, a custom one) is not Ollama and has no such list, so its models
    are not held to it; they used to vanish from the picker."""
    cfg = PROVIDERS[prov]
    if cfg.get("local") and not cfg.get("openai_local") and not cfg.get("custom"):
        return providers.ollama_models()
    return None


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
        caps = _ollama_caps(prov)
        seen = {}
        for tier in TIERS:
            for m in _matches(prov, tier, avail, caps):
                seen.setdefault(m, []).append(tier)
        out += [{"provider": prov, "label": cfg["label"], "model": m, "tiers": t,
                 "resting": providers.resting(prov, m)} for m, t in seen.items()]
    return out


# ------------------------------------------------------------------ chat
# What one chat send may carry. The page reads these (state()["limits"]) to size its own
# trimming and its token meter, so the two never drift apart.
TURNS = 16                  # messages from the chat, newest last
MSG_CHARS = 20000           # per message; anything longer is cut
TOTAL_CHARS = 60000         # all messages together


def _clean_messages(messages):
    if not isinstance(messages, list) or not messages:
        raise ValueError("no message to send")
    out, total = [], 0
    for m in messages[-TURNS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ValueError("bad message")
        text = str(m.get("content") or "")[:MSG_CHARS]
        total += len(text)
        out.append({"role": m["role"], "content": text})
    if total > TOTAL_CHARS:
        raise ValueError("conversation too long - clear it and start again")
    if out[-1]["role"] != "user":
        raise ValueError("the last message must be yours")
    return out


def _image_part(data_url):
    p = images.path_for(os.path.basename(data_url)) if str(data_url).startswith("/media/") else None
    if p:
        with open(p, "rb") as imf:
            raw = imf.read()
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
        caps = _ollama_caps(prov)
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
WEB_TOOLS = ("web_search", "read_url", "browser", "run_code", "run_command", "remember", "use_skill",
             "search_chats", "delegate", "make_skill", "todo", "mcp", "computer", "trend_watch", "crew_run", "remind", "draw")
ASKS = {}                    # aid -> {"ev", "ans"}: a browser click or typing waiting for the page's answer
ASK_SECONDS = 600
WEB_STEPS = 36               # tool steps per message: complex coding/browser tasks need headroom
PROJECT_TOOLS = ("list_files", "read_file", "search_files", "find_files", "project_note", "knowledge_search")
PROJECT_WORK = ("edit_file", "write_file", "make_dir", "repo_map", "command_output", "stop_command")     # not in plan mode, not by voice
INBOX = {}                   # run id -> what was typed on the page while that reply is being made


def _sources(name, result):
    if name == "web_search":
        return [{"title": r.get("title", ""), "url": r.get("url", "")} for r in result.get("results", [])[:5]]
    if name == "read_url" and result.get("url"):
        return [{"title": result.get("title") or result["url"], "url": result["url"]}]
    return []


def steer(body):
    """ws_steer: something the user says while the assistant works. It hears it at its next step."""
    box, text = INBOX.get(str(body.get("run") or "")), str(body.get("text") or "").strip()[:20000]
    if box is None or not text:
        return {"ok": False, "msg": "that reply is finished"}
    box.append(text)
    return {"ok": True}


def rewind(body):
    """ws_rewind: put back the files the assistant changed in this chat since a moment."""
    import agent
    try:
        since = float(body.get("since") or 0) / 1000
    except (TypeError, ValueError):
        since = 0
    if since <= 0:
        return {"ok": False, "msg": "nothing to undo"}
    done = agent.rewind_files(str(body.get("chat") or ""), since)
    return {"ok": bool(done), "msg": f"{len(done)} file{'s' if len(done) != 1 else ''} put back" if done else "nothing to undo", "files": [os.path.basename(p) for p in done]}


def chat_memory(cid):
    """What the assistant knows of a saved chat besides its newest messages: (ctx, the summary of its older ones or {})."""
    import agent
    chat = agent.get_chat(cid) if cid else None
    trace = [str(t.get("label") if isinstance(t, dict) else t)[:200] for m in (chat or {}).get("log") or [] if m.get("role") == "assistant" for t in m.get("tools") or []]
    return {"chat_id": cid, "todo": (chat or {}).get("todo") or [], "trace": trace[-30:]}, agent.brief_of(chat)


def _run_with_asks(convo, tools, project, sites, auto=False, mode=None, cancel_ev=None, run_id=None, voice_mode=False,
                   system=None, ctx=None):
    """agent.run on a thread, so interactive or voice tool confirmations carry {ask} cards
    to the browser and resume via ws_answer, with cancellation & voice policy parity."""
    import agent
    import security
    import browser
    q, stop, mine, sites = queue.Queue(), threading.Event(), [], set(map(str, sites))
    words = browser.last_words(convo)

    def _is_cancelled():
        if stop.is_set():
            return True
        if cancel_ev is not None and cancel_ev.is_set():
            return True
        if run_id and security.is_cancelled(run_id):
            return True
        return False

    def _ask_browser(kind, args):
        site = (args.get("site", "") if kind == "browser" else f"computer:{args.get('action')}" if kind == "computer"
                else f"mcp:{args.get('server')}:{args.get('tool')}" if kind == "mcp"
                else f"{kind}:{(args or {}).get('path') or (args or {}).get('command', '')[:60]}")
        _no_cache = ("computer", "write_file", "edit_file", "make_dir", "run_code", "run_command")
        if site in sites and kind not in _no_cache and (kind != "browser" or browser.goes_ahead(args, words)):
            return True
        aid = secrets.token_hex(6)
        box = ASKS[aid] = {"ev": threading.Event(), "ans": ""}
        mine.append(box)
        if kind == "computer" and args.get("shown"):
            # desktop input: the whole text and target, this once only
            from agx_env.platforms import desktop_guard
            act = str(args.get("action") or "")
            q.put({"ask": {"aid": aid, "site": "this computer", "label": act.split()[0] if act else "",
                           "question": desktop_guard.question(args), "said": str(args["shown"]),
                           "desktop": True, "submit": False}})
        elif kind == "computer":
            act = str(args.get("action") or "")
            base_act = act.split()[0].lower() if act else ""
            q.put({"ask": {"aid": aid, "site": "this computer", "label": act,
                           "question": power_question(args) if base_act in POWER else
                                       {"launch": "Launch this application?", "type_text": "Type text into the active window?", "press_key": "Press a key on the desktop?",
                                        "clipboard_set": "Set clipboard contents?"}.get(base_act, f"Allow desktop action {base_act or 'operation'}?"),
                           "said": security.redact_secrets(act)[:400] if base_act in ("launch", "type_text", "clipboard_set") else "", "submit": False}})
        elif kind == "mcp":
            q.put({"ask": {"aid": aid, "site": site, "label": f"{args.get('tool')}",
                           "question": f"May AGX use {args.get('server')}'s {args.get('tool')}?",
                           "said": security.redact_secrets(args.get("arguments") or "")[:400], "submit": False}})
        elif kind in ("run_command", "run_code", "write_file", "edit_file", "make_dir") and not voice_mode:
            what = str(args.get("path") or "")
            said = {"run_command": args.get("command"), "run_code": args.get("code"), "edit_file": args.get("diff"), "write_file": args.get("content")}.get(kind) or ""
            q.put({"ask": {"aid": aid, "site": "this computer", "code": True, "submit": False, "said": security.redact_secrets(str(said))[:6000],
                           "question": {"run_command": "Run this command?", "run_code": f"Run this {args.get('language') or 'code'} in the sandbox?", "edit_file": f"Change {what}?",
                                        "write_file": f"Write {what}?", "make_dir": f"Make the folder {what}?"}[kind]}})
        elif kind in ("run_command", "run_code", "write_file", "edit_file", "make_dir"):
            q.put({"ask": {"aid": aid, "site": "workspace", "label": kind,
                           "question": f"Allow voice-triggered {kind}?",
                           "said": security.redact_secrets(json.dumps(args or {}, ensure_ascii=False))[:400], "submit": False}})
        else:
            verb = {"click": "click", "type": "type into", "select": "choose in", "check": "tick",
                    "press": "press a key on", "hover": "point at"}.get(args.get("action"), args.get("action", "use"))
            said = args.get("text") if args.get("action") == "type" else args.get("option") or args.get("key")
            q.put({"ask": {"aid": aid, "site": site, "question": f"May AGX {verb} {args.get('element') or 'the page'} "
                                                                   f"on {site or 'this site'}?",
                           "said": security.redact_secrets(said or "")[:400], "submit": bool(args.get("submit"))}})
        waited = 0.0
        while waited < ASK_SECONDS and not box["ev"].is_set():
            if _is_cancelled():
                break
            box["ev"].wait(0.25)
            waited += 0.25
        ASKS.pop(aid, None)
        ans = box["ans"] if not _is_cancelled() else "n"
        if ans == "a" and kind not in _no_cache:
            sites.add(site)
        q.put({"asked": {"aid": aid, "answer": ans or "", "site": site}})
        if kind == "computer" and args.get("shown"):
            return ans == "y"                       # there is no "always" for desktop input
        return ans in ("y", "a")

    def approve(kind, args):
        if _is_cancelled():
            return False
        if voice_mode:
            import voice as _voice_mod
            perm = mode or ("auto" if auto else "ask")
            return _voice_mod._voice_approve(kind, args, ask_fn=_ask_browser, perm_mode=perm)
        if kind == "run_command":
            if agent.is_dangerous_command(args.get("command", "")):
                return False
            return bool(auto) or agent.is_safe_command(args.get("command", "")) or (mode == "ask" and _ask_browser(kind, args))
        if kind in ("run_code", "edit_file", "write_file", "make_dir"):
            return bool(auto) or (mode == "ask" and _ask_browser(kind, args))
        if kind not in ("browser", "mcp", "computer"):
            return False
        if auto and kind == "browser" and browser.goes_ahead(args, words):
            return True
        if auto and kind == "computer" and not security.is_sensitive_computer_action(args.get("action")):
            return True
        return _ask_browser(kind, args)

    approve.cancelled = _is_cancelled       # checked again between the yes and the desktop

    def work():
        try:
            kw = {"plain": True, **({"mode": "plan"} if mode == "plan" else {})}
            if voice_mode:
                kw["quick"] = True                # spoken: the models that begin answering soonest
            if system:
                kw["system"] = system
            if ctx is not None:
                kw["ctx"] = ctx
            for item in agent.run(convo, tools=tools, project=project, approve=approve, max_steps=WEB_STEPS, **kw):
                if _is_cancelled():
                    break
                q.put(item)
        except Exception as e:
            q.put(("error", f"{type(e).__name__}: {e}"))
        finally:
            q.put(None)
    threading.Thread(target=work, daemon=True, name="web-agent").start()
    try:
        while True:
            try:
                item = q.get(timeout=0.1)
            except queue.Empty:
                if _is_cancelled():
                    return
                continue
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
                                     "sources": _sources(val["name"], res), **({"todo": res["items"]} if val["name"] == "todo" and res.get("items") else {}),
                                     **({"changed": True} if val["name"] in ("edit_file", "write_file") and not val["error"] else {}),
                                     **({"media": res["media"]} if isinstance(res, dict) and res.get("media") else {})}}
            elif kind == "done":
                yield {"done": True}
            elif kind in ("status", "note", "error", "heard"):
                yield {kind: val}
    finally:                                     # the page went away or the reply ended: nobody is asked any more
        stop.set()
        for box in mine:
            box["ev"].set()


# ---------------------------------------------------------------- workers: agents in their own copies of a repository
def _wk_repo(body):
    """The repository a request names: a git repository on this computer, inside the home folder."""
    from agx_env.agents import worktrees as wt
    raw = os.path.expanduser(str(body.get("repo") or "").strip())
    if not raw:
        raise wt.WorktreeError("choose a repository")
    path = os.path.realpath(raw)
    home = os.path.realpath(os.path.expanduser("~"))
    if os.path.commonpath([path, home]) != home:
        raise wt.WorktreeError("the repository must be inside your home folder")
    if not os.path.isdir(path):
        raise wt.WorktreeError("that folder does not exist")
    return wt.repo_root(path)


def _wk(fn):
    def run(body):
        from agx_env.agents import worktrees as wt
        try:
            return {"ok": True, **fn(body or {}, wt)}
        except wt.WorktreeError as e:
            return {"ok": False, "msg": str(e)}
    return run


def _wk_known(body, wt):
    found, seen = [], set()
    try:
        import dashboard
        paths = [p for p, _ in dashboard.all_projects()]
    except Exception:
        paths = []
    for p in paths + [os.getcwd()]:
        try:
            root = wt.repo_root(p)
        except wt.WorktreeError:
            continue
        if root not in seen:
            seen.add(root)
            found.append({"path": root, "name": os.path.basename(root)})
    return {"repos": found}


def _wk_list(body, wt):
    repo = _wk_repo(body)
    from agx_env.agents import cli_agents
    return {"repo": repo, "branches": wt.branches(repo), "agents": cli_agents.listing(), "jobs": [
        {k: j[k] for k in ("id", "tasks", "state", "results", "live", "started")} for j in wt.jobs(repo)]}


def _wk_start(body, wt):
    repo = _wk_repo(body)
    tasks = body.get("tasks") if isinstance(body.get("tasks"), list) else []
    agent = str(body.get("agent") or "")
    command = None
    if agent:
        from agx_env.agents import cli_agents
        try:
            command = cli_agents.worker_command(agent)
        except KeyError:
            raise wt.WorktreeError(f"there is no agent called '{agent}'")
    if body.get("ultrawork"):
        if command is not None:
            raise wt.WorktreeError("ultrawork uses AGX's own models; choose 'AGX models' to use it")
        command = [sys.executable, wt.WORKER_MAIN, "--ultrawork"]
    job = wt.start_job(repo, tasks, command=command)
    return {"job": job["id"]}


def _wk_agents(body, wt):
    from agx_env.agents import cli_agents
    op = str(body.get("op") or "list")
    if op == "add":
        r = cli_agents.add(body.get("name", ""), body.get("command", ""))
        if not r["ok"]:
            raise wt.WorktreeError(r["error"])
    elif op == "remove":
        r = cli_agents.remove(str(body.get("name") or ""))
        if not r["ok"]:
            raise wt.WorktreeError(r["error"])
    return {"agents": cli_agents.listing(), "templates": cli_agents.TEMPLATES}


def _wk_diff(body, wt):
    return wt.branch_diff(_wk_repo(body), str(body.get("branch") or ""))


def _wk_keep(body, wt):
    r = wt.keep(_wk_repo(body), str(body.get("branch") or ""))
    return {"msg": f"Merged {r['merged']} into {r['into']}", **r}


def _wk_stop(body, wt):
    _wk_repo(body)                                 # the same rules as every other worker action
    r = wt.cancel_job(str(body.get("job") or ""))
    return {"msg": "Stopping the workers" if r["state"] == "stopping" else "That run has already finished", **r}


def _wk_remove(body, wt):
    repo = _wk_repo(body)
    w = wt._find(repo, str(body.get("branch") or ""))
    wt.remove(repo, w["path"])
    return {"msg": f"Removed {w['branch']}"}


workers_repos, workers_list, workers_start = _wk(_wk_known), _wk(_wk_list), _wk(_wk_start)
workers_diff, workers_keep, workers_remove = _wk(_wk_diff), _wk(_wk_keep), _wk(_wk_remove)
workers_stop = _wk(_wk_stop)
workers_agents = _wk(_wk_agents)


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
    if body.get("voice_mode"):
        import voice as _voice_mod
        msgs.insert(1, {"role": "system", "content": _voice_mod._voice_system_prompt()})
    skill = str(body.get("skill") or "")
    sk = agent.skills().get(skill) if skill else None
    if sk:
        msgs.insert(1, {"role": "system", "content": f"Follow the '{skill}' skill for this request:\n{sk['body']}"})
    proj = agent.get_project(str(body.get("project") or "")) if body.get("project") else None
    if body.get("tools", True) and not body.get("image") and not body.get("model") and not body.get("task") \
            and agent.has_tools():
        convo = [m for m in msgs if not (m["role"] == "system" and m["content"] == SYSTEM)]
        # In a project the assistant also reads its folder (only that folder)
        # and keeps its notes; agent.run adds the project's brief.
        perm_mode = str(body.get("mode") or "auto").lower()
        if perm_mode not in ("auto", "ask", "plan"):
            perm_mode = "auto"
        tools = (agent.PLAN_TOOLS if perm_mode == "plan" else WEB_TOOLS) + (PROJECT_TOOLS if proj else ())
        spoken = bool(body.get("voice_mode"))
        if proj and perm_mode != "plan" and not spoken:
            tools += PROJECT_WORK
        cid, run = str(body.get("chat") or "")[:80], str(body.get("run") or "")[:80]
        ctx, brief = chat_memory(cid if re.fullmatch(r"[\w.-]+", cid) else "")
        if brief:
            convo.insert(0, agent.brief_note(brief))
        if run:
            yield {"at": int(time.time() * 1000)}
            box = INBOX[run] = []
            ctx["inbox"] = lambda: [box.pop(0) for _ in range(len(box))]
        try:
            yield from _run_with_asks(convo, tools, proj["slug"] if proj else None, body.get("sites") or [],
                                      auto=(perm_mode == "auto"), mode=perm_mode, voice_mode=spoken, ctx=ctx)
        finally:
            INBOX.pop(run, None)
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
        elif kind in ("note", "error"):
            yield {kind: val}


# ------------------------------------------------------------------ compare
COMPARE_MAX = 4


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
                q.put({"col": i, "note": providers.short_error(e)})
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
def save_name(body):
    """What AGX calls you, from Settings. Empty: your account's name again."""
    from agx_env.platforms.system import choose_name
    try:
        name = choose_name(body.get("name"))
    except OSError as e:
        return {"ok": False, "msg": f"could not save it: {e.strerror}"}
    return {"ok": True, "name": name, "msg": f"Hello, {name}" if name else "Back to your account's name"}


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
        with open(CONFIG, encoding="utf-8") as cf:
            lines = cf.read().splitlines()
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


def chat_search(body):
    """The sidebar's search: chats whose title or messages hold every word, best first."""
    q = str(body.get("q") or "").strip()[:200]
    if not q:
        return {"ok": True, "results": []}
    r = _agent().search_chats(q, limit=min(60, int(body.get("limit") or 40)))
    if r.get("error"):
        return {"ok": True, "results": []}         # one-letter queries: the title filter covers them
    return {"ok": True, "results": r.get("results", [])}


def pdf_text(body):
    """The text of a PDF dropped onto the web chat, so the model can read it."""
    import subprocess
    try:
        data = base64.b64decode(str(body.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        return {"ok": False, "msg": "that is not a file"}
    if not data.startswith(b"%PDF"):
        return {"ok": False, "msg": "that is not a PDF"}
    try:
        r = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"], input=data,
                           capture_output=True, timeout=40)
    except FileNotFoundError:
        return {"ok": False, "msg": "reading PDFs needs pdftotext (the poppler package)"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "msg": "the PDF took too long to read"}
    text = r.stdout.decode("utf-8", "replace").strip()
    if not text:
        return {"ok": False, "msg": "no text in this PDF (a scan?)"}
    return {"ok": True, "text": text[:200_000], "pages": text.count("\f") + 1}


def file_analyze(body):
    """Analyze any dropped file (ZIP/TAR, DOCX/XLSX/PPTX, SQLite, PDF, binary) for the web chat."""
    import fileanalyze
    try:
        data = base64.b64decode(str(body.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        return {"ok": False, "msg": "that is not a valid file"}
    name = str(body.get("name") or "file")
    try:
        text, kind = fileanalyze.analyze_bytes(data, name)
    except Exception as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": True, "text": text[:200_000], "kind": kind}


def run_code(body):
    """Run a code block the user clicked Run on, in the sandbox."""
    code = str(body.get("code") or "")
    if not code.strip() or len(code) > 200_000:
        return {"ok": False, "msg": "nothing to run"}
    r = _agent().run_code(str(body.get("language") or ""), code, str(body.get("stdin") or "")[:100_000])
    return dict(r, ok="error" not in r, msg=r.get("error", ""))


def assistant_state(body):
    A = _agent()
    import crews, mcpclient
    from agx_env.platforms import sandbox
    why = sandbox.problem()
    return {"ok": True, "memory": A.memory(), "search": A.search_backend(),
            "skills": [{"name": k, "description": v["description"]} for k, v in A.skills().items()],
            "tools": bool(A.tool_models()), "sandbox": not why, "no_sandbox": why,
            "mcp_catalog": mcpclient.catalog(), "mcp_installed": list(mcpclient.load()),
            "crews": crews.crew_status()}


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
    import knowledge
    rec = A.get_project(str(body.get("slug") or ""))
    if not rec:
        return {"ok": False, "msg": "no such project"}
    chats = A.list_chats(100000)
    return {"ok": True, "project": _proj_card(A, rec, chats), "folder": rec["files"],
            "notes": [_note(n) for n in A.project_notes(rec["slug"])], "files": _files(A, rec),
            "chats": [c for c in chats if c.get("project") == rec["slug"]][:60],
            "routines": [_routine_card(R, r) for r in R.list_all() if r.get("project") == rec["slug"]],
            "knowledge": knowledge.status(project=rec["slug"])}


def project_save(body):
    """Create a project, or change the goal of one."""
    A = _agent()
    slug, goal = str(body.get("slug") or ""), str(body.get("goal") or "")
    if slug and not A.get_project(slug):
        return {"ok": False, "msg": "no such project"}
    try:
        if slug:
            if "goal" in body or "folder" not in body:
                A.set_project_goal(slug, goal)
            rec = A.get_project(slug)
        else:
            rec = A.create_project(str(body.get("name") or ""), goal)
        if "folder" in body:
            r = A.set_project_folder(rec["slug"], str(body["folder"] or ""))
            if r.get("error"):
                return {"ok": False, "msg": r["error"]}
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
            "reminder": bool(rec.get("say")), "passed": rec["schedule"].get("kind") == "once" and not rec.get("enabled", True)
            and rec["schedule"]["at"] <= time.time(),
            "project": rec.get("project"), "enabled": rec.get("enabled", True), "next_run": rec.get("next_run"),
            "last_run": rec.get("last_run"), "last_status": rec.get("last_status"), "runs": rec.get("runs", 0),
            "running": R.running(rec["slug"])}


def routines_list(body):
    R = _routines()
    return {"ok": True, "routines": [_routine_card(R, r) for r in R.list_all()],
            "projects": [{"slug": p["slug"], "name": p["name"]} for p in _agent().list_projects()],
            "templates": R.templates()}


def routine_parse(body):
    """What a schedule means, as the user types it (slug: of the routine being edited)."""
    R = _routines()
    text, rec = str(body.get("schedule") or ""), R.get(str(body.get("slug") or ""))
    try:
        same = rec and text.strip() == R.describe(rec["schedule"])
        say = bool(rec and rec.get("say"))
        s = rec["schedule"] if same else R.parse_schedule(text, once=say, least=R.REMIND_MINUTES if say else R.MIN_MINUTES)
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    nxt = R.next_run(s)
    return {"ok": True, "schedule": R.describe(s), "next_run": nxt, "passed": s["kind"] == "once" and not nxt}


def routine_save(body):
    R = _routines()
    try:
        rec = R.add(str(body.get("name") or ""), str(body.get("schedule") or ""), str(body.get("prompt") or ""),
                    str(body.get("project") or "") or None, key=str(body.get("slug") or "") or None)
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
    if body.get("enabled") is False:
        R.set_enabled(rec["slug"], False)
    return {"ok": True, "slug": rec["slug"]}


def routine_toggle(body):
    try:
        ok = _routines().set_enabled(str(body.get("slug") or ""), bool(body.get("on")))
    except ValueError as e:
        return {"ok": False, "msg": str(e)}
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


# ------------------------------------------------------------------ computer (health + controls)
# The Computer page: live readings of this machine and a few well-known
# controls. Every control is one fixed command (no shell text from the page).
_CPU = {"prev": None}
SHOT = os.path.join(providers.STATE, "shots", "latest.png")


def _run(args, timeout=4):
    import subprocess
    try:
        r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def memory_hogs(n=6):
    """The programs that hold the most memory, all processes of one counted together: ["firefox 3.1 GB", …]."""
    use = {}
    for line in _run(["ps", "-eo", "rss=,comm="]).splitlines():
        kb, _, name = line.strip().partition(" ")
        if kb.isdigit():
            use[name.strip()] = use.get(name.strip(), 0) + int(kb)
    return [f"{name} {kb / 1e6:.1f} GB" for name, kb in sorted(use.items(), key=lambda r: -r[1])[:n] if kb > 5e4]


def _cpu_pct():
    """CPU busy % since the last reading (the page polls every few seconds)."""
    def sample():
        f = [int(x) for x in _read("/proc/stat").split("\n")[0].split()[1:]]
        return sum(f), f[3] + (f[4] if len(f) > 4 else 0)
    try:
        now = sample()
    except (ValueError, IndexError):
        return None
    prev = _CPU["prev"]
    if prev is None:
        time.sleep(0.25)
        prev, now = now, sample()
    _CPU["prev"] = now
    total, idle = now[0] - prev[0], now[1] - prev[1]
    return round(100 * (total - idle) / total) if total > 0 else 0


def _battery():
    import glob
    bats = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bats:
        return None
    b = bats[0]
    out = {"pct": int(_read(b + "/capacity", "0") or 0), "status": _read(b + "/status")}
    try:
        power, energy = int(_read(b + "/power_now", "0")), int(_read(b + "/energy_now", "0"))
        full = int(_read(b + "/energy_full", "0"))
        out["watts"] = round(power / 1e6, 1) if power else 0
        if power and out["status"] == "Discharging":
            out["minutes"] = int(60 * energy / power)
        elif power and out["status"] == "Charging" and full > energy:
            out["minutes"] = int(60 * (full - energy) / power)
    except ValueError:
        pass
    return out


def computer_state(body=None):
    import platform
    import shutil as sh
    if sys.platform == "win32" or not os.path.exists("/proc/meminfo"):
        from agx_env.platforms import detect as _plat_det, system as _plat_sys
        mem = _plat_sys.memory_info()
        load = _plat_sys.cpu_load()
        disk = sh.disk_usage(os.path.abspath(os.sep))
        info = _plat_det.platform_info()
        lite = bool((body or {}).get("lite"))
        procs = [] if lite else _plat_sys.top_processes(limit=6)
        total_b = int(float(mem.get("total_mb") or 0) * 1024 * 1024)
        used_b = int(float(mem.get("used_mb") or 0) * 1024 * 1024)
        return {
            "ok": True,
            "host": platform.node(),
            "os": f"{info.get('distro') or platform.system()} {info.get('release') or ''}".strip(),
            "desktop": "Windows" if sys.platform == "win32" else (os.environ.get("XDG_CURRENT_DESKTOP") or ""),
            "uptime": _plat_sys.uptime_seconds(),
            "load": [round(float(load.get("load_1m") or 0.0), 2)],
            "cpu": load.get("used_pct"),
            "cores": os.cpu_count(),
            "mem": {"used": used_b, "total": total_b},
            "disk": {"used": disk.used, "total": disk.total, "free": disk.free},
            "battery": None,
            "temp": None,
            "volume": {"pct": None, "muted": False},
            "brightness": None,
            "media": None,
            "wifi": None,
            "procs": procs,
            "shot": os.path.getmtime(SHOT) if os.path.exists(SHOT) else None,
        }
    mem = {}
    for line in _read("/proc/meminfo").split("\n"):
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable"):
            mem[k] = int(v.split()[0]) * 1024
    du = sh.disk_usage("/")
    vol = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    m = re.search(r"([\d.]+)", vol)
    bright = _run(["brightnessctl", "-m"]).split(",")
    temp = None
    for zone in ("/sys/class/thermal/thermal_zone0/temp",):
        t = _read(zone)
        if t.isdigit():
            temp = round(int(t) / 1000)
    sensors = _run(["sensors"])
    pk = re.search(r"(?:Package id 0|Tctl|edge):\s*\+([\d.]+)", sensors)
    if pk:
        temp = round(float(pk.group(1)))
    media = _run(["playerctl", "metadata", "--format", "{{status}}\t{{artist}}\t{{title}}\t{{mpris:artUrl}}"])
    wifi = next((l.split(":", 2) for l in _run(["nmcli", "-t", "-f", "active,ssid,signal", "dev", "wifi", "list", "--rescan", "no"]).split("\n")
                 if l.startswith("yes:")), None)
    # top's second pass: CPU over the last 0.3 s, not lifetime. The home
    # screen's gauges ask with "lite" and skip it (0.6 s -> about 0.1 s).
    lite = bool((body or {}).get("lite"))
    out = [] if lite else _run(["top", "-b", "-n", "2", "-d", "0.3", "-o", "%CPU", "-w", "200"], timeout=5).split("\n")
    heads = [i for i, l in enumerate(out) if l.lstrip().startswith("PID ")]
    by_name = {}                                    # one chip per program: chrome's many processes add up
    for line in (out[heads[-1] + 1:] if heads else []):
        f = line.split(None, 11)
        if len(f) == 12 and f[11] not in ("top",) and f[8] not in ("0.0", "0,0"):
            try:
                cpu, rss = float(f[8].replace(",", ".")), float(f[9].replace(",", "."))
            except ValueError:
                continue
            p = by_name.setdefault(f[11][:28], {"name": f[11][:28], "cpu": 0.0, "mem": 0.0})
            p["cpu"], p["mem"] = round(p["cpu"] + cpu, 1), round(p["mem"] + rss, 1)
    procs = sorted(by_name.values(), key=lambda p: -p["cpu"])[:6]
    up = float((_read("/proc/uptime", "0").split() or ["0"])[0])
    name = re.search(r'^PRETTY_NAME="?([^"\n]+)', _read("/etc/os-release"), re.M)
    return {"ok": True, "host": os.uname().nodename, "os": name.group(1) if name else "Linux",
            "desktop": session_env().get("XDG_CURRENT_DESKTOP") or ("Hyprland" if sh.which("hyprctl") else ""),
            "uptime": int(up), "load": _read("/proc/loadavg").split()[:3], "cpu": _cpu_pct(), "cores": os.cpu_count(),
            "mem": {"used": mem.get("MemTotal", 0) - mem.get("MemAvailable", 0), "total": mem.get("MemTotal", 0)},
            "disk": {"used": du.used, "total": du.total, "free": du.free}, "battery": _battery(), "temp": temp,
            "volume": {"pct": round(float(m.group(1)) * 100) if m else None, "muted": "MUTED" in vol},
            "brightness": int(bright[3].rstrip("%")) if len(bright) > 3 and bright[3].rstrip("%").isdigit() else None,
            "media": _media(media),
            "wifi": {"ssid": wifi[1], "signal": int(wifi[2]) if wifi[2].isdigit() else None} if wifi else None,
            "procs": procs, "shot": os.path.getmtime(SHOT) if os.path.exists(SHOT) else None}


COMPUTER_OPS = {
    "sleep": ["systemctl", "suspend"],
    "reboot": ["systemctl", "reboot"],
    "poweroff": ["systemctl", "poweroff"],
    "mute": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
    "play": ["playerctl", "play-pause"],
    "pause": ["playerctl", "pause"],
    "resume": ["playerctl", "play"],
    "next": ["playerctl", "next"],
    "prev": ["playerctl", "previous"],
}


_POWER_OPS = ("reboot", "poweroff", "sleep", "lock")


def computer_do(body):
    """One control from the Computer page, /pc in the terminal, or the agent's computer tool.

    Every call is recorded in the audit log with its actor and real outcome; power actions also get a
    request record first, because the machine may go down before the outcome can be written."""
    body = dict(body or {})
    actor = str(body.pop("_actor", "") or "user")[:40]
    op = str(body.get("op") or "")[:40]
    detail = {k: body.get(k) for k in ("value", "step", "after") if k != "after" or body.get(k)}
    detail["op"] = op
    risk = "high" if op in _POWER_OPS else "low"
    try:
        import security
        if op in _POWER_OPS:
            security.audit_event("computer_control_request", detail, ok=True, actor=actor, risk=risk)
    except Exception:
        security = None
    res = _computer_do(body)
    if security is not None:
        try:
            ok = bool(isinstance(res, dict) and res.get("ok"))
            security.audit_event("computer_control", {**detail, "msg": str((res or {}).get("msg") or "")[:120]},
                                 ok=ok, actor=actor, risk=risk)
        except Exception:
            pass
    return res


def _computer_do(body):
    """The fixed controls themselves. Values are clamped numbers; the commands
    are fixed, so nothing the page sends becomes shell text."""
    import subprocess
    op = str(body.get("op") or "")
    if body.get("after") and op in _POWER_OPS:
        ok, said = later(op, int(body["after"]))
        return {"ok": ok, "msg": said}
    if op == "shot":
        import wabot
        path, err = wabot.desktop_screenshot()
        if err:
            return {"ok": False, "msg": err}
        os.makedirs(os.path.dirname(SHOT), exist_ok=True)
        import shutil
        shutil.move(path, SHOT)                    # /tmp is often another filesystem: os.replace can't cross
        return {"ok": True, "msg": "Screenshot taken", "shot": os.path.getmtime(SHOT)}

    if sys.platform == "win32":
        from agx_env.platforms.process import popen_kwargs
        win_cmds = {
            "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "reboot": ["shutdown", "/r", "/t", "0"],
            "poweroff": ["shutdown", "/s", "/t", "0"],
        }
        if op not in win_cmds:
            return {"ok": False, "msg": f"Windows control '{op}' requires Win32 audio/media helper or is unsupported"}
        try:
            r = subprocess.run(win_cmds[op], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=10, **popen_kwargs(hide_window=True, new_group=False))
            if r.returncode:
                return {"ok": False, "msg": (r.stderr or r.stdout or f"exit {r.returncode}").strip()[:200]}
            return {"ok": True, "msg": {"lock": "Locked", "sleep": "Going to sleep",
                                        "reboot": "Restarting", "poweroff": "Shutting down"}.get(op, "")}
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"ok": False, "msg": str(e)[:200]}

    if op == "lock":
        ok, said = lock_screen()
        return {"ok": ok, "msg": said}
    if op == "cancel":
        ok, said = call_off()
        return {"ok": ok, "msg": said}
    if op == "mute" and body.get("value") is not None:       # said in words: on or off, not "the other way round"
        args = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if body["value"] else "0"]
    elif op == "volume" and body.get("step"):      # the home screen's - / + buttons
        step = max(-100, min(100, int(body.get("step") or 0)))
        args = ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{abs(step)}%{'+' if step > 0 else '-'}"]
    elif op == "volume":
        pct = max(0, min(100, int(body.get("value") or 0)))
        args = ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{pct}%"]
    elif op == "brightness" and body.get("step"):
        step = max(-100, min(100, int(body.get("step") or 0)))
        args = ["brightnessctl", "-q", "-n1", "set", f"{abs(step)}%{'+' if step > 0 else '-'}"]
    elif op == "brightness":
        pct = max(1, min(100, int(body.get("value") or 1)))
        args = ["brightnessctl", "-q", "set", f"{pct}%"]
    elif op in COMPUTER_OPS:
        args = COMPUTER_OPS[op]
    else:
        return {"ok": False, "msg": f"unknown control {op!r}"}
    try:
        r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, env=session_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "msg": str(e)[:200]}
    if r.returncode:
        return {"ok": False, "msg": (r.stderr or r.stdout or f"exit {r.returncode}").strip()[:200]}
    return {"ok": True, "msg": {"sleep": "Going to sleep", "reboot": "Restarting", "poweroff": "Shutting down"}.get(op, "")}


# ------------------------------------------------------------------ the desktop's wallpaper (the glass look)
# The web app can sit on the same wallpaper as the desktop, its panels frosted
# glass over it like Hyprland's windows. HyDE records the wallpaper you picked
# as ~/.cache/hyde/wall.set and its wallbash colours in wall.dcol; without
# HyDE, awww/swww say what they are showing and the colours come from the image.
HYDE_CACHE = os.path.expanduser("~/.cache/hyde")
WALL_DIR = os.path.join(providers.STATE, "wall")
WALL_MAX = 2560                                  # wide enough for the gaps; the glass blurs the rest


def wallpaper_path():
    p = os.path.realpath(os.path.join(HYDE_CACHE, "wall.set"))
    if os.path.isfile(p):
        return p
    for tool in ("awww", "swww"):
        m = re.search(r"image: (.+)$", _run([tool, "query"], timeout=2), re.M)
        if m and os.path.isfile(m.group(1).strip()):
            return m.group(1).strip()
    return None


def _hex(rgb):
    return "%02X%02X%02X" % tuple(max(0, min(255, round(c))) for c in rgb)


def _palette_from_image(path):
    """A fallback for wallbash: the most colourful common colour, lifted to an accent."""
    import colorsys
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((96, 96))
        cols = im.quantize(colors=10).convert("RGB").getcolors(96 * 96) or []
    def score(c):
        n, rgb = c
        h, l, sat = colorsys.rgb_to_hls(*(x / 255 for x in rgb))
        return n * (0.25 + sat) * (0.3 + min(l, 1 - l))
    _, base = max(cols, key=score) if cols else (0, (120, 120, 130))
    h, l, sat = colorsys.rgb_to_hls(*(x / 255 for x in base))
    tone = lambda li, sa: _hex(255 * x for x in colorsys.hls_to_rgb(h, li, min(1, sa)))
    return {"accent": tone(0.78, sat * 1.1), "accent2": tone(0.58, sat), "accent3": tone(0.9, sat * 0.8),
            "tint": tone(0.14, sat * 0.8), "mode": "dark"}


def wall_palette(path=None):
    txt = _read(os.path.join(HYDE_CACHE, "wall.dcol"))
    d = dict(re.findall(r'^dcol_(\w+)="([0-9A-Fa-f]{6})"', txt, re.M))
    mode = re.search(r'^dcol_mode="(\w+)"', txt, re.M)
    if d.get("1xa7"):
        return {"accent": d["1xa7"].upper(), "accent2": d.get("1xa5", d["1xa7"]).upper(),
                "accent3": d.get("1xa9", d["1xa7"]).upper(), "tint": d.get("pry1", "101014").upper(),
                "alts": [d[k].upper() for k in ("2xa7", "3xa7", "4xa7") if d.get(k)],
                "mode": mode.group(1) if mode else "dark"}
    try:
        return _palette_from_image(path) if path else None
    except Exception:                            # an odd file is no reason to lose the page
        return None


def _jpeg_once(src, folder, fit, quality):
    """src as a JPEG in folder, resized by fit(image), made once per version of
    the file; only the newest is kept. PIL has to read it as a picture."""
    import hashlib
    st = os.stat(src)
    key = hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16]
    out = os.path.join(folder, key + ".jpg")
    if os.path.exists(out):
        return out
    from PIL import Image
    os.makedirs(folder, exist_ok=True)
    with Image.open(src) as im:
        im = fit(im.convert("RGB"))
        tmp = out + ".part"
        im.save(tmp, "JPEG", quality=quality)               # quick: a page is waiting for it
    os.replace(tmp, out)
    for f in os.listdir(folder):
        if f != key + ".jpg":
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
    return out


def wall_image():
    """The current wallpaper as a JPEG at most WALL_MAX wide, made once per wallpaper."""
    src = wallpaper_path()
    if not src:
        return None
    from PIL import Image

    def fit(im):
        return im.resize((WALL_MAX, round(im.height * WALL_MAX / im.width)), Image.LANCZOS, reducing_gap=2.0) if im.width > WALL_MAX else im
    return _jpeg_once(src, WALL_DIR, fit, 86)


def _glow_from(im):
    """The two strongest colours in a picture, the one that sits further left first: what its light is made of.
    A picture with one colour gives that colour twice; one with none gives None."""
    import colorsys
    im = im.convert("RGB")
    im.thumbnail((112, 112))
    w, raw, bins = im.width, im.tobytes(), {}
    for i in range(len(raw) // 3):
        h, sat, v = colorsys.rgb_to_hsv(*(c / 255 for c in raw[i * 3:i * 3 + 3]))
        if sat < 0.45 or v < 0.35:
            continue
        b = bins.setdefault(int(h * 24) % 24, [0.0, 0.0, 0.0, 0.0])
        k = sat * v * v                          # bright and pure counts most: a rim of light beats a dark coat
        b[0] += k
        b[1] += k * (i % w) / w
        b[2] += k * sat
        b[3] += k * h
    if not bins:
        return None
    near = lambda a, b: min((a - b) % 24, (b - a) % 24)
    mass = {h: sum(b[0] for o, b in bins.items() if near(h, o) <= 1) for h in bins}
    first = max(mass, key=mass.get)
    far = {h: m for h, m in mass.items() if near(h, first) >= 5}
    second = max(far, key=far.get) if far else None
    if second is None or far[second] < 0.06 * mass[first]:
        second = first
    out = []
    for h in (first, second):
        b = bins[h]
        rgb = colorsys.hls_to_rgb(b[3] / b[0], 0.6, max(0.85, min(1, b[2] / b[0])))
        out.append((b[1] / b[0], _hex(255 * c for c in rgb)))
    out.sort()
    return [c for _, c in out]


_WALL_MADE = {}                                  # {wallpaper's key: its glow}, and the one video being made
_WALL_LOCK = threading.Lock()


def wall_glow(src):
    st = os.stat(src)
    key = (src, st.st_mtime_ns)
    if key not in _WALL_MADE:
        try:
            from PIL import Image
            with Image.open(src) as im:
                glow = _glow_from(im)
        except Exception:                        # not a picture PIL reads: the page keeps its accent
            glow = None
        _WALL_MADE.clear()
        _WALL_MADE[key] = glow
    return _WALL_MADE[key]


# A moving wallpaper (a GIF, an animated WebP) moves behind the home page too: it is made once into a small looping
# VP9 video, which the graphics chip plays for almost nothing where the GIF would keep a core busy.
WALL_LIVE = {".gif", ".webp", ".apng", ".mp4", ".webm", ".mkv", ".mov"}
WALL_VIDEO_MAX = (150 * 2**20, 45.0)             # source bytes, seconds: more than this stays a still


def _wall_video_file(src):
    import hashlib
    st = os.stat(src)
    return os.path.join(WALL_DIR + "-live", hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|1".encode()).hexdigest()[:16] + ".webm")


def _make_wall_video(src, out):
    """src's frames as a silent VP9 loop at most 1920 wide, written to out. True when there was something to move."""
    import av
    part, n = out + ".part", 0
    with av.open(src) as i:
        v = i.streams.video[0]
        rate = max(8, min(30, round(float(v.average_rate or 15))))
        k = min(1, 1920 / v.width)
        w, h = int(v.width * k) // 2 * 2, int(v.height * k) // 2 * 2
        with av.open(part, "w", format="webm") as o:
            t = o.add_stream("libvpx-vp9", rate=rate)
            t.width, t.height, t.pix_fmt, t.bit_rate = w, h, "yuv420p", 0
            t.options = {"crf": "33", "deadline": "realtime", "cpu-used": "5", "row-mt": "1", "threads": "4", "g": "240"}
            first = None
            for f in i.decode(v):
                at = float(f.time or 0)
                first = at if first is None else first
                if at - first > WALL_VIDEO_MAX[1]:
                    break
                want = round((at - first) * rate)
                if want < n:                     # faster than we play: skip
                    continue
                f = f.reformat(width=w, height=h, format="yuv420p")
                f.pts, f.time_base = want, t.codec_context.time_base
                n = want + 1
                o.mux(t.encode(f))
            o.mux(t.encode(None))
    if n < 2:
        os.remove(part)
        return False
    os.replace(part, out)
    return True


def wall_video(make=True):
    """The current wallpaper as a looping video, or None: it does not move, or the video is still being made (once, in the
    background, on the first ask)."""
    src = wallpaper_path()
    if not src or os.path.splitext(src)[1].lower() not in WALL_LIVE or os.path.getsize(src) > WALL_VIDEO_MAX[0]:
        return None
    out = _wall_video_file(src)
    if os.path.exists(out):
        return out if os.path.getsize(out) else None          # an empty file: tried, and it does not move
    if make and _WALL_LOCK.acquire(blocking=False):
        def work():
            try:
                os.makedirs(os.path.dirname(out), exist_ok=True)
                try:
                    ok = _make_wall_video(src, out)
                except Exception:                # no video library, or an odd file: the still does
                    ok = False
                if not ok:
                    open(out, "wb").close()
                for f in os.listdir(os.path.dirname(out)):    # only the newest is kept
                    if f != os.path.basename(out):
                        os.remove(os.path.join(os.path.dirname(out), f))
            except OSError:
                pass
            finally:
                _WALL_LOCK.release()
        threading.Thread(target=work, name="wall-video", daemon=True).start()
    return None


# ---------------------------------------------------------------- the weather
# For the home deck: wttr.in's JSON (no key; it places this machine from its
# address), fetched at most every 20 minutes and kept between restarts. When
# it cannot be reached, the last reading is better than none.
WEATHER_FILE = os.path.join(providers.STATE, "weather.json")
WEATHER_TTL = 20 * 60


def _weather_parse(j):
    cur = (j.get("current_condition") or [{}])[0]
    day = (j.get("weather") or [{}])[0]
    area = (j.get("nearest_area") or [{}])[0]
    sky = (day.get("astronomy") or [{}])[0]
    first = lambda xs: ((xs or [{}])[0].get("value") or "").strip()
    return {"temp": int(cur["temp_C"]), "feels": int(cur.get("FeelsLikeC") or cur["temp_C"]),
            "desc": first(cur.get("weatherDesc")), "code": int(cur.get("weatherCode") or 113),
            "humidity": int(cur.get("humidity") or 0), "wind": int(cur.get("windspeedKmph") or 0),
            "place": first(area.get("areaName")), "high": int(day.get("maxtempC") or cur["temp_C"]),
            "low": int(day.get("mintempC") or cur["temp_C"]),
            "sunrise": sky.get("sunrise", ""), "sunset": sky.get("sunset", "")}


def weather(body=None):
    try:
        with open(WEATHER_FILE, encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and time.time() - cached.get("at", 0) < WEATHER_TTL:
        return dict(cached, ok=True)
    import urllib.request
    try:
        req = urllib.request.Request("https://wttr.in/?format=j1", headers={"User-Agent": "curl/8.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            out = dict(_weather_parse(json.loads(r.read(500_000))), at=time.time())
    except Exception as e:                      # offline, or wttr.in is having a day
        if cached:
            return dict(cached, ok=True, stale=True)
        return {"ok": False, "msg": f"no weather right now ({type(e).__name__})"}
    os.makedirs(os.path.dirname(WEATHER_FILE), exist_ok=True)
    tmp = WEATHER_FILE + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.replace(tmp, WEATHER_FILE)
    return dict(out, ok=True)


# ---------------------------------------------------------------- the playing track's cover
# playerctl gives mpris:artUrl: a web address (Spotify) the page loads itself,
# or a file (browsers, mpv) that /art.jpg serves as a small JPEG.
ART_DIR = os.path.join(providers.STATE, "art")
ART_MAX = 512
ART_BYTES = 20 * 1024 * 1024


def _media(line):
    if not line:
        return None
    f = (line.split("\t") + [""] * 4)[:4]
    m = dict(zip(("status", "artist", "title"), f[:3]))
    art = f[3].strip()
    if art.startswith(("https://", "http://")):
        m["art"] = art
    elif art.startswith("file://"):
        import hashlib
        src = _art_file(art)
        if src:
            st = os.stat(src)
            m["art"] = "/art.jpg?v=" + hashlib.sha1(f"{src}|{st.st_mtime_ns}".encode()).hexdigest()[:12]
    return m


def _art_file(url):
    from urllib.parse import unquote, urlparse
    src = unquote(urlparse(url).path)
    try:
        st = os.stat(src)
    except OSError:
        return None
    import stat
    return src if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= ART_BYTES else None


def art_image():
    """The playing track's cover from disk as a JPEG at most ART_MAX square, or None."""
    url = _run(["playerctl", "metadata", "mpris:artUrl"])
    src = _art_file(url) if url.startswith("file://") else None
    if not src:
        return None

    def fit(im):
        im.thumbnail((ART_MAX, ART_MAX))
        return im
    return _jpeg_once(src, ART_DIR, fit, 88)


def wall_key():
    """Changes with the wallpaper and with its colours, which HyDE writes a moment later."""
    import zlib
    src = wallpaper_path()
    if not src:
        return ""
    seen = [src]
    for p in (src, os.path.join(HYDE_CACHE, "wall.dcol")):
        try:
            st = os.stat(p)
            seen.append(f"{os.path.realpath(p)}|{st.st_mtime_ns}|{st.st_size}")
        except OSError:
            seen.append("")
    return f"{zlib.crc32(chr(10).join(seen).encode('utf-8', 'surrogateescape')):08x}"


def wall_next(key, limit=25.0):
    """Answers as soon as the desktop's wallpaper is another one than `key`, or after `limit` seconds: the page asks again
    and again, so it changes together with the desktop. Without HyDE a program has to be asked, so that is done less often."""
    end, pause = time.monotonic() + limit, 0.2 if os.path.exists(os.path.join(HYDE_CACHE, "wall.set")) else 2.0
    while wall_key() == key and time.monotonic() < end:
        time.sleep(pause)
    return wall_state()


def wall_state(body=None):
    key = wall_key()
    src = wallpaper_path()
    if not src:
        return {"ok": True, "has": False, "k": ""}
    st = os.stat(src)
    live = bool(wall_video())
    return {"ok": True, "has": True, "k": key, "name": os.path.splitext(os.path.basename(src))[0],
            "v": f"{int(st.st_mtime)}{st.st_size % 100000}{sum(src.encode('utf-8', 'surrogateescape')) % 1000}", "palette": wall_palette(src), "glow": wall_glow(src),
            "live": live, "making": not live and _WALL_LOCK.locked()}


# ------------------------------------------------------------------ free up space (Computer page)
# Folders that only hold caches: emptying them is safe, they refill when needed.
# Running browsers' caches are left out (in use). Root-owned ones get the
# command to run instead, since sudo cannot prompt from here.
SPACE_CLEAN = {
    "yay": ("AUR build cache", "yay", "~/.cache/yay"),
    "paru": ("AUR build cache", "paru", "~/.cache/paru"),
    "pip": ("pip downloads", "pip", "~/.cache/pip"),
    "uv": ("uv downloads", "uv", "~/.cache/uv"),
    "pnpm": ("pnpm cache", "pnpm", "~/.cache/pnpm"),
    "npm": ("npm cache", "npm", "~/.npm/_cacache"),
    "yarn": ("Yarn cache", "yarn", "~/.cache/yarn"),
    "go": ("Go build cache", "go", "~/.cache/go-build"),
    "thumbs": ("Thumbnails", "", "~/.cache/thumbnails"),
    "trash": ("Trash", "", "~/.local/share/Trash"),
}
SPACE_ROOT = {
    "pacman": ("Old package downloads", "pacman", "/var/cache/pacman/pkg", "sudo paccache -rk1"),
    "journal": ("System logs", "journald", "/var/log/journal", "sudo journalctl --vacuum-size=200M"),
}
_SPACE = {"at": 0, "busy": False, "items": [], "big": []}
_SPACE_LOCK = threading.Lock()


def _du(path, timeout=90):
    """Bytes under path (one filesystem, no symlinks), or None. du still
    prints the total when a few entries are unreadable (root's partial
    downloads), it only exits 1, so the output counts either way."""
    import subprocess
    try:
        r = subprocess.run(["du", "-sxb", path], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout)
        return int(r.stdout.split()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


def _space_scan():
    import shutil as sh
    try:
        items = []
        for key, (label, tool, path) in SPACE_CLEAN.items():
            p = os.path.expanduser(path)
            if os.path.isdir(p) and not os.path.islink(p):
                n = _du(p)
                if n and n >= 20e6:
                    items.append({"key": key, "label": label, "tool": tool, "path": path, "bytes": n})
        for key, (label, tool, path, cmd) in SPACE_ROOT.items():
            n = _du(path)
            if n and n >= 200e6:
                it = {"key": key, "label": label, "tool": tool, "path": path, "bytes": n, "cmd": cmd}
                if key == "pacman" and not sh.which("paccache"):
                    it["cmd"] = "sudo pacman -Sc"
                elif key == "pacman":                       # its dry run needs no root: what the command would free
                    m = re.search(r"disk space saved:\s*([\d.]+)\s*([KMGT])iB", _run(["paccache", "-dk1"], timeout=30))
                    if m:
                        it["saves"] = int(float(m[1]) * 1024 ** " KMGT".index(m[2]))
                items.append(it)
        home, big = os.path.expanduser("~"), []
        for e in os.scandir(home):                  # what else is large: shown, never deleted from here
            if e.is_dir(follow_symlinks=False):
                n = _du(e.path, timeout=120)
                if n and n >= 1e9:
                    big.append({"name": "~/" + e.name, "bytes": n})
        big.sort(key=lambda b: -b["bytes"])
        items.sort(key=lambda i: -i["bytes"])
        _SPACE.update(items=items, big=big[:8], at=time.time())
    finally:
        _SPACE["busy"] = False


def space_state(body=None):
    """The Free up space card: cache folders worth emptying, root-owned ones
    with their command, and the biggest folders in home. du is slow on a big
    disk, so the scan runs in the background and the page polls."""
    import shutil as sh
    fresh = body and body.get("rescan")
    with _SPACE_LOCK:
        if not _SPACE["busy"] and (fresh or time.time() - _SPACE["at"] > 600):
            _SPACE["busy"] = True
            threading.Thread(target=_space_scan, daemon=True).start()
    du = sh.disk_usage("/")
    return {"ok": True, "busy": _SPACE["busy"], "at": _SPACE["at"], "items": _SPACE["items"], "big": _SPACE["big"],
            "disk": {"used": du.used, "total": du.total, "free": du.free}}


def space_clean(body):
    """Empty one cache folder from SPACE_CLEAN (its contents, not the folder)."""
    import shutil as sh
    key = str(body.get("key") or "")
    if key not in SPACE_CLEAN:
        return {"ok": False, "msg": "that folder can't be cleaned from here"}
    p = os.path.expanduser(SPACE_CLEAN[key][2])
    if not os.path.isdir(p) or os.path.islink(p):
        return {"ok": True, "freed": 0}
    before = sh.disk_usage("/").free
    for e in os.scandir(p):
        try:
            if e.is_dir(follow_symlinks=False):
                sh.rmtree(e.path, ignore_errors=True)
            else:
                os.unlink(e.path)
        except OSError:
            continue
    if key == "trash":                              # Trash keeps its folders: files/ info/ expunged/
        for sub in ("files", "info"):
            os.makedirs(os.path.join(p, sub), exist_ok=True)
    freed = max(0, sh.disk_usage("/").free - before)
    _SPACE["items"] = [i for i in _SPACE["items"] if i["key"] != key]
    return {"ok": True, "freed": freed}


# ------------------------------------------------------------------ phone (WhatsApp + Telegram)
_TG_BOT = {"name": None, "at": 0}


def phone_state(body=None):
    """The Phone page: WhatsApp link state (with the QR while pairing) and the
    Telegram bot. Polled every second or two while the page is open."""
    import wabot
    import tgbot
    wa = wabot.status()
    wa["paired"] = len(wa.get("paired") or [])
    me = (wa.get("me") or "").split("@")[0].split(":")[0]
    wa["me"] = f"+{me[:2]} ••••• {me[-3:]}" if len(me) > 6 else ""             # never the full number on screen
    tg = {"token": bool(tgbot.token()), "online": tgbot.GATEWAY.is_set(),
          "paired": len(tgbot.load().get("allowed", {})), "commands": tgbot.commands_on()}
    if tg["token"] and time.time() - _TG_BOT["at"] > 600:
        try:
            _TG_BOT["name"] = "@" + tgbot.call("getMe", timeout=8).get("username", "")
        except Exception:
            pass
        _TG_BOT["at"] = time.time()
    tg["bot"] = _TG_BOT["name"]
    import shutil as sh
    du = sh.disk_usage("/")
    return {"ok": True, "whatsapp": wa, "telegram": tg, "activity": wabot.activity(25),
            "disk": {"pct": round(100 * du.used / du.total) if du.total else 0, "free": du.free}}


def phone_do(body):
    """Phone page buttons: link (show a QR), cancel, unlink, and the commands /
    alerts switches. Auto-run stays a phone/CLI choice on purpose."""
    import wabot
    op = str(body.get("op") or "")
    if op == "wa_pair":
        if not wabot.deps_ready():
            return {"ok": False, "msg": "the WhatsApp helper is not installed: agx whatsapp setup"}
        if wabot.STATE_INFO["state"] == "off":
            wabot.start_gateway()
        if not wabot.request_pair():
            return {"ok": False, "msg": "already linked"}
        return {"ok": True, "msg": "getting a QR…"}
    if op == "wa_cancel":
        wabot.cancel_pair()
        return {"ok": True}
    if op == "wa_unlink":
        return {"ok": wabot.unlink() == "ok"}
    if op == "wa_commands":
        wabot.set_commands(bool(body.get("on")))
        return {"ok": True, "on": wabot.commands_on()}
    if op == "wa_alerts":
        wabot.set_alerts(bool(body.get("on")))
        return {"ok": True, "on": wabot.alerts_on()}
    return {"ok": False, "msg": f"unknown op {op!r}"}


_AUDIO_EXT_BY_MIME = {
    "audio/wav": "wav",
    "audio/wave": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/webm": "webm",
}


def _decode_b64_audio(body):
    import base64
    raw_b64 = (body.get("audio_b64") or "").strip()
    if not raw_b64:
        return b"", "", ""
    mime = (body.get("mime") or "audio/webm").split(";")[0].strip().lower()
    ext = _AUDIO_EXT_BY_MIME.get(mime, "webm")
    return base64.b64decode(raw_b64), mime, ext


def _voice_tts_chunk(text, engine, voice_name, speed, seq, epoch):
    import base64, voice
    cleaned = voice.clean_for_speech(text)
    if not cleaned or len(cleaned) < 2:
        return None
    t0 = time.monotonic()
    data, ctype, ext = voice.synthesize(cleaned, engine=engine, voice=voice_name, speed=speed)
    if not data:
        return None
    return {
        "seq": seq,
        "epoch": epoch,
        "text": cleaned,
        "audio_b64": base64.b64encode(data).decode(),
        "mime": ctype,
        "ext": ext,
        "ms": round((time.monotonic() - t0) * 1000, 1),
    }


def voice_status(_body):
    import voice
    return {"ok": True, **voice.status()}


def _voice_health_payload():
    import voice
    health = voice.health_check()
    ready = bool(health.get("ok"))
    return {**health, "ok": True, "ready": ready}


def voice_health(_body):
    return _voice_health_payload()


def voice_models(_body):
    import voice
    return {"ok": True, **voice.model_status()}


def voice_warmup(body):
    import voice
    return {
        "ok": True,
        **voice.warmup_models(
            load_stt=bool((body or {}).get("stt", True)),
            load_tts=bool((body or {}).get("tts", True)),
        ),
    }


def voice_unload(_body):
    import voice
    return {"ok": True, **voice.unload_models()}


def voice_config_set(body):
    import voice
    cfg = voice.set_voice_config(body or {})
    return {"ok": True, "config": cfg, "status": voice.status()}


def voice_session(body):
    import security, voice
    b = body or {}
    op = str(b.get("op") or "state").lower()
    sid = str(b.get("session_id") or "")
    cfg = voice.voice_config()
    if op == "start":
        sess = voice.SESSIONS.start_session(
            session_id=sid or None,
            mode=str(b.get("mode") or cfg.get("activation_mode") or "continuous"),
            device=str(b.get("device") or cfg.get("mic_device_id") or ""),
        )
        if b.get("warmup"):                      # what the first question would otherwise wait for
            def ready():
                try:
                    import agent, mcpclient
                    voice_facts()
                    if not voice._voice_offline(cfg):
                        agent.tool_models(True)
                        mcpclient.schemas_soon("")
                except Exception:
                    pass
            threading.Thread(target=ready, name="agx-voice-ready", daemon=True).start()
        if (
            b.get("warmup")
            and not voice._SHUTDOWN_EV.is_set()
            and not voice._WARMUP_LOCK.locked()
            and voice.local_whisper_path(cfg=cfg)
            and voice._kokoro_ready()
        ):
            threading.Thread(
                target=voice.warmup_models,
                kwargs={"load_stt": True, "load_tts": True, "cfg": cfg},
                daemon=True,
                name="agx-voice-warmup",
            ).start()
        return {"ok": True, "session": sess}
    if op == "recover":
        sess = voice.SESSIONS.recover_session(
            session_id=sid or None,
            detail=str(b.get("detail") or "recovered"),
        )
        return {"ok": True, "session": sess}
    if op == "pause":
        sess = voice.SESSIONS.get_session(sid) or voice.SESSIONS.start_session(session_id=sid or None)
        sess = voice.SESSIONS.transition(sess["session_id"], "IDLE", detail="paused", paused=True)
        return {"ok": True, "session": sess}
    if op == "resume":
        sess = voice.SESSIONS.get_session(sid) or voice.SESSIONS.recover_session(session_id=sid or None)
        if sess and sess.get("state") == "CLOSED":
            sess = voice.SESSIONS.transition(sess["session_id"], "RECOVERING", detail="reopening closed session")
        if not sess:
            sess = voice.SESSIONS.start_session(session_id=sid or None)
        sess = voice.SESSIONS.transition(sess["session_id"], "LISTENING", detail="resumed", paused=False)
        return {"ok": True, "session": sess}
    if op == "mute":
        sess = voice.SESSIONS.get_session(sid) or voice.SESSIONS.start_session(session_id=sid or None)
        muted = bool(b.get("muted", True))
        target = "IDLE" if muted else "LISTENING"
        if sess.get("state") == "CLOSED" and target == "LISTENING":
            sess = voice.SESSIONS.transition(sess["session_id"], "RECOVERING", detail="reopening closed session")
        sess = voice.SESSIONS.transition(sess["session_id"], target, detail="muted" if muted else "unmuted", muted=muted)
        return {"ok": True, "session": sess}
    if op == "interrupt":
        cur = voice.SESSIONS.get_session(sid)
        if cur and cur.get("active_run_id"):
            security.request_cancel(cur["active_run_id"], "voice interrupt")
        stopped = bool(voice.stop_speaking())
        sess = voice.SESSIONS.interrupt(session_id=sid or None, detail=str(b.get("detail") or "barge-in"))
        return {"ok": True, "stopped": stopped, "epoch": voice.current_epoch(), "session": sess}
    if op == "close":
        cur = voice.SESSIONS.get_session(sid)
        if cur and cur.get("active_run_id"):
            security.request_cancel(cur["active_run_id"], "voice session closed")
        voice.stop_speaking()
        sess = voice.SESSIONS.close_session(session_id=sid or None, detail=str(b.get("detail") or "closed"))
        return {"ok": True, "session": sess}
    if op == "transition":
        target = str(b.get("state") or "LISTENING").upper()
        sess = voice.SESSIONS.transition(
            sid, target,
            detail=str(b.get("detail") or ""),
            error=b.get("error"),
        )
        return {"ok": True, "session": sess}
    expired = voice.SESSIONS.expire_stale(cfg.get("session_timeout_s"))
    return {"ok": True, "session": voice.SESSIONS.get_session(sid), "expired": expired}


def voice_stt(body):
    import voice
    try:
        audio, mime, ext = _decode_b64_audio(body)
    except Exception as e:
        return {"ok": False, "msg": f"invalid base64 audio: {e}"}
    if not audio:
        return {"ok": False, "msg": "missing audio_b64"}
    sid = str(body.get("session_id") or "")
    if sid:
        sess = voice.SESSIONS.get_session(sid)
        if sess and (sess.get("muted") or sess.get("paused")):
            return {"ok": True, "text": "", "final": False, "muted": True}
    try:
        kw = {}
        if body.get("model"):
            kw["model"] = str(body["model"])
        if body.get("language"):
            kw["language"] = str(body["language"])
        if body.get("engine"):
            kw["engine"] = str(body["engine"])
        if not body.get("partial") and getattr(voice.transcribe, "_is_agx_default", None) is not True:
            text = voice.transcribe(audio, filename=f"audio.{ext}", content_type=mime, **kw)
            return {"ok": True, "text": text, "final": True}
        res = voice.transcribe_incremental(
            audio,
            partial=bool(body.get("partial")),
            filename=f"audio.{ext}",
            content_type=mime,
            **kw,
        )
        return {"ok": True, **res}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


def voice_tts(body):
    import base64, voice
    text = (body.get("text") or "").strip()
    if not text:
        return {"ok": False, "msg": "missing text"}
    try:
        speed = float(body["speed"]) if body.get("speed") is not None else None
        data, ctype, _ext = voice.synthesize(
            text, engine=body.get("engine") or "auto", voice=body.get("voice") or "", speed=speed
        )
        return {"ok": True, "audio_b64": base64.b64encode(data).decode(), "mime": ctype}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


def voice_barge(body=None):
    import security, voice
    b = body or {}
    sid = str(b.get("session_id") or "")
    rid = str(b.get("run_id") or "")
    if rid:
        security.request_cancel(rid, "voice barge-in")
    cur = voice.SESSIONS.get_session(sid) if sid else voice.SESSIONS.get_session()
    # If caller specified a superseded run_id while a newer turn already holds the session,
    # only cancel the old run_id without killing the active session/epoch.
    if cur and rid and cur.get("active_run_id") and cur.get("active_run_id") != rid:
        return {"ok": True, "stopped": False, "epoch": voice.current_epoch(), "session": cur}
    if cur:
        try:
            sess = voice.SESSIONS.interrupt(cur["session_id"], detail="barge-in")
            return {"ok": True, "stopped": bool(sess.get("stopped")), "epoch": voice.current_epoch(), "session": sess}
        except Exception:
            sess = cur
            return {"ok": True, "stopped": bool(voice.stop_speaking()), "epoch": voice.current_epoch(), "session": sess}
    return {"ok": True, "stopped": bool(voice.stop_speaking()), "epoch": voice.current_epoch(), "session": None}


# What a spoken turn is told. The full assistant's instructions and all its tools are some 4,000 tokens: read before every
# answer, and two questions a minute would use up a free provider's allowance. Voice has its own page of a few hundred
# words, with this computer's readings in it, so "how is my battery" needs no tool at all.
_FACTS = {"at": 0.0, "d": None, "busy": None}


def voice_facts(max_age=25, wait=0.0):
    """This computer's readings, at most max_age seconds old, or the last ones while new ones are being taken."""
    if time.monotonic() - _FACTS["at"] > max_age or not _FACTS["d"]:
        t = _FACTS["busy"]
        if not (t and t.is_alive()):
            def take():
                try:
                    _FACTS.update(d=computer_state(), at=time.monotonic())
                    if not providers.is_offline():
                        weather()                     # cached for twenty minutes; ready for the next question
                except Exception:
                    pass
            t = _FACTS["busy"] = threading.Thread(target=take, name="voice-facts", daemon=True)
            t.start()
        if wait:
            t.join(wait)
    return _FACTS["d"]


# Which words call for which reading. A voice question goes to a cloud model, so it takes along what it is about and
# nothing else: not where you are, what you listen to or how your computer is doing. The name of the network never goes.
VOICE_ABOUT = {
    "battery": r"batter|charg|\bpower\b|plug", "cpu": r"\bcpu\b|processor|temperature|overheat|\bfans?\b|\bslow|\blag|\bload\b",
    "memory": r"memory|\bram\b|\bslow|\blag", "disk": r"\bdisk|storage|\bspace\b|\bdrive\b|gigabyte|\bgigs?\b",
    "wifi": r"wi-?\s?fi|internet|network|signal|online|offline|connect", "sound": r"volume|loud|quiet|sound|\bmute|\bhear\b|speaker",
    "brightness": r"bright|\bdim|\bscreen\b|\bdark",
    "weather": r"weather|\brain|umbrella|outside|outdoors|\bcold\b|\bhot\b|\bwarm|sunny|cloud|temperature|forecast|jacket|storm|\bwind|snow|degrees",
    "media": r"\bsongs?\b|music|\bplaying\b|\btrack\b|artist|singer|\bband\b|album|listening|who (?:sings|is this)|what(?:'s| is) this",
}
VOICE_WHOLE = re.compile(r"\b(?:my|this|the) (?:computer|laptop|pc|machine|system)\b|\bhow are you (?:running|holding up)\b|\bstatus\b|\bdiagnos", re.I)


def _facts_line(d, text):
    """The readings the words ask about, as one line; "" when they ask about none."""
    if not d:
        return ""
    whole = bool(VOICE_WHOLE.search(text or ""))
    want = lambda k: whole and k not in ("weather", "media") or bool(re.search(VOICE_ABOUT[k], (text or "").lower()))
    out, b, mem, disk = [], d.get("battery"), d.get("mem") or {}, d.get("disk") or {}
    if b and want("battery"):
        out.append(f"battery {b.get('pct')} percent, {str(b.get('status') or '').lower()}")
    if d.get("cpu") is not None and want("cpu"):
        out.append(f"processor {d['cpu']} percent" + (f" at {d['temp']} degrees" if d.get("temp") is not None else ""))
    if mem.get("total") and want("memory"):
        out.append(f"memory {round(100 * mem['used'] / mem['total'])} percent of {round(mem['total'] / 1e9)} GB used")
    if disk.get("free") is not None and want("disk"):
        out.append(f"{round(disk['free'] / 1e9)} GB of disk free")
    w = d.get("wifi")
    if want("wifi"):
        out.append(f"Wi-Fi connected, signal {w.get('signal')} percent" if w else "Wi-Fi off")
    v = d.get("volume") or {}
    if v.get("pct") is not None and want("sound"):
        out.append("sound muted" if v.get("muted") else f"volume {v['pct']} percent")
    if d.get("brightness") is not None and want("brightness"):
        out.append(f"brightness {d['brightness']} percent")
    if want("weather"):
        try:                                     # the home page's forecast, when it is fresh
            with open(WEATHER_FILE, encoding="utf-8") as f:
                x = json.load(f)
            if time.time() - x.get("at", 0) < 3 * 3600:
                out.append(f"weather here in {x.get('place')}: {str(x.get('desc') or '').lower()}, {x.get('temp')} degrees Celsius, "
                           f"today {x.get('low')} to {x.get('high')}")
        except (OSError, ValueError):
            pass
    m = d.get("media")
    if m and m.get("title") and want("media"):
        out.append(f"{str(m.get('status') or 'playing').lower()}: {m['title'][:60]}" + (f" by {m['artist'][:40]}" if m.get("artist") else ""))
    return "This computer now: " + "; ".join(out) + "." if out else ""


def _facts_answer(what, d):
    """One reading as a sentence, or None when there is none (the model then takes the turn)."""
    d = d or {}
    b, mem, disk, w = d.get("battery"), d.get("mem") or {}, d.get("disk") or {}, d.get("wifi")
    if what == "battery" and b and b.get("pct") is not None:
        st = str(b.get("status") or "").lower()
        return f"The battery is at {b['pct']} percent" + (", and charging." if st == "charging" else ", plugged in." if st in ("full", "not charging") else
                                                         ", running on battery." if st == "discharging" else ".")
    if what == "disk" and disk.get("free") is not None:
        return f"You have {round(disk['free'] / 1e9)} gigabytes free of {round(disk['total'] / 1e9)}."
    if what == "memory" and mem.get("total"):
        return f"{round(mem['used'] / 1e9)} of {round(mem['total'] / 1e9)} gigabytes of memory are in use."
    if what == "cpu" and d.get("cpu") is not None:
        return f"The processor is at {d['cpu']} percent" + (f" and {d['temp']} degrees." if d.get("temp") is not None else ".")
    if what == "wifi" and "wifi" in d:
        return f"You're on {w['ssid']}, with a signal of {w['signal']} percent." if w and w.get("ssid") else "Wi-Fi is off or not connected."
    return None


VOICE_TOOLS = ("web_search", "read_url", "computer", "remember", "search_chats")
VOICE_TOOLS_FOR = (                              # and these when the words call for them
    (r"browser|web ?site|web ?page|\bpages?\b|\btabs?\b|chrome|\bopen\b|click|youtube|gmail|e-?mails?|inbox|log ?in|sign in|\bplay\b|watch|order|book",
     ("browser",)),
    (r"\brun\b|command|terminal|\bgit\b|commit|\btests?\b|\bbuild\b|install|update|script|files?\b|folder|process|service|download",
     ("run_command", "run_code")),
    (r"\bcode\b|program|python|calculat|comput|plot|convert", ("run_code",)),
    (r"remind|don'?t let me forget|\balarm|\btimer|wake me", ("remind",)),
    (r"project|\brepo|\bbug|\bfix|implement|refactor|review|research|compare|\bplan\b|report|skill|crew|agents?\b|trend|news",
     ("use_skill", "delegate", "todo", "trend_watch", "crew_run")),
)
# Said while a slow tool runs, when the answer has not begun: silence sounds like a fault.
VOICE_WAIT = {"web_search": ("Let me look that up.", "Looking that up."), "read_url": ("Let me read that.",),
              "browser": ("One moment.", "Opening it."), "run_command": ("Running that now.",), "run_code": ("Let me work that out.",),
              "delegate": ("Give me a moment with that.",), "crew_run": ("Give me a moment with that.",),
              "trend_watch": ("Let me see what's new.",)}


def voice_tools(text, allowed=None):
    names = list(VOICE_TOOLS)
    for pat, more in VOICE_TOOLS_FOR:
        if re.search(pat, (text or "").lower()):
            names += [n for n in more if n not in names]
    try:                                         # the user's own tool servers, when the words name one
        import mcpclient
        if "mcp" in (text or "").lower() or any(re.search(rf"\b{re.escape(n.split('-')[0].lower())}\b", (text or "").lower()) for n in mcpclient.load()):
            names.append("mcp")
    except Exception:
        pass
    return tuple(n for n in names if allowed is None or n in allowed)


def voice_brief(cfg=None, facts=None, plan=False, text=""):
    import agent, voice
    now = _facts_line(facts, text)
    known = [str(m.get("text") if isinstance(m, dict) else m)[:160] for m in (agent.memory() or [])[-12:]]
    return "\n".join(x for x in (
        "You are AGX, the voice assistant on the user's own Linux computer. The user talks to you, and what you write is read aloud.",
        voice._voice_system_prompt(cfg),
        "Write only what should be heard: plain words, no Markdown, no links, no symbols. Write numbers, times and dates as digits (3:40 PM, 21 degrees, 1969).",
        f"It is {time.strftime('%A %d %B %Y')}, {time.strftime('%I:%M %p').lstrip('0')}.",
        now,
        ("Answer from the lines above (the readings are fresh) and from what you know" if now else "Answer from what you know") +
        " whenever you can. Use a tool only when the answer needs one: web_search for anything recent or that you are unsure of, "
        "computer to read or change something on this computer or look at the screen.",
        "What you were told comes from speech recognition and can be slightly off: go by the likely meaning." +
        (" You may look things up but change nothing in this mode." if plan else ""),
        ("What you know about the user: " + " | ".join(known)) if known else "",
    ) if x)


def _voice_control(args, perm_mode):
    """Volume, brightness, music, lock, said as a whole sentence: done at once, under the same rules as when a model asks.
    {"n": the new level} or None when it could not be done (the model then takes the turn)."""
    import agent, voice
    a = dict(args)
    step = a.pop("step", None)
    if step is not None:
        d = voice_facts(max_age=4, wait=1.5) or {}
        now = (d.get("volume") or {}).get("pct") if a["action"] == "volume" else d.get("brightness")
        if now is None:
            return None
        a["value"] = max(0 if a["action"] == "volume" else 5, min(100, int(now) + step))
    r = agent.computer(a, approve=lambda kind, x: x.get("action") == "lock" and perm_mode == "auto"      # your own words, and harmless
                       or voice._voice_approve(kind, x, perm_mode=perm_mode))
    if not isinstance(r, dict) or r.get("error") or r.get("ok") is False:
        return None
    _FACTS["at"] = 0.0
    return {"n": a.get("value")}


def voice_instant(text, perm_mode="auto", use_tools=True):
    """What needs no model, already done: {"intent", "reply"}, or None when a model should take the turn."""
    from agx_env.interfaces.voice_runtime import match_fast_path
    hit = match_fast_path(text)
    if not hit or hit["intent"] not in ("computer", "facts"):
        return hit
    if not use_tools:
        return None
    if hit["intent"] == "facts":
        said = _facts_answer(hit["args"]["what"], voice_facts(max_age=20, wait=2.0))
        return dict(hit, reply=said) if said else None
    did = _voice_control(hit["args"], perm_mode) if perm_mode != "plan" else None
    return dict(hit, reply=hit["reply"].format(n=did["n"])) if did else None


def voice_stream(body):
    """Streaming real-time conversational voice generator yielding NDJSON events.

    Events emitted: session, state, transcript, stt, model, tool, tool_done, ask, asked,
    delta, tts_chunk, metrics, done, error. Supports barge-in epoch/run cancellation,
    sentence-pipelined ordered TTS synthesis, security parity approval gates, and
    seamless text <-> voice context sharing.
    """
    import concurrent.futures
    import hud
    import providers
    import security
    import voice

    b = body or {}
    cfg = voice.voice_config()
    sid = str(b.get("session_id") or "")
    perm_mode = str(b.get("mode") or "auto").lower()
    if perm_mode not in ("auto", "ask", "plan"):
        perm_mode = "auto"

    sess = voice.SESSIONS.get_session(sid) if sid else None
    if not sess or sess.get("state") in ("CLOSED", "ERROR"):
        sess = voice.SESSIONS.start_session(
            session_id=sid or None,
            mode=str(cfg.get("activation_mode") or "continuous"),
            device=str(cfg.get("mic_device_id") or ""),
        )
    sid = sess["session_id"]

    if (sess.get("paused") or sess.get("muted")) and b.get("audio_b64") and not b.get("text"):
        yield {"session": sess, "paused": True, "done": True}
        return

    run_id = str(b.get("run_id") or f"vturn_{secrets.token_hex(6)}")
    epoch = voice.current_epoch()
    cancel_ev = threading.Event()
    t_turn0 = time.monotonic()

    def _cancelled():
        return cancel_ev.is_set() or security.is_cancelled(run_id) or (voice.current_epoch() != epoch)

    def _finish_interrupted(detail="barge-in"):
        cur_s = voice.SESSIONS.get_session(sid)
        if cur_s and cur_s.get("active_run_id") in ("", run_id):
            return voice.SESSIONS.transition(sid, "INTERRUPTED", detail=detail, active_run_id="")
        return cur_s or sess

    yield {"session": sess, "run_id": run_id, "epoch": epoch}
    voice_facts()                                # taken while the words are being recognised

    transcript = str(b.get("text") or "").strip()
    stt_info = {}
    stt_ms = 0.0

    try:
        if not transcript and b.get("audio_b64"):
            sess = voice.SESSIONS.transition(sid, "TRANSCRIBING", detail="transcribing", active_run_id=run_id)
            yield {"state": "TRANSCRIBING", "session": sess}
            audio, mime, ext = _decode_b64_audio(b)
            res = voice.transcribe_incremental(
                audio,
                partial=False,
                filename=f"audio.{ext}",
                content_type=mime,
                model=b.get("stt_model") or None,
                language=b.get("language") or None,
                engine=b.get("stt_engine") or "auto",
            )
            stt_info = res
            stt_ms = float(res.get("ms") or 0.0)
            if _cancelled():
                sess = _finish_interrupted("cancelled during STT")
                yield {"state": "INTERRUPTED", "interrupted": True, "session": sess, "done": True}
                return
            transcript = (res.get("text") or "").strip()
            yield {"transcript": transcript, "stt": res}
            if b.get("wake") and transcript:
                matched, rest = voice.match_wake_word(transcript)
                if not matched:
                    next_st = "LISTENING" if b.get("continuous") else "IDLE"
                    sess = voice.SESSIONS.transition(sid, next_st, detail="wake word not heard", active_run_id="")
                    yield {"wake_missed": True, "transcript": transcript, "state": next_st, "session": sess, "done": True}
                    return
                transcript = rest or transcript

        if not transcript:
            next_st = "LISTENING" if b.get("continuous") else "IDLE"
            sess = voice.SESSIONS.transition(sid, next_st, detail="empty input", active_run_id="")
            yield {"empty": True, "state": next_st, "session": sess, "done": True}
            return

        sess = voice.SESSIONS.transition(sid, "THINKING", detail=transcript[:80], active_run_id=run_id)
        yield {"state": "THINKING", "session": sess}

        history = [{"role": m.get("role"), "content": str(m.get("content") or "")[:700]}
                   for m in (b.get("history") or [])[-8:] if isinstance(m, dict)]      # the thread of the talk, not whole files
        proj_slug = str(b.get("project") or "") or None
        use_tools = bool(b.get("tools", True))
        speak_on = bool(b.get("speak", True))
        tts_engine = str(b.get("engine") or cfg.get("tts_provider") or cfg.get("tts_engine") or "auto")
        tts_voice = str(b.get("voice") or cfg.get("voice") or "")
        tts_speed = float(b["speed"]) if b.get("speed") is not None else float(cfg.get("speech_rate") or 1.0)
        chunk_chars = int(cfg.get("chunk_size") or 140)

        import agent
        offline = voice._voice_offline(cfg)
        allow_cloud = (not offline) and bool(cfg.get("cloud_fallback", True))
        ev_iter = None
        fast = voice_instant(transcript, perm_mode, use_tools)
        if fast and fast["intent"] == "barge_in":            # "stop", "never mind": nothing to answer
            next_st = "LISTENING" if b.get("continuous") else "IDLE"
            sess = voice.SESSIONS.transition(sid, next_st, detail="stopped", active_run_id="")
            yield {"empty": True, "state": next_st, "session": sess, "done": True}
            return
        if fast:
            ev_iter = iter([{"model": "local/instant"}, {"delta": fast["reply"]}] + ([{"end_voice": True}] if fast["intent"] == "end" else []))
        elif use_tools and allow_cloud and agent.tool_models():
            sys_txt = voice_brief(cfg, voice_facts(wait=0.25), plan=perm_mode == "plan", text=transcript)
            if proj_slug:
                try:
                    import memory_os
                    mem = memory_os.select_context(transcript, budget_chars=900, project=proj_slug).get("text") or ""
                    if mem:
                        sys_txt += f"\n\nRelevant workspace memory:\n{mem}"
                except Exception:
                    pass
            convo = [{"role": "system", "content": sys_txt}] + list(history) + [{"role": "user", "content": transcript}]
            tools = voice_tools(transcript, agent.PLAN_TOOLS if perm_mode == "plan" else None) + (PROJECT_TOOLS if proj_slug else ())
            ev_iter = _run_with_asks(
                convo[1:], tools, proj_slug, b.get("sites") or [],
                auto=(perm_mode == "auto"), mode=perm_mode, cancel_ev=cancel_ev, run_id=run_id,
                voice_mode=True, system=sys_txt,
            )
        else:
            def _fast_gen():
                for k, v in voice.stream_fast(
                    history, transcript, use_tools=use_tools, quick=True,
                    approve=lambda knd, a: voice._voice_approve(knd, a, perm_mode=perm_mode),
                    run_id=run_id, cancel_check=_cancelled, project=proj_slug, session_id=sid,
                ):
                    if k == "model":
                        yield {"model": v}
                    elif k == "delta":
                        yield {"delta": v}
                    elif k == "tool":
                        yield {"tool": v}
                    elif k == "tool_done":
                        yield {"tool_done": v}
                    elif k == "error":
                        yield {"error": v}
                yield {"done": True}
            ev_iter = _fast_gen()

        reply_parts = []
        tts_buf = ""
        seq_idx = 0
        pending_tts = []
        tts_exec = concurrent.futures.ThreadPoolExecutor(max_workers=1) if speak_on else None
        llm_first_ms = None
        ttfa_ms = None
        speaking_state_set = False
        used_model = ""
        # The model's events and finished speech meet in one queue, so a sentence is heard the moment it is ready: not when
        # the model says its next word, which can be a whole web search later.
        bus, SPOKEN, END = queue.Queue(), object(), object()

        def _feed():
            try:
                for item in ev_iter:
                    bus.put(item)
                    if _cancelled():
                        break
            except Exception as exc:
                bus.put({"error": str(exc)})
            finally:
                bus.put(END)

        def _schedule_sentence(sent):
            nonlocal seq_idx
            cleaned = voice.clean_for_speech(sent)
            if not cleaned or len(cleaned) < 2 or not tts_exec:
                return
            my_seq = seq_idx
            seq_idx += 1
            fut = tts_exec.submit(_voice_tts_chunk, cleaned, tts_engine, tts_voice, tts_speed, my_seq, epoch)
            pending_tts.append((my_seq, fut))
            fut.add_done_callback(lambda _f: bus.put(SPOKEN))

        def _drain_completed(wait_all=False):
            nonlocal ttfa_ms, speaking_state_set, sess
            while pending_tts:
                head_seq, head_fut = pending_tts[0]
                if not wait_all and not head_fut.done():
                    break
                if wait_all and not head_fut.done():
                    if _cancelled():
                        return "interrupted"
                    try:
                        head_fut.result(timeout=0.05)
                    except concurrent.futures.TimeoutError:
                        continue
                    except Exception:
                        pending_tts.pop(0)
                        continue
                pending_tts.pop(0)
                if _cancelled():
                    return "interrupted"
                try:
                    chunk = head_fut.result()
                except Exception as exc:
                    yield {"tts_warn": str(exc)}
                    continue
                if chunk:
                    if not speaking_state_set:
                        speaking_state_set = True
                        sess = voice.SESSIONS.transition(sid, "SPEAKING", detail=chunk["text"][:60], active_run_id=run_id)
                        yield {"state": "SPEAKING", "session": sess}
                    if ttfa_ms is None:
                        ttfa_ms = round((time.monotonic() - t_turn0) * 1000, 1)
                    yield {"tts_chunk": chunk}
            return None

        try:
            threading.Thread(target=_feed, name="voice-turn", daemon=True).start()
            while True:
                try:
                    ev = bus.get(timeout=0.25)
                except queue.Empty:
                    ev = SPOKEN
                if _cancelled():
                    cancel_ev.set()
                    break
                if ev is END:
                    break
                if ev is SPOKEN and speak_on:
                    for out_ev in _drain_completed(wait_all=False):
                        yield out_ev
                if not isinstance(ev, dict):
                    continue
                if "model" in ev:
                    used_model = str(ev["model"])
                    yield ev
                elif "delta" in ev:
                    piece = str(ev["delta"] or "")
                    if piece:
                        if llm_first_ms is None:
                            llm_first_ms = round((time.monotonic() - t_turn0) * 1000, 1)
                        reply_parts.append(piece)
                        yield {"delta": piece}
                        if speak_on:
                            tts_buf += piece
                            # the first words go out at the first comma; after that, whole clauses sound better
                            split = ({} if fast else {"max_chars": 24, "min_clause": 10} if seq_idx == 0 else
                                     {"max_chars": min(chunk_chars, 70), "min_clause": 24} if seq_idx == 1 else {"max_chars": chunk_chars})
                            sents, tts_buf = voice.split_sentences(tts_buf, keep_remainder=True, **split)
                            for s in sents:
                                _schedule_sentence(s)
                            for out_ev in _drain_completed(wait_all=False):
                                yield out_ev
                elif "error" in ev:
                    yield ev
                elif "done" in ev:
                    continue
                else:
                    yield ev
                    wait_words = VOICE_WAIT.get(str((ev.get("tool") or {}).get("name") or "")) if "tool" in ev else None
                    if wait_words and speak_on and seq_idx == 0 and not tts_buf.strip():
                        _schedule_sentence(secrets.choice(wait_words))
                    if speak_on:
                        for out_ev in _drain_completed(wait_all=False):
                            yield out_ev

            if _cancelled():
                if tts_exec:
                    for _s, f in pending_tts:
                        f.cancel()
                sess = _finish_interrupted("barge-in")
                yield {"state": "INTERRUPTED", "interrupted": True, "session": sess, "done": True}
                return

            if speak_on and tts_buf.strip():
                _schedule_sentence(tts_buf.strip())
                tts_buf = ""

            if tts_exec:
                for out_ev in _drain_completed(wait_all=True):
                    if _cancelled():
                        sess = _finish_interrupted("barge-in during TTS")
                        yield {"state": "INTERRUPTED", "interrupted": True, "session": sess, "done": True}
                        return
                    yield out_ev

        finally:
            cancel_ev.set()
            if tts_exec:
                tts_exec.shutdown(wait=False)
            security.clear_cancel(run_id)

        full_reply = "".join(reply_parts).strip()
        total_ms = round((time.monotonic() - t_turn0) * 1000, 1)
        next_st = "LISTENING" if b.get("continuous") else "IDLE"
        cur_after = voice.SESSIONS.get_session(sid)
        if not cur_after or cur_after.get("active_run_id") in ("", run_id):
            sess = voice.SESSIONS.transition(sid, next_st, detail="turn complete", active_run_id="")
        else:
            sess = cur_after
        try:
            hud.record_trace("voice_turn", ok=bool(full_reply), ms=total_ms, detail=used_model)
        except Exception:
            pass
        yield {
            "metrics": {
                "stt_ms": round(stt_ms, 1),
                "stt_engine": stt_info.get("engine") or ("text" if not b.get("audio_b64") else ""),
                "stt_model": stt_info.get("model") or "",
                "stt_device": stt_info.get("device") or "",
                "llm_first_ms": llm_first_ms,
                "ttfa_ms": ttfa_ms,
                "total_ms": total_ms,
                "tts_chunks": seq_idx,
                "vram": providers.gpu_stats() if hasattr(providers, "gpu_stats") else None,
            },
            "state": next_st,
            "session": sess,
            "done": True,
            "reply": full_reply,
            "transcript": transcript,
        }
    except Exception as e:
        try:
            cur_err = voice.SESSIONS.get_session(sid)
            if not cur_err or cur_err.get("active_run_id") in ("", run_id):
                sess = voice.SESSIONS.transition(sid, "ERROR", detail=str(e)[:80], error=str(e), active_run_id="")
        except Exception:
            pass
        yield {"error": str(e), "state": "ERROR", "session": sess, "done": True}


def voice_turn(body):
    """Process one synchronous voice turn (text or audio_b64) -> AGX agent/LLM -> optional TTS audio."""
    import base64, hud, voice
    text = (body.get("text") or "").strip()
    transcript = text
    try:
        if not text and body.get("audio_b64"):
            hud.set_voice_state("listening")
            audio, mime, ext = _decode_b64_audio(body)
            transcript = voice.transcribe(audio, filename=f"audio.{ext}", content_type=mime)
        if not transcript:
            hud.set_voice_state("idle")
            return {"ok": False, "msg": "empty speech input"}
        hud.set_voice_state("thinking", detail=transcript[:60])
        history = body.get("history") or []
        reply, prov, model = voice.ask_fast(history, transcript, use_tools=bool(body.get("tools", True)))
        out = {"ok": True, "transcript": transcript, "text": reply, "provider": prov, "model": model}
        if body.get("speak", True) and reply:
            hud.set_voice_state("speaking", detail=reply[:60])
            speed = float(body["speed"]) if body.get("speed") is not None else None
            data, ctype, _ext = voice.synthesize(reply, engine=body.get("engine") or "auto",
                                                 voice=body.get("voice") or "", speed=speed)
            if data:
                out["audio_b64"] = base64.b64encode(data).decode()
                out["mime"] = ctype
        hud.set_voice_state("idle")
        out["hud"] = hud.get_voice_state()
        return out
    except Exception as e:
        hud.set_voice_state("error", detail=str(e)[:80])
        return {"ok": False, "msg": str(e)}


def hud_state(_body):
    import hud
    return hud.snapshot()


def mcp_catalog(body):
    import mcpclient
    return {"ok": True, "catalog": mcpclient.catalog(body.get("cwd") or None), "installed": mcpclient.load()}


def mcp_install(body):
    import mcpclient
    preset = str(body.get("id") or body.get("preset") or "").strip().lower()
    if preset:
        try:
            spec = mcpclient.install_preset(preset, cwd=body.get("cwd") or None, env=body.get("env"))
            return {"ok": True, "id": preset, "spec": spec, "catalog": mcpclient.catalog(body.get("cwd") or None)}
        except mcpclient.MCPError as e:
            return {"ok": False, "msg": str(e)}
    name = str(body.get("name") or "").strip().lower()
    cmd = str(body.get("command") or "").strip()
    args = body.get("args") or []
    if isinstance(args, str):
        args = [a for a in args.split() if a]
    try:
        spec = mcpclient.add(name, cmd, args, env=body.get("env"), trust=bool(body.get("trust")))
        return {"ok": True, "id": name, "spec": spec, "catalog": mcpclient.catalog(body.get("cwd") or None)}
    except mcpclient.MCPError as e:
        return {"ok": False, "msg": str(e)}


def mcp_remove(body):
    import mcpclient
    name = str(body.get("name") or body.get("id") or "").strip().lower()
    ok = mcpclient.remove(name)
    return {"ok": ok, "msg": "" if ok else "no such MCP server", "catalog": mcpclient.catalog()}


def project_index(body):
    import knowledge
    slug = str(body.get("slug") or "")
    if not slug:
        return {"ok": False, "msg": "missing project slug"}
    return knowledge.index_files(project=slug, force=bool(body.get("force")))


def project_search(body):
    import knowledge
    slug = str(body.get("slug") or "") or None
    return knowledge.search(str(body.get("query") or ""), project=slug, top_k=int(body.get("top_k") or 6))


def routine_templates(_body):
    return {"ok": True, "templates": _routines().templates()}


def trends_watch(body):
    import trends
    return trends.watch(keywords=body.get("keywords") or (), sources=body.get("sources"),
                        feeds=body.get("feeds") or (), exclude=body.get("exclude") or (),
                        limit=int(body.get("limit") or 12))


def crew_status(_body):
    import crews
    return {"ok": True, **crews.crew_status()}


def goal_run(body):
    import crews
    proj = str(body.get("project") or "") or None
    return crews.run_goal(str(body.get("goal") or ""), project=proj,
                          max_phases=int(body.get("max_phases") or 3))


def os_overview(body):
    import agentsys
    import mcpclient
    import memory_os
    import proactive
    import providers
    import security
    import supervisor
    import voice
    import workflows
    import workspaces_os
    pers = workspaces_os.personal_overview()
    return {
        "ok": True,
        "agents": agentsys.list_agents(),
        "agent_history": agentsys.agent_history(limit=25),
        "messages": agentsys.read_messages(limit=30),
        "findings": agentsys.list_findings(limit=25),
        "runs": supervisor.list_runs(limit=20),
        "events": security.recent_os_events(limit=60),
        "templates": workflows.list_templates(),
        "workflows": workflows.list_workflows(),
        "workflow_history": workflows.workflow_history(limit=20),
        "memories": memory_os.list_memories(limit=40),
        "task_contexts": memory_os.list_task_contexts(limit=10),
        "proactive": proactive.scan(personal_tasks=pers.get("tasks")),
        "proactive_config": proactive.config(),
        "providers": providers.profiles(),
        "provider_health": providers.provider_health(),
        "usage": providers.usage_summary(),
        "custom_providers": providers.custom_providers(),
        "provider_presets": providers.presets(),
        "mcp": mcpclient.inspect_servers(probe=bool(body.get("probe_mcp"))),
        "audit": security.audit_log(limit=40),
        "voice": voice.voice_config(),
        "voices": voice.available_voices(),
        "workspaces": {
            "dev": workspaces_os.dev_overview(path=body.get("path"), project=body.get("project")),
            "research": workspaces_os.research_notes("list"),
            "cyber": workspaces_os.cyber_challenges("list"),
            "system": workspaces_os.system_overview(),
            "personal": pers,
        },
    }


def _os_approve(auto):
    """Build an unattended Command Center approval callback without bypassing step gates or sensitive ops."""
    import agent
    import security
    if not auto:
        return lambda tool, a: False

    def _approve(tool, a):
        t = str(tool or "").strip()
        args = a or {}
        if t.startswith("step:"):
            return False  # Explicit human approval (op=approve) required for gated steps
        if t == "computer":
            return not security.is_sensitive_computer_action(args.get("action", ""))
        if t == "run_command":
            cmd = args.get("command", "")
            return (not agent.is_dangerous_command(cmd)) and agent.is_safe_command(cmd)
        if t in ("write_file", "edit_file", "make_dir"):
            return True
        if t in ("run_code", "browser", "mcp", "mcp_install") or t.startswith("mcp__"):
            return False
        return t not in security.SENSITIVE_TOOLS

    return _approve


def os_supervisor(body):
    import supervisor
    op = str(body.get("op") or "plan").lower()
    goal = str(body.get("goal") or "").strip()
    proj = str(body.get("project") or "") or None
    rid = str(body.get("run_id") or "")
    if op == "runs":
        return {"ok": True, "runs": supervisor.list_runs(limit=int(body.get("limit") or 20))}
    if op in ("checkpoint", "inspect"):
        return {"ok": True, "run": supervisor.load_checkpoint(rid)}
    if op == "approve":
        ap = supervisor.approve_step(rid, step_id=body.get("step_id"), approve_all=bool(body.get("approve_all")))
        if ap.get("ok") and body.get("resume"):
            approve = _os_approve(bool(body.get("auto")))
            return supervisor.resume_run(rid, approve=approve, project=proj)
        return ap
    if op == "cancel":
        return supervisor.cancel_run(rid, reason=str(body.get("reason") or "cancelled from Command Center"))
    if op == "pause":
        return supervisor.pause_run(rid)
    if op == "recover":
        rec = supervisor.recover_interrupted_runs(stale_after_s=float(body.get("stale_after_s") or 15.0))
        return {"ok": True, "recovered": rec}
    if not goal and op != "resume":
        return {"ok": False, "msg": "goal is required"}
    if op == "plan":
        return {"ok": True, "plan": supervisor.build_plan(goal, project=proj, offline=body.get("offline"))}
    approve = _os_approve(bool(body.get("auto")))
    if op == "resume":
        return supervisor.resume_run(rid, approve=approve, project=proj, approve_pending=bool(body.get("approve_pending")),
                                     restart=bool(body.get("restart")))
    return supervisor.supervise(goal, project=proj, approve=approve, execute=True, offline=body.get("offline"))


def os_agents(body):
    import agentsys
    import providers
    op = str(body.get("op") or "list").lower()
    if op == "create":
        return agentsys.create_agent(
            body.get("id", ""), base_template=body.get("base", "research"),
            title=body.get("title", ""), description=body.get("description", ""),
            tools=body.get("tools"), allow_write=body.get("allow_write"), allow_exec=body.get("allow_exec"),
            profile=body.get("profile", ""),
        )
    if op == "delete":
        return agentsys.delete_agent(str(body.get("id") or ""))
    if op == "set_model":
        return providers.set_agent_model(body.get("id", ""), body.get("provider", ""), body.get("model", ""), body.get("profile", ""))
    if op == "history":
        return {"ok": True, "history": agentsys.agent_history(agent_id=body.get("id"), run_id=body.get("run_id"), limit=int(body.get("limit") or 50))}
    if op == "findings":
        return {"ok": True, "findings": agentsys.list_findings(run_id=body.get("run_id"), topic=body.get("topic"))}
    return {"ok": True, "agents": agentsys.list_agents(), "messages": agentsys.read_messages(limit=30), "history": agentsys.agent_history(limit=25)}


def os_workflows(body):
    import workflows
    op = str(body.get("op") or "list").lower()
    if op == "nl":
        return {"ok": True, "workflow": workflows.plan_from_nl(str(body.get("description") or ""), project=body.get("project"))}
    if op == "save":
        return {"ok": True, "workflow": workflows.save_workflow(body.get("workflow") or body)}
    if op == "inspect":
        return workflows.inspect_workflow(body.get("workflow") or str(body.get("id") or ""))
    if op == "approve":
        return workflows.approve_workflow(str(body.get("id") or ""))
    if op == "revert":
        return workflows.revert_workflow(str(body.get("id") or ""), int(body.get("version") or 1))
    if op == "schedule":
        return workflows.schedule_workflow(
            str(body.get("id") or ""), schedule_text=str(body.get("schedule") or "hourly"),
            goal=str(body.get("goal") or ""), project=body.get("project"),
        )
    if op == "history":
        return {"ok": True, "history": workflows.workflow_history(wid=body.get("id"), limit=int(body.get("limit") or 30))}
    if op == "delete":
        return workflows.delete_workflow(str(body.get("id") or ""))
    if op == "run":
        approve = _os_approve(bool(body.get("auto")))
        return workflows.run_workflow(
            body.get("workflow") or str(body.get("id") or ""),
            goal=str(body.get("goal") or ""), approve=approve,
            project=body.get("project") or None, run_id=body.get("run_id"),
            pause_after=body.get("pause_after"),
            require_approval=bool(body.get("require_approval")),
        )
    return {"ok": True, "templates": workflows.list_templates(), "workflows": workflows.list_workflows(), "history": workflows.workflow_history(limit=20)}


def os_workspace(body):
    import workspaces_os
    ws = str(body.get("workspace") or "system").lower()
    op = str(body.get("op") or "overview").lower()
    if ws == "dev":
        if op == "tests":
            return workspaces_os.dev_run_tests(path=body.get("path"), project=body.get("project"), approved=bool(body.get("approved")))
        return workspaces_os.dev_overview(path=body.get("path"), project=body.get("project"))
    if ws == "research":
        if op == "fetch":
            return workspaces_os.research_fetch_source(str(body.get("url") or ""))
        if op == "report":
            return workspaces_os.research_generate_report(str(body.get("title") or "AGX Research"), body.get("items") or [])
        return workspaces_os.research_notes(op, title=body.get("title", ""), url=body.get("url", ""),
                                            summary=body.get("summary", ""), tags=body.get("tags"), note_id=body.get("id", ""))
    if ws == "cyber":
        if op == "hash":
            return workspaces_os.cyber_hash(body.get("value", ""), is_file=bool(body.get("is_file")))
        if op == "encode":
            return workspaces_os.cyber_encode(body.get("text", ""), op=body.get("cipher", "b64d"))
        if op == "inspect":
            return workspaces_os.cyber_inspect_artifact(body.get("path", ""))
        if op == "logs":
            return workspaces_os.cyber_analyze_logs(body.get("text", ""))
        return workspaces_os.cyber_challenges(op, cid=body.get("id", ""), name=body.get("name", ""),
                                              category=body.get("category", "misc"), status=body.get("status", "open"), notes=body.get("notes", ""))
    if ws == "personal":
        if op in ("add_task", "toggle_task", "delete_task"):
            return workspaces_os.personal_task(op.replace("_task", ""), title=body.get("title", ""),
                                               due_at=body.get("due_at"), task_id=body.get("id", ""))
        if op in ("add_note", "delete_note"):
            return workspaces_os.personal_note(op.replace("_note", ""), text=body.get("text", ""), note_id=body.get("id", ""))
        return workspaces_os.personal_overview()
    return workspaces_os.system_overview()


def os_memory(body):
    import memory_os
    op = str(body.get("op") or "list").lower()
    if op == "add":
        return memory_os.add_memory(body.get("content", ""), scope=body.get("scope", "note"),
                                    subject=body.get("subject", ""), tags=body.get("tags"), pinned=bool(body.get("pinned")),
                                    resolve_conflicts=bool(body.get("resolve_conflicts", True)))
    if op == "edit":
        return memory_os.edit_memory(body.get("id"), content=body.get("content"), scope=body.get("scope"),
                                     subject=body.get("subject"), tags=body.get("tags"), pinned=body.get("pinned"))
    if op == "delete":
        return memory_os.delete_memory(body.get("id"))
    if op == "search":
        return {"ok": True, "items": memory_os.search_memory(body.get("query", ""), scope=body.get("scope"), subject=body.get("subject"), limit=int(body.get("limit") or 20))}
    if op == "import":
        return memory_os.import_file(body.get("path", ""), scope=str(body.get("scope") or "note"))
    if op == "summarize":
        return memory_os.summarize_memories(scope=body.get("scope"), subject=body.get("subject"))
    if op == "sync_project":
        return memory_os.sync_project_context(str(body.get("project") or "agent-team"), root=body.get("root"))
    if op == "resume_context":
        return memory_os.resume_task_context(session_id=body.get("session_id"), project=body.get("project"))
    if op == "contexts":
        return {"ok": True, "contexts": memory_os.list_task_contexts(project=body.get("project"))}
    return {"ok": True, "items": memory_os.list_memories(scope=body.get("scope"), subject=body.get("subject"),
                                                        include_superseded=bool(body.get("include_superseded")), limit=int(body.get("limit") or 50))}


def os_proactive(body):
    import proactive
    import workspaces_os
    op = str(body.get("op") or "scan").lower()
    if op == "config":
        return {"ok": True, "config": proactive.set_config(body.get("config") or body)}
    if op == "dismiss":
        return proactive.dismiss(body.get("id", ""))
    pers = workspaces_os._load_personal()
    return proactive.scan(personal_tasks=pers.get("tasks"))


def os_bundle(body):
    """ws_os_bundle: export your skills and MCP setup; preview and apply an imported bundle."""
    from agx_env.core import bundle
    op = str(body.get("op") or "export")
    try:
        if op == "export":
            return {"ok": True, "bundle": bundle.export_bundle()}
        if op == "preview":
            return {"ok": True, **bundle.preview(body.get("bundle"))}
        if op == "apply":
            return bundle.apply(body.get("bundle"), replace=bool(body.get("replace")))
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": False, "error": "unknown operation"}


def os_providers(body):
    import providers
    op = str(body.get("op") or "status").lower()
    if op == "offline":
        return providers.set_offline(bool(body.get("on")))
    if op == "add_custom":
        return providers.add_custom_provider(
            body.get("id", ""), body.get("label", ""), body.get("url", ""),
            env_name=body.get("env", ""), api_key=body.get("api_key", ""),
            models_list=body.get("models") or [], local=bool(body.get("local")),
        )
    if op == "presets":
        return {"ok": True, "presets": providers.presets()}
    if op == "add_preset":
        return providers.add_preset(body.get("id", ""), api_key=str(body.get("api_key") or ""))
    if op == "remove_custom":
        return providers.remove_custom_provider(str(body.get("id") or ""))
    if op == "test":
        return providers.test_connection(str(body.get("id") or ""))
    if op == "health":
        return {"ok": True, "health": providers.provider_health()}
    return {"ok": True, "profiles": providers.profiles(), "health": providers.provider_health(),
            "usage": providers.usage_summary(), "custom": providers.custom_providers()}


def os_mcp(body):
    import mcpclient
    op = str(body.get("op") or "inspect").lower()
    if op == "toggle":
        return mcpclient.set_enabled(str(body.get("name") or ""), bool(body.get("enabled", True)))
    return mcpclient.inspect_servers(probe=bool(body.get("probe")))


def os_voice(body):
    import voice
    op = str(body.get("op") or "config").lower()
    if op == "set":
        return {"ok": True, "config": voice.set_voice_config(body)}
    if op == "execute":
        return voice.voice_execute(str(body.get("text") or ""), project=body.get("project"), session_id=body.get("session_id"))
    if op == "health":
        return _voice_health_payload()
    if op == "models":
        return {"ok": True, **voice.model_status()}
    if op == "warmup":
        return {"ok": True, **voice.warmup_models()}
    if op == "unload":
        return {"ok": True, **voice.unload_models()}
    if op == "session":
        return voice_session(body)
    return {"ok": True, "config": voice.voice_config(), "voices": voice.available_voices(),
            "status": voice.status(), "models": voice.model_status()}


def os_audit(body):
    import security
    return {"ok": True, "entries": security.audit_log(limit=int(body.get("limit") or 60), event_filter=str(body.get("filter") or ""))}


ACTIONS = {"ws_state": lambda b: state(), "ws_chat": chat, "ws_key_save": save_key, "ws_name": save_name,
           "chat_list": chat_list, "chat_get": chat_get, "chat_save": chat_save, "chat_delete": chat_delete,
           "chat_search": chat_search,
           "run_code": run_code, "assistant": assistant_state, "memory_edit": memory_edit,
           "ws_key_test": test_key, "ws_image": make_image, "ws_gallery": gallery,
           "ws_image_delete": delete_image,
           "ws_steer": steer, "ws_rewind": rewind, "ws_projects": projects_list, "ws_project": project_get, "ws_project_save": project_save,
           "ws_project_note": project_note, "ws_project_delete": project_delete, "ws_project_file": project_file,
           "ws_project_index": project_index, "ws_project_search": project_search,
           "ws_routines": routines_list, "ws_routine_parse": routine_parse, "ws_routine_save": routine_save,
           "ws_routine_toggle": routine_toggle, "ws_routine_delete": routine_delete, "ws_routine_run": routine_run,
           "ws_workers_repos": workers_repos, "ws_workers_list": workers_list, "ws_workers_start": workers_start,
           "ws_workers_diff": workers_diff, "ws_workers_keep": workers_keep, "ws_workers_remove": workers_remove,
           "ws_workers_stop": workers_stop, "ws_workers_agents": workers_agents,
           "ws_routine_reports": routine_reports, "ws_routine_templates": routine_templates, "ws_answer": answer,
           "ws_phone": phone_state, "ws_phone_do": phone_do,
           "ws_computer": computer_state, "ws_computer_do": computer_do,
           "ws_space": space_state, "ws_space_clean": space_clean, "ws_wall": wall_state,
           "ws_pdf_text": pdf_text, "ws_file_analyze": file_analyze, "ws_weather": weather,
           "ws_voice_status": voice_status, "ws_voice_health": voice_health, "ws_voice_models": voice_models,
           "ws_voice_stt": voice_stt, "ws_voice_tts": voice_tts, "ws_voice_barge": voice_barge,
           "ws_voice_turn": voice_turn, "ws_voice_session": voice_session, "ws_voice_config_set": voice_config_set,
           "ws_voice_warmup": voice_warmup, "ws_voice_unload": voice_unload, "ws_hud_state": hud_state,
           "ws_mcp_catalog": mcp_catalog, "ws_mcp_install": mcp_install, "ws_mcp_remove": mcp_remove,
           "ws_trends": trends_watch, "ws_crew_status": crew_status, "ws_goal": goal_run,
           "ws_os_overview": os_overview, "ws_os_supervisor": os_supervisor, "ws_os_agents": os_agents,
           "ws_os_workflows": os_workflows, "ws_os_workspace": os_workspace, "ws_os_memory": os_memory, "ws_os_bundle": os_bundle,
           "ws_os_proactive": os_proactive, "ws_os_providers": os_providers, "ws_os_mcp": os_mcp,
           "ws_os_voice": os_voice, "ws_os_audit": os_audit}

