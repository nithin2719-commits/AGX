#!/usr/bin/env python3
"""Reproducible AGX local speech model installer, health checker, and warmup utility.

Models are stored OUTSIDE the Git repository by default under:
    ~/.local/share/agx/models
Override via AGX_MODELS_DIR or voice_config()["model_storage_path"].
"""
import argparse
import ctypes
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(BASE, "src") not in sys.path:
    sys.path.insert(0, os.path.join(BASE, "src"))

DEFAULT_MODELS_DIR = os.path.expanduser(
    os.environ.get("AGX_MODELS_DIR") or "~/.local/share/agx/models"
)

WHISPER_MODELS = {
    "tiny.en": {
        "repo": "Systran/faster-whisper-tiny.en",
        "est_vram_mb": 260,
        "license": "MIT",
        "description": "Ultra-lightweight English Whisper CT2 weights for fallback testing.",
    },
    "small.en": {
        "repo": "Systran/faster-whisper-small.en",
        "est_vram_mb": 650,
        "license": "MIT",
        "description": "Default real-time conversational English Faster-Whisper (RTX 3070 Ti CUDA int8_float16 / CPU int8).",
    },
    "medium.en": {
        "repo": "Systran/faster-whisper-medium.en",
        "est_vram_mb": 1650,
        "license": "MIT",
        "description": "Higher-accuracy local English Faster-Whisper profile.",
    },
    "large-v3": {
        "repo": "Systran/faster-whisper-large-v3",
        "est_vram_mb": 3400,
        "license": "MIT",
        "description": "Full multilingual Whisper Large v3 quality profile (requires ~3.4 GB free VRAM or CPU int8).",
    },
}

KOKORO_ASSETS = {
    "kokoro-v1.0.int8": {
        "file": "kokoro-v1.0.int8.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx",
        "est_vram_mb": 0,  # Runs on CPUExecutionProvider (~120 MB RAM) to keep RTX 3070 Ti VRAM free for LLM/STT
        "license": "Apache-2.0",
        "description": "Kokoro-82M v1.0 INT8 ONNX model (~88 MB) — fast local neural TTS.",
    },
    "kokoro-v1.0": {
        "file": "kokoro-v1.0.onnx",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
        "est_vram_mb": 0,
        "license": "Apache-2.0",
        "description": "Kokoro-82M v1.0 FP32 ONNX model (~310 MB).",
    },
    "voices": {
        "file": "voices-v1.0.bin",
        "url": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        "license": "Apache-2.0",
        "description": "Kokoro v1.0 voice embeddings pack (~27 MB).",
    },
}


def preload_cuda_libs():
    """Preload PyPI nvidia-cublas-cu12 shared libraries if present inside active Python environment."""
    loaded = []
    for root in sys.path:
        if not root or not os.path.isdir(root):
            continue
        pat = os.path.join(root, "nvidia", "cublas", "lib", "libcublas*.so.12")
        for so in sorted(glob.glob(pat)):
            try:
                ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
                loaded.append(so)
            except OSError:
                pass
    return loaded


def models_dir(custom_dir=None):
    base = custom_dir or os.environ.get("AGX_MODELS_DIR") or DEFAULT_MODELS_DIR
    return os.path.abspath(os.path.expanduser(base))


def manifest_path(mdir):
    return os.path.join(mdir, "manifest.json")


