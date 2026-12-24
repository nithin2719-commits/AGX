#!/usr/bin/env python3
"""Image generation for AGX: one call, the best free engine that answers.

Engines, tried in this order by "auto" (quality first):
  flux2-dev     FLUX.2 dev, the big 32B model (Black Forest Labs' Space), ~30 s
  qwen-image    Qwen-Image 2512, a big 20B model (Qwen's Space), ~45 s, best with words
  z-image       Z-Image Turbo (Tongyi's Space), ~10 s, sharp
  flux-fast     FLUX.2 klein 4B on NVIDIA NIM, 2-5 s, needs NVIDIA_API_KEY
  hf-flux       FLUX.1 schnell on Black Forest Labs' Hugging Face Space, ~6 s
  sd-turbo      Stable Diffusion 3.5 Large Turbo (Stability's Space), ~7 s
  krea          FLUX.1 Krea dev (Space), ~25 s, natural photographic look
  sd35          Stable Diffusion 3.5 Large (Space), ~25 s, good with text
  hidream       HiDream I1 dev (Space), ~50 s, very detailed
  pollinations  Pollinations, no key at all, a few seconds, lower detail
Every Space engine is free and keyless, on Hugging Face's daily ZeroGPU quota.
"quick" tries the fast ones first (a chat is waiting). An engine that is slow does
not hold things up: the next one starts beside it, and the first picture counts.

Every image is saved in state/images with a JSON sidecar, so the web gallery,
the agx terminal client and the API all see the same pictures.

remix() edits the picture itself with FLUX.1 Kontext dev (Black Forest Labs'
Space): the picture goes in with the change in words and the edited picture
comes back. If that Space is out of quota, a vision model describes the
picture with the change applied and an engine draws that instead.

Commands
  images.py engines                    which engines are ready
  images.py make "prompt" [aspect]     draw one, print where it was saved
  images.py list                       the newest images
"""
import base64, json, os, queue, random, re, sys, threading, time, urllib.error, urllib.parse, urllib.request

import providers
from providers import ProviderError

DIR = os.path.join(providers.STATE, "images")
NAME_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\.(png|jpg|webp)$")
NV_GENAI = "https://ai.api.nvidia.com/v1/genai/"

# Width x height per aspect. FLUX.2 klein refuses more than 1,062,400 pixels,
# so every size stays under that and on a multiple of 64.
ASPECTS = {
    "1:1": (1024, 1024), "16:9": (1344, 768), "9:16": (768, 1344),
    "4:3": (1152, 896), "3:4": (896, 1152), "3:2": (1216, 832), "2:3": (832, 1216),
}

