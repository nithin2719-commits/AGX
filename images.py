#!/usr/bin/env python3
"""Image generation for AGX: one call, the best free engine that answers.

Engines, tried in this order by "auto":
  flux-fast     FLUX.2 klein 4B on NVIDIA NIM, 2-5 s, needs NVIDIA_API_KEY
  hf-flux       FLUX.1 schnell on Black Forest Labs' Hugging Face Space, ~6 s;
                runs on the daily ZeroGPU quota (HF_TOKEN raises it), no credits
  pollinations  Pollinations, no key at all, a few seconds, lower detail
  flux-dev      FLUX.1 dev on NVIDIA NIM, about 45 s, the most detail

Every image is saved in state/images with a JSON sidecar, so the web gallery,
the agx terminal client and the API all see the same pictures.

Editing a picture's pixels is not offered by any free endpoint here (NVIDIA's
hosted Kontext only takes its own sample images), so remix() asks a vision
model to describe the picture with the change applied and draws that.

Commands
  images.py engines                    which engines are ready
  images.py make "prompt" [aspect]     draw one, print where it was saved
  images.py list                       the newest images
"""
import base64, json, os, random, re, sys, time, urllib.error, urllib.parse, urllib.request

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
    "flux-dev": {"label": "FLUX.1 dev", "note": "most detail, ~45 s", "provider": "nvidia",
                 "model": "black-forest-labs/flux.1-dev"},
}
AUTO = ["flux-fast", "hf-flux", "pollinations", "flux-dev"]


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
    return [{"id": k, "label": v["label"], "note": v["note"], "provider": v["provider"],
             "ready": ready(k), "resting": resting(k)} for k, v in ENGINES.items()]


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


def _open(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise ProviderError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}")
    except Exception as e:
        raise ProviderError(f"unreachable: {e}")


def _nvidia(model, prompt, w, h, seed):
    body = {"prompt": prompt, "width": w, "height": h, "seed": seed}
    if "flux.1-dev" in model:
        body["steps"] = 28
    req = urllib.request.Request(NV_GENAI + model, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "AGX/1.0",
        "Authorization": f"Bearer {providers.key_for('nvidia')}"})
    raw, _ = _open(req, 150)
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


def _hf_space(space, prompt, w, h, seed):
    """FLUX.1 schnell through the Space's Gradio API: queue the job, read
    its event stream until it completes, then fetch the file it wrote. A
    Hugging Face token counts the run against your own ZeroGPU quota."""
    headers = {"User-Agent": "AGX/1.0", "Content-Type": "application/json"}
    if providers.key_for("huggingface"):
        headers["Authorization"] = f"Bearer {providers.key_for('huggingface')}"
    body = {"data": [prompt[:1500], int(seed) % 2**31, False, w, h, 4]}
    raw, _ = _open(urllib.request.Request(space + "/gradio_api/call/infer",
                                          data=json.dumps(body).encode(), headers=headers), 60)
    try:
        event_id = json.loads(raw)["event_id"]
    except (ValueError, KeyError):
        raise ProviderError("the Space did not queue the job")
    url, event = "", ""
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"{space}/gradio_api/call/infer/{event_id}", headers=headers), timeout=180) as r:
            for line in r:
                line = line.decode("utf-8", "replace").strip()
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:") and event in ("complete", "error"):
                    data = line[5:].strip()
                    if event == "error":            # usually the daily GPU quota
                        raise ProviderError(f"HTTP 429: the Space refused: {data[:160]}")
                    try:
                        url = json.loads(data)[0]["url"]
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
        raw = _hf_space(spec["model"], prompt, w, h, seed)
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


def nearest_aspect(w, h):
    if not w or not h:
        return "1:1"
    r = w / h
    return min(ASPECTS, key=lambda a: abs(ASPECTS[a][0] / ASPECTS[a][1] - r))


# ------------------------------------------------------------------ make
def generate(prompt, engine="auto", aspect="1:1", seed=None, improve=False, source="web",
             extra=None):
    """Draw an image and save it. Returns its metadata (url, path, model …).

    engine "auto" tries every ready engine in AUTO order; a named engine is
    tried first and the others follow if it fails."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ImageError("describe the image first")
    if aspect not in ASPECTS:
        raise ImageError(f"aspect must be one of {', '.join(ASPECTS)}")
    w, h = ASPECTS[aspect]
    seed = int(seed) if str(seed or "").isdigit() else random.randint(1, 2**31 - 1)
    final = enhance(prompt) if improve else prompt
    order = AUTO if engine in ("", "auto", None) else [engine] + [e for e in AUTO if e != engine]
    if engine not in ("", "auto", None) and engine not in ENGINES:
        raise ImageError(f"unknown engine {engine} (one of {', '.join(ENGINES)})")
    errors = []
    for e in order:
        if not ready(e) or resting(e):
            continue
        t = time.time()
        try:
            raw = _draw(e, final, w, h, seed)
        except ProviderError as err:
            s = str(err)
            errors.append(f"{ENGINES[e]['label']}: {s[:140]}")
            if re.search(r"HTTP (401|402|403|404)\b", s):
                providers.rest_model("img", e, 3600)
            elif re.search(r"timed out|unreachable|HTTP (429|5\d\d)\b", s):
                providers.rest_model("img", e, 300)
            continue
        return _save(raw, dict(extra or {}, prompt=prompt, final_prompt=final, engine=e,
                               engine_label=ENGINES[e]["label"],
                               model=f"{ENGINES[e]['provider']}/{ENGINES[e]['model']}",
                               aspect=aspect, seed=seed, seconds=round(time.time() - t, 1),
                               source=source))
    raise ImageError("no image engine could draw it (" + ("; ".join(errors[-3:]) or
                     "none is ready: add an NVIDIA key, or check the network") + ")")


def remix(image, change, engine="auto", aspect=None, source="web"):
    """Redraw a picture with a change. `image` is a data: URL or a gallery
    file name. A vision model writes the new prompt; an engine draws it."""
    if image and not image.startswith("data:"):
        p = path_for(os.path.basename(image))
        if not p:
            raise ImageError("that image is not in the gallery")
        raw = open(p, "rb").read()
        image = f"data:image/{_sniff(raw).replace('jpg', 'jpeg')};base64," + base64.b64encode(raw).decode()
    m = re.match(r"^data:image/[\w.+-]+;base64,(.+)$", image or "", re.S)
    if not m:
        raise ImageError("attach the picture to remix")
    change = (change or "").strip() or "keep it as it is"
    raw = base64.b64decode(m.group(1))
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
