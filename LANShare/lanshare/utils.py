"""Small helpers: formatting, safe paths, unique names."""
from __future__ import annotations

import os
import re
import subprocess
import sys

from .protocol import ProtocolError

_INVALID_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}


def format_bytes(n: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    n = float(n)
    i = 0
    while n >= 1024 and i < len(units) - 1:
        n /= 1024
        i += 1
    return f"{int(n)} {units[i]}" if i == 0 else f"{n:.2f} {units[i]}"


def format_speed(bytes_per_sec: float) -> str:
    """e.g. '87.40 MB/s (699 Mbps)'."""
    mbps = bytes_per_sec * 8 / 1_000_000
    return f"{format_bytes(bytes_per_sec)}/s ({mbps:,.0f} Mbps)"


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds != seconds or seconds < 0:
        return "--:--"
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def sanitize_component(name: str) -> str:
    """Make one path component safe for Windows/Linux/macOS file systems."""
    name = _INVALID_CHARS.sub("_", name).rstrip(" .")
    if not name:
        return "_"
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        name = "_" + name
    return name[:200]


def safe_parts(rel_path: str) -> list[str]:
    """Split a path received from the network into safe components.

    Rejects '..' (path traversal) and strips drive letters / leading slashes.
    """
    rel_path = str(rel_path).replace("\\", "/")
    raw = [p for p in rel_path.split("/") if p not in ("", ".")]
    if any(p == ".." for p in raw):
        raise ProtocolError(f"Unsafe path rejected: {rel_path!r}")
    return [sanitize_component(p) for p in raw]


def unique_path(path: str | os.PathLike, reserved: set[str] | None = None) -> str:
    """Return a path that does not exist yet: 'a.txt' -> 'a (1).txt'."""
    path = str(path)
    reserved = reserved if reserved is not None else set()
    if not os.path.exists(path) and path.lower() not in reserved:
        return path
    folder, base = os.path.split(path)
    stem, ext = os.path.splitext(base)
    n = 1
    while True:
        cand = os.path.join(folder, f"{stem} ({n}){ext}")
        if not os.path.exists(cand) and cand.lower() not in reserved:
            return cand
        n += 1


def inside(base: str, target: str) -> bool:
    """True if `target` resolves to a location inside `base`."""
    base = os.path.realpath(base)
    target = os.path.realpath(target)
    try:
        return os.path.commonpath([base, target]) == base
    except ValueError:
        return False


def human_list(names: list[str], limit: int = 2) -> str:
    if not names:
        return "-"
    if len(names) <= limit:
        return ", ".join(names)
    return f"{', '.join(names[:limit])} +{len(names) - limit} more"


def open_local_path(path: str) -> None:
    """Open a file or folder in the OS default application / file manager."""
    if sys.platform.startswith("win"):
        os.startfile(path)                      # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