ENGINES = {
    "flux-fast": {"label": "FLUX.2 klein", "note": "fast, 2-5 s", "provider": "nvidia",
                  "model": "black-forest-labs/flux.2-klein-4b"},
    "pollinations": {"label": "Pollinations", "note": "no key, lower detail",
                     "provider": "pollinations", "model": "default"},
    # Hugging Face's own inference API retired FLUX.1 schnell (410) and bills
    # the rest from a small monthly credit; the official Space does not.
    "hf-flux": {"label": "FLUX.1 schnell", "note": "Hugging Face Space, ~6 s", "provider": "hf-space",
                "model": "https://black-forest-labs-flux-1-schnell.hf.space"},
    # More free Spaces (Gradio API, ZeroGPU). "args" builds the call's inputs.
    "sd-turbo": {"label": "SD 3.5 Turbo", "note": "fast, ~7 s", "provider": "hf-space",
                 "model": "https://stabilityai-stable-diffusion-3-5-large-turbo.hf.space",
                 "args": lambda p, w, h, seed: [p, "", seed, False, w, h, 0.0, 4]},
    "krea": {"label": "FLUX.1 Krea", "note": "photographic look, ~25 s", "provider": "hf-space",
             "model": "https://black-forest-labs-flux-1-krea-dev.hf.space",
             "args": lambda p, w, h, seed: [p, seed, False, w, h, 4.5, 28]},
    "sd35": {"label": "SD 3.5 Large", "note": "good with text, ~25 s", "provider": "hf-space",
             "model": "https://stabilityai-stable-diffusion-3-5-large.hf.space",
             "args": lambda p, w, h, seed: [p, "", seed, False, w, h, 4.5, 30]},
    "hidream": {"label": "HiDream I1", "note": "very detailed, ~50 s", "provider": "hf-space",
                "model": "https://hidream-ai-hidream-i1-dev.hf.space", "fn": "generate_with_status",
                "args": lambda p, w, h, seed: [p, nearest_aspect(w, h, ("1:1", "3:4", "4:3", "9:16", "16:9")), seed]},
    # The newest open models, on their makers' own free Spaces.
    "z-image": {"label": "Z-Image Turbo", "note": "sharp and quick, ~10 s", "provider": "hf-space",
                "model": "https://tongyi-mai-z-image-turbo.hf.space", "fn": "generate",
                "args": lambda p, w, h, seed: [p, _zsize(w, h), seed, 8, 3.0, False, []]},
    "flux2-dev": {"label": "FLUX.2 dev", "note": "big 32B model, the most detail, ~40 s", "provider": "hf-space",
                  "model": "https://black-forest-labs-flux-2-dev.hf.space",
                  "args": lambda p, w, h, seed: [p, [], seed, False, *_fit(w, h), 28, 4.0, False]},
    "qwen-image": {"label": "Qwen-Image", "note": "big 20B model, best with words in the picture, ~45 s",
                   "provider": "hf-space", "model": "https://qwen-qwen-image-2512.hf.space",
                   "args": lambda p, w, h, seed: [p, seed, False, nearest_aspect(w, h, ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3")),
                                                  4.0, 40, False]},
}
# Quality first: the two strongest free models, then the quick ones as fallbacks
# (each Space runs on the same daily ZeroGPU quota, so a busy day falls through).
AUTO = ["flux2-dev", "qwen-image", "z-image", "flux-fast", "hf-flux", "sd-turbo", "krea", "sd35",
        "hidream", "pollinations"]
# A chat is waiting: the quick ones first.
QUICK = ["flux-fast", "z-image", "hf-flux", "sd-turbo", "pollinations", "krea", "sd35", "flux2-dev", "qwen-image", "hidream"]
# (seconds before the next engine starts beside a slow one, seconds until giving up)
PATIENCE = {"quick": (12, 90), "auto": (45, 240), "named": (100, 240)}
RETIRED = {"flux-dev": "flux2-dev"}              # NVIDIA switched FLUX.1 dev off on 6 December 2026
KONTEXT = "https://black-forest-labs-flux-1-kontext-dev.hf.space"     # real edits for remix()


class ImageError(Exception):
    pass


# ------------------------------------------------------------------ engines
def ready(engine):
    prov = ENGINES[engine]["provider"]
    if prov in ("pollinations", "hf-space"):     # no key needed
        return True
    return bool(providers.key_for(prov))


def resting(engine):
    return providers.resting("img", engine)


def engines():
    """Every engine with whether it can draw now, for the UI and the CLI."""
    order = AUTO + [k for k in ENGINES if k not in AUTO]     # in the order "auto" tries them
    return [{"id": k, "label": ENGINES[k]["label"], "note": ENGINES[k]["note"], "provider": ENGINES[k]["provider"],
             "ready": ready(k), "resting": resting(k)} for k in order]


def _sniff(raw):
    if raw.startswith(b"\x89PNG"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return ""


def _dims(raw):
    """(width, height) of a PNG, JPEG or WebP without an imaging library."""
    if raw.startswith(b"\x89PNG") and len(raw) > 24:
        return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and len(raw) >= 30:
        kind = raw[12:16]
        if kind == b"VP8X":
            return 1 + int.from_bytes(raw[24:27], "little"), 1 + int.from_bytes(raw[27:30], "little")
        if kind == b"VP8 ":
            return int.from_bytes(raw[26:28], "little") & 0x3FFF, int.from_bytes(raw[28:30], "little") & 0x3FFF
        if kind == b"VP8L":
            b = raw[21:25]
            return (1 + (((b[1] & 0x3F) << 8) | b[0]),
                    1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6)))
    if raw.startswith(b"\xff\xd8"):
        i = 2
        while i + 9 < len(raw):
            if raw[i] != 0xFF:
                i += 1
                continue
            mark = raw[i + 1]
            if mark in (0xC0, 0xC1, 0xC2):
                return int.from_bytes(raw[i + 7:i + 9], "big"), int.from_bytes(raw[i + 5:i + 7], "big")
            i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    return 0, 0


