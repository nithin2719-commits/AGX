"""Cross-platform GPU stats, CUDA runtime probing, and library preloading."""

from __future__ import annotations

import ctypes
import glob
import os
import subprocess
import sys
from typing import Any

from agx_env.platforms.process import popen_kwargs


_LOADED_LIBS: list[str] = []


def gpu_stats() -> dict[str, Any] | None:
    """Query NVIDIA GPU utilization/VRAM via nvidia-smi without flashing console windows on Win32."""
    try:
        r = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.5,
            **popen_kwargs(hide_window=True, new_group=False),
        )
        if r.returncode != 0 or not r.stdout.strip():
            return None
        parts = [p.strip() for p in r.stdout.splitlines()[0].split(",")]
        if len(parts) < 6:
            return None
        return {
            "name": parts[0],
            "vram_total_mb": int(float(parts[1])),
            "vram_used_mb": int(float(parts[2])),
            "vram_free_mb": int(float(parts[3])),
            "util_pct": int(float(parts[4])),
            "temp_c": int(float(parts[5])),
        }
    except Exception:
        return None


def has_cuda_runtime() -> tuple[bool, str]:
    """Detect usable CUDA execution runtime without assuming GPU hardware implies CUDA toolkit."""
    try:
        import ctranslate2  # type: ignore[import-not-found]

        if hasattr(ctranslate2, "get_cuda_device_count") and ctranslate2.get_cuda_device_count() > 0:
            return True, "ctranslate2-cuda"
    except Exception:
        pass
    try:
        import torch  # type: ignore[import-not-found]

        if torch.cuda.is_available():
            return True, "torch-cuda"
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            ctypes.WinDLL("nvcuda.dll")
            return True, "nvcuda.dll"
        except Exception:
            return False, "cpu"
    for candidate in ("libcuda.so.1", "libcuda.so"):
        try:
            ctypes.CDLL(candidate)
            return True, candidate
        except OSError:
            continue
    return False, "cpu"


def preload_cuda_libraries(extra_roots: list[str] | None = None) -> list[str]:
    """Load PyPI nvidia CUDA DLL/SO runtimes cleanly across Linux (RTLD_GLOBAL) and Windows (add_dll_directory)."""
    if _LOADED_LIBS:
        return list(_LOADED_LIBS)
    roots = list(extra_roots or []) + list(sys.path)
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if sys.platform == "win32":
        venv_sp = os.path.join(repo_root, ".venv", "Lib", "site-packages")
        if os.path.isdir(venv_sp):
            roots.append(venv_sp)
    else:
        venv_lib = os.path.join(repo_root, ".venv", "lib")
        if os.path.isdir(venv_lib):
            roots.extend(glob.glob(os.path.join(venv_lib, "python*", "site-packages")))

    loaded: list[str] = []
    seen: set[str] = set()
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        if sys.platform == "win32":
            for bin_dir in sorted(glob.glob(os.path.join(root, "nvidia", "*", "bin"))):
                if bin_dir in seen or not os.path.isdir(bin_dir):
                    continue
                seen.add(bin_dir)
                try:
                    if hasattr(os, "add_dll_directory"):
                        os.add_dll_directory(bin_dir)
                    loaded.append(bin_dir)
                except OSError:
                    pass
        else:
            for pattern in (
                os.path.join(root, "nvidia", "cublas", "lib", "libcublas*.so.12"),
                os.path.join(root, "nvidia", "cudnn", "lib", "libcudnn*.so.9"),
            ):
                for so in sorted(glob.glob(pattern)):
                    if so in seen:
                        continue
                    seen.add(so)
                    try:
                        ctypes.CDLL(so, mode=getattr(ctypes, "RTLD_GLOBAL", 0))
                        loaded.append(so)
                    except OSError:
                        pass

    _LOADED_LIBS.extend(loaded)
    return list(_LOADED_LIBS)