def load_manifest(mdir):
    try:
        with open(manifest_path(mdir), encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_manifest(mdir, data):
    os.makedirs(mdir, exist_ok=True)
    tmp = manifest_path(mdir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, manifest_path(mdir))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            blk = f.read(1024 * 1024)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest()


def _is_offline_mode(flag=False):
    if flag or os.environ.get("AGX_OFFLINE", "").strip() == "1":
        return True
    try:
        import providers
        return providers.is_offline()
    except Exception:
        return False


def _download_file(url, dest, offline=False):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.isfile(dest) and os.path.getsize(dest) > 1024:
        return False
    if _is_offline_mode(offline):
        raise RuntimeError(f"Offline mode is active; refusing to download missing model file: {dest}")
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "AGX/3.1-installer"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        shutil.copyfileobj(resp, out, 1024 * 256)
    os.replace(tmp, dest)
    return True


def install_whisper(mdir, model_key="small.en", offline=False):
    if model_key not in WHISPER_MODELS:
        raise ValueError(f"Unknown whisper profile '{model_key}'. Choose from: {sorted(WHISPER_MODELS)}")
    spec = WHISPER_MODELS[model_key]
    dest = os.path.join(mdir, "whisper", model_key)
    model_bin = os.path.join(dest, "model.bin")
    downloaded = False
    if not (os.path.isfile(model_bin) and os.path.getsize(model_bin) > 1024):
        if _is_offline_mode(offline):
            raise RuntimeError(f"Offline mode is active; refusing to download missing Whisper model '{model_key}' to {dest}")
        from huggingface_hub import snapshot_download
        os.makedirs(dest, exist_ok=True)
        snapshot_download(repo_id=spec["repo"], local_dir=dest)
        downloaded = True
    mf = load_manifest(mdir)
    mf.setdefault("whisper", {})[model_key] = {
        "repo": spec["repo"],
        "path": dest,
        "license": spec["license"],
        "est_vram_mb": spec["est_vram_mb"],
        "size_mb": round(sum(
            os.path.getsize(os.path.join(r, fn))
            for r, _, fns in os.walk(dest) for fn in fns
        ) / (1024 * 1024), 1),
        "installed_at": mf.get("whisper", {}).get(model_key, {}).get("installed_at") or time.time(),
    }
    save_manifest(mdir, mf)
    return {"model": model_key, "path": dest, "downloaded": downloaded, "size_mb": mf["whisper"][model_key]["size_mb"]}


def install_kokoro(mdir, variant="kokoro-v1.0.int8", offline=False):
    if variant not in ("kokoro-v1.0.int8", "kokoro-v1.0"):
        raise ValueError(f"Unknown kokoro variant '{variant}'")
    kdir = os.path.join(mdir, "kokoro")
    os.makedirs(kdir, exist_ok=True)
    m_spec = KOKORO_ASSETS[variant]
    v_spec = KOKORO_ASSETS["voices"]
    m_path = os.path.join(kdir, m_spec["file"])
    v_path = os.path.join(kdir, v_spec["file"])
    dl_m = _download_file(m_spec["url"], m_path, offline=offline)
    dl_v = _download_file(v_spec["url"], v_path, offline=offline)
    mf = load_manifest(mdir)
    mf.setdefault("kokoro", {})[variant] = {
        "model_path": m_path,
        "voices_path": v_path,
        "license": m_spec["license"],
        "model_sha256": _sha256(m_path),
        "voices_sha256": _sha256(v_path),
        "size_mb": round((os.path.getsize(m_path) + os.path.getsize(v_path)) / (1024 * 1024), 1),
        "installed_at": mf.get("kokoro", {}).get(variant, {}).get("installed_at") or time.time(),
    }
    save_manifest(mdir, mf)
    return {"model": variant, "model_path": m_path, "voices_path": v_path, "downloaded": dl_m or dl_v, "size_mb": mf["kokoro"][variant]["size_mb"]}


def install_gpu_speech(mdir, offline=False):
    """onnxruntime's CUDA build in a folder of its own beside the models, so that speech runs on an NVIDIA card. From PyPI, its
    checksum checked. Delete the folder to undo it."""
    import zipfile
    dest = os.path.join(os.path.dirname(mdir.rstrip("/\\")), "runtime", "onnxruntime-gpu-cp%d%d" % sys.version_info[:2])
    if os.path.isdir(os.path.join(dest, "onnxruntime")):
        return {"path": dest, "downloaded": False}
    if _is_offline_mode(offline):
        raise RuntimeError("Offline mode is active; refusing to download onnxruntime-gpu")
    with urllib.request.urlopen("https://pypi.org/pypi/onnxruntime-gpu/json", timeout=30) as r:
        files = json.load(r)["urls"]
    tag, plat = "cp%d%d" % sys.version_info[:2], "win_amd64" if os.name == "nt" else "manylinux"
    arch = "" if os.name == "nt" else "x86_64" if os.uname().machine == "x86_64" else "aarch64"
    pick = next((f for f in files if f["filename"].endswith(".whl") and f"-{tag}-{tag}-" in f["filename"] and plat in f["filename"] and arch in f["filename"]), None)
    if not pick:
        raise RuntimeError(f"PyPI has no onnxruntime-gpu for Python {tag} on this system")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    whl = os.path.join(os.path.dirname(dest), pick["filename"])
    print(f"downloading {pick['filename']} ({pick['size'] // 10**6} MB)…", flush=True)
    _download_file(pick["url"], whl, offline=offline)
    if _sha256(whl) != pick["digests"]["sha256"]:
        os.remove(whl)
        raise RuntimeError("the download does not match PyPI's checksum; nothing was installed")
    with zipfile.ZipFile(whl) as z:
        z.extractall(dest + ".part")
    os.replace(dest + ".part", dest)
    os.remove(whl)
    return {"path": dest, "downloaded": True}


def check_deployment(mdir):
    preload_cuda_libs()
    pkgs = {p: importlib.util.find_spec(p) is not None for p in ("faster_whisper", "ctranslate2", "kokoro_onnx", "soundfile", "onnxruntime")}
    cuda_ok = False
    if pkgs["ctranslate2"]:
        try:
            import ctranslate2
            cuda_ok = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            cuda_ok = False
    mf = load_manifest(mdir)
    installed_whisper = {}
    for k, info in (mf.get("whisper") or {}).items():
        p = info.get("path", "")
        installed_whisper[k] = {**info, "ready": bool(p and os.path.isfile(os.path.join(p, "model.bin")))}
    installed_kokoro = {}
    for k, info in (mf.get("kokoro") or {}).items():
        mp, vp = info.get("model_path", ""), info.get("voices_path", "")
        installed_kokoro[k] = {**info, "ready": bool(mp and vp and os.path.isfile(mp) and os.path.isfile(vp))}
    return {
        "models_dir": mdir,
        "packages": pkgs,
        "cuda_available": cuda_ok,
        "whisper": installed_whisper,
        "kokoro": installed_kokoro,
        "ffmpeg_system": shutil.which("ffmpeg") or "",
        "pw_record": shutil.which("pw-record") or "",
    }


def warmup_and_self_test(mdir, whisper_key="small.en", kokoro_variant="kokoro-v1.0.int8"):
    preload_cuda_libs()
    import providers
    import soundfile as sf
    from faster_whisper import WhisperModel
    from kokoro_onnx import Kokoro
    import numpy as np

    mf = load_manifest(mdir)
    winfo = (mf.get("whisper") or {}).get(whisper_key)
    kinfo = (mf.get("kokoro") or {}).get(kokoro_variant)
    if not winfo or not os.path.isfile(os.path.join(winfo["path"], "model.bin")):
        raise RuntimeError(f"Whisper model '{whisper_key}' is not installed under {mdir}")
    if not kinfo or not os.path.isfile(kinfo["model_path"]):
        raise RuntimeError(f"Kokoro model '{kokoro_variant}' is not installed under {mdir}")

    t_k0 = time.monotonic()
    kok = Kokoro(kinfo["model_path"], kinfo["voices_path"])
    k_load_ms = (time.monotonic() - t_k0) * 1000.0

    t_s0 = time.monotonic()
    samples, sr = kok.create("AGX voice pipeline warmup check passed.", voice="af_heart", speed=1.0, lang="en-us")
    tts_ms = (time.monotonic() - t_s0) * 1000.0

    # Resample 24kHz -> 16kHz cleanly via linear interpolation for Whisper self-test
    ratio = float(sr) / 16000.0
    out_n = int(len(samples) / ratio)
    idx = np.arange(out_n, dtype=np.float32) * ratio
    i0 = np.clip(np.floor(idx).astype(np.int64), 0, len(samples) - 1)
    i1 = np.clip(i0 + 1, 0, len(samples) - 1)
    frac = idx - i0
    pcm16k = (samples[i0] * (1.0 - frac) + samples[i1] * frac).astype(np.float32)

    gov = providers.ensure_vram_headroom(winfo.get("est_vram_mb", 650))
    device = gov.get("device_recommendation", "cpu")
    compute = "int8_float16" if device == "cuda" else "int8"

    t_w0 = time.monotonic()
    try:
        wm = WhisperModel(winfo["path"], device=device, compute_type=compute, local_files_only=True)
    except Exception:
        device, compute = "cpu", "int8"
        wm = WhisperModel(winfo["path"], device="cpu", compute_type="int8", local_files_only=True)
    w_load_ms = (time.monotonic() - t_w0) * 1000.0

    t_t0 = time.monotonic()
    segs, info = wm.transcribe(pcm16k, language="en", beam_size=1)
    transcript = " ".join((s.text or "").strip() for s in segs).strip()
    stt_ms = (time.monotonic() - t_t0) * 1000.0

    gpu_after = providers.gpu_stats(ttl=0)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp = tf.name
    try:
        sf.write(tmp, samples, sr)
        wav_bytes = os.path.getsize(tmp)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    return {
        "ok": bool(transcript),
        "whisper_model": whisper_key,
        "whisper_device": device,
        "whisper_compute": compute,
        "whisper_load_ms": round(w_load_ms, 1),
        "stt_ms": round(stt_ms, 1),
        "transcript": transcript,
        "kokoro_variant": kokoro_variant,
        "kokoro_load_ms": round(k_load_ms, 1),
        "tts_ms": round(tts_ms, 1),
        "wav_bytes": wav_bytes,
        "gpu_after": gpu_after,
    }


def main():
    ap = argparse.ArgumentParser(description="Install, check, warm up, or uninstall AGX voice models")
    ap.add_argument("--models-dir", default=None, help=f"External model directory (default: {DEFAULT_MODELS_DIR})")
    ap.add_argument("--whisper", default="small.en", help="Comma-separated Whisper profiles to install (small.en,medium.en,large-v3)")
    ap.add_argument("--kokoro", default="kokoro-v1.0", help="Kokoro variant: kokoro-v1.0 (310 MB, speaks about 4 times faster) or kokoro-v1.0.int8 (88 MB)")
    ap.add_argument("--gpu-speech", action="store_true", help="Also fetch onnxruntime's CUDA build (about 250 MB), so speech runs on an NVIDIA card")
    ap.add_argument("--check", action="store_true", help="Inspect packages, CUDA, and installed models")
    ap.add_argument("--download", action="store_true", help="Download missing models without redownloading existing files")
    ap.add_argument("--warmup", action="store_true", help="Warm up and self-test STT/TTS inference")
    ap.add_argument("--offline", action="store_true", help="Fail instead of downloading missing files over network")
    ap.add_argument("--uninstall", action="store_true", help="Remove downloaded voice models cleanly")
    ap.add_argument("--yes", action="store_true", help="Confirm destructive uninstall")
    args = ap.parse_args()

    mdir = models_dir(args.models_dir)
    if args.uninstall:
        if not args.yes:
            print(f"Refusing to remove {mdir} without --yes confirmation", file=sys.stderr)
            return 2
        if os.path.isdir(mdir):
            shutil.rmtree(mdir)
        print(json.dumps({"ok": True, "uninstalled": mdir}, indent=2))
        return 0

    offline = _is_offline_mode(args.offline)
    out = {"models_dir": mdir, "offline": offline}
    if args.download or (not args.check and not args.warmup):
        try:
            w_res = [install_whisper(mdir, k.strip(), offline=offline) for k in args.whisper.split(",") if k.strip()]
            k_res = install_kokoro(mdir, variant=args.kokoro, offline=offline)
            g_res = install_gpu_speech(mdir, offline=offline) if args.gpu_speech else None
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e), "models_dir": mdir, "offline": offline}, indent=2), file=sys.stderr)
            return 1
        out["installed"] = {"whisper": w_res, "kokoro": k_res, **({"gpu_speech": g_res} if g_res else {})}
    if args.check or not (args.download or args.warmup):
        out["status"] = check_deployment(mdir)
    if args.warmup:
        first_w = [k.strip() for k in args.whisper.split(",") if k.strip()][0]
        out["warmup"] = warmup_and_self_test(mdir, whisper_key=first_w, kokoro_variant=args.kokoro)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