def _guard_offline(url):
    from agx_env.core.net import offline_block_reason
    why = offline_block_reason(url)
    if why:
        raise ProviderError(why)


def _open(req, timeout):
    _guard_offline(req.full_url if hasattr(req, "full_url") else str(req))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise ProviderError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}")
    except Exception as e:
        raise ProviderError(f"unreachable: {e}")


def _nvidia(model, prompt, w, h, seed):
    body = {"prompt": prompt, "width": w, "height": h, "seed": seed}
    while True:
        req = urllib.request.Request(NV_GENAI + model, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "AGX/1.0",
            "Authorization": f"Bearer {providers.key_for('nvidia')}"})
        try:
            raw, _ = _open(req, 60)
            break
        except ProviderError as e:                   # which fields it takes changes without notice (the seed, once)
            extra = re.search(r'"extra_forbidden","loc":\["body","(\w+)"\]', str(e))
            if not extra or extra[1] == "prompt" or body.pop(extra[1], None) is None:
                raise
    try:
        art = (json.loads(raw).get("artifacts") or [{}])[0]
    except ValueError:
        raise ProviderError("NVIDIA sent something that is not JSON")
    if art.get("finishReason") not in (None, "SUCCESS"):
        raise ProviderError(f"refused: {art.get('finishReason')}")
    return base64.b64decode(art.get("base64") or "")


def _pollinations(prompt, w, h, seed):
    q = urllib.parse.urlencode({"width": w, "height": h, "seed": seed, "nologo": "true"})
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:1500], safe="") + "?" + q
    raw, ctype = _open(urllib.request.Request(url, headers={"User-Agent": "AGX/1.0"}), 120)
    if not ctype.startswith("image/"):
        raise ProviderError(f"Pollinations sent {ctype or 'no image'}")
    return raw


def _hf_headers(json_body=True):
    headers = {"User-Agent": "AGX/1.0"}
    if json_body:
        headers["Content-Type"] = "application/json"
    if providers.key_for("huggingface"):
        headers["Authorization"] = f"Bearer {providers.key_for('huggingface')}"
    return headers


def _hf_upload(space, raw):
    """Put a picture on a Space (multipart upload); its server path comes back,
    as the Gradio FileData an image input takes."""
    boundary = os.urandom(12).hex()
    ext = {"png": ".png", "webp": ".webp"}.get(_sniff(raw), ".jpg")
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"in{ext}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode() + raw + f"\r\n--{boundary}--\r\n".encode()
    headers = dict(_hf_headers(False), **{"Content-Type": f"multipart/form-data; boundary={boundary}"})
    out, _ = _open(urllib.request.Request(space + "/gradio_api/upload", data=body, headers=headers), 90)
    try:
        return {"path": json.loads(out)[0], "meta": {"_type": "gradio.FileData"}}
    except (ValueError, IndexError, TypeError):
        raise ProviderError("the Space did not take the picture")


def _hf_space(space, prompt, w, h, seed, args=None, fn="infer", data=None):
    """A Hugging Face Space through its Gradio API: queue the job, read its
    event stream until it completes, then fetch the file it wrote. A Hugging
    Face token counts the run against your own ZeroGPU quota. `args` builds
    the inputs (FLUX.1 schnell's when not given); `data` passes them as is."""
    headers = _hf_headers()
    seed = int(seed) % 2**31
    if data is None:
        data = args(prompt[:1500], w, h, seed) if args else [prompt[:1500], seed, False, w, h, 4]
    raw, _ = _open(urllib.request.Request(f"{space}/gradio_api/call/{fn}",
                                          data=json.dumps({"data": data}).encode(), headers=headers), 60)
    try:
        event_id = json.loads(raw)["event_id"]
    except (ValueError, KeyError):
        raise ProviderError("the Space did not queue the job")
    url, event = "", ""
    _guard_offline(f"{space}/gradio_api/call/{fn}/{event_id}")
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"{space}/gradio_api/call/{fn}/{event_id}", headers=headers), timeout=240) as r:
            for line in r:
                line = line.decode("utf-8", "replace").strip()
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:") and event in ("complete", "error"):
                    got = line[5:].strip()
                    if event == "error":            # usually the daily GPU quota
                        raise ProviderError(f"HTTP 429: the Space refused: {got[:160]}")
                    try:
                        first = json.loads(got)[0]
                        if isinstance(first, list):     # a gallery: its first picture
                            first = (first[0].get("image") or first[0]) if first and isinstance(first[0], dict) else {}
                        url = first["url"] if isinstance(first, dict) else ""
                    except (ValueError, KeyError, IndexError, TypeError):
                        raise ProviderError("the Space sent no image")
                    break
    except ProviderError:
        raise
    except Exception as e:
        raise ProviderError(f"unreachable: {e}")
    if not url.startswith(space + "/"):
        raise ProviderError("the Space pointed somewhere unexpected")
    raw, _ = _open(urllib.request.Request(url, headers=headers), 60)
    return raw


