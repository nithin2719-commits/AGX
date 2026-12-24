"""Files in a folder that somebody else can write to.

What runs in a sandbox owns its folder: it can put a link to /home/you/.zshrc where AGX is about to write a log, or
swap a whole directory for a link, at any moment. Checking a path first and opening it afterwards does not help. Here
every step of the path is opened from the one before it and no link is followed, so a name inside the folder can only
ever mean something inside the folder.
"""
from __future__ import annotations

import os
import shutil
import stat

try:
    import fcntl
except ImportError:                      # Windows
    fcntl = None

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIR = getattr(os, "O_DIRECTORY", 0)
_QUICK = getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)
_STEPS = os.open in os.supports_dir_fd and os.unlink in os.supports_dir_fd and os.mkdir in os.supports_dir_fd


def _parts(rel: str) -> list[str]:
    parts = [p for p in str(rel).replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts or "\0" in str(rel):
        raise PermissionError(f"not a name inside the folder: {rel!r}")
    return parts


def _is_dir(name: str, at: int) -> bool:
    try:
        return stat.S_ISDIR(os.stat(name, dir_fd=at, follow_symlinks=False).st_mode)
    except FileNotFoundError:
        return False


def _enter(root: str, parts: list[str], make: bool) -> int:
    """A descriptor of the folder parts lead to. With `make`, whatever is in the way (a link, a file) is replaced."""
    at = os.open(root, os.O_RDONLY | _DIR | _QUICK)
    try:
        for name in parts:
            if make and not _is_dir(name, at):
                try:
                    os.unlink(name, dir_fd=at)
                except FileNotFoundError:
                    pass
                os.mkdir(name, 0o700, dir_fd=at)
            step = os.open(name, os.O_RDONLY | _DIR | _NOFOLLOW | _QUICK, dir_fd=at)
            os.close(at)
            at = step
        return at
    except BaseException:
        os.close(at)
        raise


def _plain(root: str, parts: list[str]) -> str:
    """Windows has no descriptors for folders (and no bubblewrap): look at every step instead."""
    path = root
    for name in parts:
        path = os.path.join(path, name)
        if os.path.islink(path):
            raise PermissionError(f"a link is in the way: {name}")
    return path


def open_read(root: str, rel: str):
    """A regular file inside `root`, opened for reading bytes. OSError when it is a link, a pipe or not there."""
    parts = _parts(rel)
    if _STEPS:
        at = _enter(root, parts[:-1], False)
        try:
            fd = os.open(parts[-1], os.O_RDONLY | _NOFOLLOW | _QUICK, dir_fd=at)
        finally:
            os.close(at)
    else:
        fd = os.open(_plain(root, parts), os.O_RDONLY | _QUICK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise PermissionError(f"not an ordinary file: {rel!r}")
    return os.fdopen(fd, "rb")


def open_write(root: str, rel: str):
    """A new file inside `root`, opened for writing bytes. What had the name before is removed, never written through."""
    parts = _parts(rel)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _QUICK
    if not _STEPS:
        path = os.path.join(_plain(root, parts[:-1]), parts[-1])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.lexists(path):
            os.unlink(path)
        return os.fdopen(os.open(path, flags, 0o600), "wb")
    at = _enter(root, parts[:-1], True)
    try:
        if _is_dir(parts[-1], at):
            raise IsADirectoryError(f"{rel!r} is a folder")
        for _ in range(20):
            try:
                os.unlink(parts[-1], dir_fd=at)
            except FileNotFoundError:
                pass
            try:
                return os.fdopen(os.open(parts[-1], flags, 0o600, dir_fd=at), "wb")
            except FileExistsError:                      # put there again in the same moment
                continue
        raise PermissionError(f"something keeps replacing {rel!r}")
    finally:
        os.close(at)


def read_bytes(root: str, rel: str, most: int = -1) -> bytes:
    with open_read(root, rel) as fh:
        return fh.read(most)


def write_bytes(root: str, rel: str, data: bytes) -> None:
    with open_write(root, rel) as fh:
        fh.write(data)


def _copy(src: str, dst: str) -> str:
    """One file. Where the file system can (btrfs, xfs), the copy shares its data with the original until one of them is
    changed: a disk image is there at once, and four copies of it take the room of one."""
    if fcntl:
        try:
            fd = os.open(src, os.O_RDONLY | _NOFOLLOW | _QUICK)
            with os.fdopen(fd, "rb") as a, open(dst, "wb") as b:
                fcntl.ioctl(b.fileno(), 0x40049409, a.fileno())          # FICLONE
            shutil.copystat(src, dst)
            return dst
        except OSError:
            pass
    return shutil.copy2(src, dst)


def copy_tree(src: str, dst: str, *skip: str) -> None:
    """Copy a folder a sandbox has written to: links stay links (they mean nothing outside the sandbox they are used in)."""
    def special(folder, names):
        out = {n for n in names if n in skip}
        for n in names:
            try:
                mode = os.lstat(os.path.join(folder, n)).st_mode
            except OSError:
                mode = 0
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
                out.add(n)                               # a pipe would block the copy for ever
        return out
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=special, copy_function=_copy)