def _draw(engine, prompt, w, h, seed):
    spec = ENGINES[engine]
    if spec["provider"] == "nvidia":
        raw = _nvidia(spec["model"], prompt, w, h, seed)
    elif spec["provider"] == "pollinations":
        raw = _pollinations(prompt, w, h, seed)
    else:
        raw = _hf_space(spec["model"], prompt, w, h, seed, spec.get("args"), spec.get("fn", "infer"))
    if not _sniff(raw):
        raise ProviderError("the reply was not an image")
    return raw


# ------------------------------------------------------------------ store
def _save(raw, meta):
    os.makedirs(DIR, exist_ok=True)
    ext = _sniff(raw)
    ident = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()
    name = f"{ident}.{ext}"
    with open(os.path.join(DIR, name), "wb") as f:
        f.write(raw)
    w, h = _dims(raw)
    meta = dict(meta, id=ident, file=name, url=f"/media/{name}", width=w or meta.get("width"),
                height=h or meta.get("height"), bytes=len(raw), at=time.strftime("%Y-%m-%d %H:%M:%S"))
    with open(os.path.join(DIR, ident + ".json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return dict(meta, path=os.path.join(DIR, name))


def path_for(name):
    """The file behind /media/<name>, or None for anything that is not one."""
    if not NAME_RE.match(name or ""):
        return None
    p = os.path.join(DIR, name)
    return p if os.path.isfile(p) else None


def gallery(limit=60):
    try:
        names = sorted((n for n in os.listdir(DIR) if n.endswith(".json")), reverse=True)
    except OSError:
        return []
    out = []
    for n in names[:limit]:
        try:
            with open(os.path.join(DIR, n), encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        if path_for(m.get("file", "")):
            out.append(m)
    return out


def delete(ident):
    if not re.match(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$", ident or ""):
        return False
    gone = False
    for n in os.listdir(DIR) if os.path.isdir(DIR) else []:
        if n.startswith(ident + "."):
            os.remove(os.path.join(DIR, n))
            gone = True
    return gone


# ------------------------------------------------------------------ prompts
ENHANCE = ("Rewrite the image idea below as one vivid text-to-image prompt of at most 80 words: "
           "subject, setting, composition, style, lighting and colour. Keep every detail the "
           "person asked for and add nothing that contradicts it. Reply with the prompt only, "
           "no quotes and no preface.\n\nIdea: ")
REMIX = ("Describe this picture as one detailed text-to-image prompt (subject, composition, "
         "style, colours, lighting, camera) of at most 110 words, with this change applied: "
         "{change}\nReply with the prompt only, no quotes and no preface.")


def _one_line(text):
    text = re.sub(r"^\s*(prompt|here.{0,40}?:)\s*", "", text.strip(), flags=re.I)
    return re.sub(r"\s+", " ", text).strip(" \"'`")[:1500]


def enhance(prompt):
    """A fuller prompt written by a fast free model; the original on failure."""
    try:
        text, _ = providers.chat([{"role": "user", "content": ENHANCE + prompt}], tier="small",
                                 temperature=0.7)
        return _one_line(text) or prompt
    except ProviderError:
        return prompt


def _fit(w, h, cap=1024):
    """(w, h) scaled to fit `cap` on the long side, on multiples of 16 (the
    FLUX.2 Spaces take at most 1024 a side)."""
    k = min(1.0, cap / max(w, h, 1))
    return max(256, int(w * k) // 16 * 16), max(256, int(h * k) // 16 * 16)


Z_SIZES = ["1024x1024 ( 1:1 )", "1152x896 ( 9:7 )", "896x1152 ( 7:9 )", "1152x864 ( 4:3 )", "864x1152 ( 3:4 )",
           "1248x832 ( 3:2 )", "832x1248 ( 2:3 )", "1280x720 ( 16:9 )", "720x1280 ( 9:16 )", "1344x576 ( 21:9 )",
           "576x1344 ( 9:21 )"]


def _zsize(w, h):
    """Z-Image's own size choice nearest the asked shape."""
    r = w / max(h, 1)
    return min(Z_SIZES, key=lambda z: abs(int(z.split("x")[0]) / int(z.split("x")[1].split()[0]) - r))


def nearest_aspect(w, h, among=None):
    if not w or not h:
        return "1:1"
    r = w / h
    return min(among or ASPECTS, key=lambda a: abs(ASPECTS[a][0] / ASPECTS[a][1] - r))


# ------------------------------------------------------------------ make
def generate(prompt, engine="auto", aspect="1:1", seed=None, improve=False, source="web",
             extra=None):
    """Draw an image and save it. Returns its metadata (url, path, model …).

    engine "auto" tries every ready engine in AUTO order, "quick" the fast ones
    first; a named engine is tried first and the others follow if it fails."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ImageError("describe the image first")
    if aspect not in ASPECTS:
        raise ImageError(f"aspect must be one of {', '.join(ASPECTS)}")
    w, h = ASPECTS[aspect]
    seed = int(seed) if str(seed or "").isdigit() else random.randint(1, 2**31 - 1)
    final = enhance(prompt) if improve else prompt
    engine = RETIRED.get(engine, engine) or "auto"
    if engine not in ("auto", "quick") and engine not in ENGINES:
        raise ImageError(f"unknown engine {engine} (one of {', '.join(ENGINES)})")
    order = AUTO if engine == "auto" else QUICK if engine == "quick" else [engine] + [e for e in AUTO if e != engine]
    patience, limit = PATIENCE.get(engine, PATIENCE["named"])
    waiting, errors, answers, running = [e for e in order if ready(e) and not resting(e)], [], queue.Queue(), 0
    later, asked = [], []                            # (when to ask it once more, engine); every engine asked, in order

    def draw(e):
        t = time.time()
        try:
            raw, why = _draw(e, final, w, h, seed), ""
        except Exception as err:
            raw, why = None, str(err) if isinstance(err, ProviderError) else f"{type(err).__name__}: {err}"
            _bench(e, why)
        answers.put((e, raw, why, round(time.time() - t, 1)))

    end = time.monotonic() + limit
    while (waiting or running or later) and time.monotonic() < end:
        if later and not (waiting or running):
            when, e = later.pop(0)
            if when >= end:
                break
            time.sleep(max(0, when - time.monotonic()))
            waiting.append(e)
        if waiting and running < 3:
            asked.append(waiting.pop(0))
            threading.Thread(target=draw, args=(asked[-1],), daemon=True).start()
            running += 1
        left = max(0.1, end - time.monotonic())
        try:
            e, raw, why, secs = answers.get(timeout=min(patience, left) if waiting and running < 3 else left)
        except queue.Empty:
            continue                                 # slow: the next one starts beside it, and the first picture counts
        running -= 1
        if raw is None:
            errors.append(f"{ENGINES[e]['label']}: {why[:140]}")
            again = re.search(r"every (\d+) sec|SERVICE_UNAVAILABLE", why)       # Pollinations: too soon, or busy this second
            if again and asked.count(e) < 3:
                later.append((time.monotonic() + int(again[1] or 6), e))
            continue
        return _save(raw, dict(extra or {}, prompt=prompt, final_prompt=final, engine=e,
                               engine_label=ENGINES[e]["label"],
                               model=f"{ENGINES[e]['provider']}/{ENGINES[e]['model']}",
                               aspect=aspect, seed=seed, seconds=secs, source=source))
    if running:
        errors.append(f"no answer in {limit} s from the others")
    raise ImageError("no image engine could draw it (" + ("; ".join(errors[-3:]) or
                     "none is ready: add an NVIDIA key, or check the network") + ")")


def _bench(engine, why):
    """Leave an engine that failed alone for as long as what it said is likely to stay true."""
    again = re.search(r"every (\d+) sec", why)
    if again:                                        # Pollinations: one free picture every 45 seconds
        secs = int(again[1])
    elif "HTTP 410" in why:
        secs = 86400                                 # switched off for good
    elif re.search(r"HTTP (401|402|403|404)\b|space is in error", why):
        secs = 3600
    elif why.startswith("refused"):
        secs = 600                                   # its filter: now and then it refuses everything
    elif re.search(r"timed out|unreachable|HTTP (429|5\d\d)\b", why):
        secs = 300
    else:
        return
    providers.rest_model("img", engine, secs)


def edit(raw, change, source="web", extra=None):
    """Edit the picture itself with FLUX.1 Kontext: the change in words in,
    the edited picture out (~30 s). Raises ProviderError when the Space can't."""
    if resting("kontext"):
        raise ProviderError("resting")
    t = time.time()
    seed = random.randint(1, 2**31 - 1)
    try:
        fd = _hf_upload(KONTEXT, raw)
        out = _hf_space(KONTEXT, change, 0, 0, seed, data=[fd, change[:1500], seed, False, 2.5, 28])
    except ProviderError as err:
        if re.search(r"timed out|unreachable|HTTP (429|5\d\d)\b", str(err)):
            providers.rest_model("img", "kontext", 600)
        raise
    if not _sniff(out):
        raise ProviderError("the reply was not an image")
    w, h = _dims(out)
    return _save(out, dict(extra or {}, prompt=change, final_prompt=change, remix=change, engine="kontext",
                           engine_label="FLUX.1 Kontext", model=f"hf-space/{KONTEXT}",
                           aspect=nearest_aspect(w, h), seed=seed, seconds=round(time.time() - t, 1),
                           source=source))


def remix(image, change, engine="auto", aspect=None, source="web"):
    """Change a picture. `image` is a data: URL or a gallery file name. With
    engine auto (or "kontext") the picture itself is edited by FLUX.1 Kontext;
    otherwise, or if that can't, a vision model writes a prompt for the
    changed picture and an engine draws it."""
    if image and not image.startswith("data:"):
        p = path_for(os.path.basename(image))
        if not p:
            raise ImageError("that image is not in the gallery")
        with open(p, "rb") as img_f:
            raw = img_f.read()
        image = f"data:image/{_sniff(raw).replace('jpg', 'jpeg')};base64," + base64.b64encode(raw).decode()
    m = re.match(r"^data:image/[\w.+-]+;base64,(.+)$", image or "", re.S)
    if not m:
        raise ImageError("attach the picture to remix")
    change = (change or "").strip() or "keep it as it is"
    raw = base64.b64decode(m.group(1))
    if engine in ("", "auto", None, "kontext"):
        try:
            return edit(raw, change, source=source)
        except ProviderError:
            pass                                   # out of quota or down: describe and redraw instead
        engine = "auto"
    msgs = [{"role": "user", "content": [{"type": "text", "text": REMIX.format(change=change)},
                                         {"type": "image_url", "image_url": {"url": image}}]}]
    try:
        text, by = providers.chat(msgs, tier="vision", temperature=0.4)
    except ProviderError as e:
        raise ImageError(f"no vision model could read the picture ({str(e)[:160]})")
    prompt = _one_line(text)
    if not prompt:
        raise ImageError("the vision model gave no description")
    return generate(prompt, engine, aspect or nearest_aspect(*_dims(raw)), source=source,
                    extra={"remix": change, "described_by": by})


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["engines"]:
        for e in engines():
            print(f"  {'ready ' if e['ready'] else '  -   '} {e['id']:13} {e['label']} ({e['note']})"
                  + (f"  resting {e['resting']}s" if e["resting"] else ""))
    elif a[:1] == ["make"] and len(a) > 1:
        try:
            m = generate(a[1], aspect=a[2] if len(a) > 2 else "1:1", source="cli")
        except ImageError as e:
            sys.exit(str(e))
        print(f"{m['path']}  ({m['engine_label']}, {m['width']}x{m['height']}, {m['seconds']} s)")
    elif a[:1] == ["list"]:
        for m in gallery(20):
            print(f"  {m['at']}  {m['engine']:12} {m['file']}  {m['prompt'][:60]}")
    else:
        sys.exit(__doc__)
