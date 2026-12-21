"""Output naming, temporary working directories and safe file moves."""
from __future__ import annotations

import logging
import re
import shutil
import tempfile
import time
from pathlib import Path

from docuflow.config.settings import temp_root

log = logging.getLogger(__name__)

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def human_size(num: int | float | None) -> str:
    if num is None:
        return "-"
    num = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def safe_filename(name: str, fallback: str = "output") -> str:
    name = _INVALID.sub("_", name).strip().rstrip(".")
    stem = name.split(".")[0].upper()
    if not name or stem in _RESERVED:
        name = f"{fallback}_{name}" if name else fallback
    return name[:180]


def output_name(src: Path | str, suffix: str, ext: str | None = None) -> str:
    """``report.pdf`` + ``compressed`` -> ``report_compressed.pdf``."""
    src = Path(src)
    ext = ext if ext is not None else src.suffix
    if ext and not ext.startswith("."):
        ext = "." + ext
    return safe_filename(f"{src.stem}_{suffix}{ext.lower()}")


def unique_path(directory: Path, name: str) -> Path:
    """Return a non-existing path in ``directory``: name.ext, name (1).ext, name (2).ext..."""
    candidate = directory / name
    if not candidate.exists():
        return candidate
    p = Path(name)
    stem, ext = (p.stem, p.suffix) if not candidate.is_dir() else (name, "")
    i = 1
    while True:
        candidate = directory / f"{stem} ({i}){ext}"
        if not candidate.exists():
            return candidate
        i += 1


def new_workdir(prefix: str = "job-") -> Path:
    """Private temporary working directory under the application's temp root."""
    return Path(tempfile.mkdtemp(prefix=prefix, dir=temp_root()))


def _inside_temp_root(path: Path) -> bool:
    try:
        path.resolve().relative_to(temp_root().resolve())
        return True
    except ValueError:
        return False


def remove_workdir(path: Path | None) -> None:
    """Delete a working directory - refuses to touch anything outside the app temp root."""
    if path is None or not path.exists():
        return
    if not _inside_temp_root(path):
        log.error("Refusing to delete %s: outside the application temp folder", path)
        return
    shutil.rmtree(path, ignore_errors=True)


def cleanup_stale_temp(max_age_hours: float = 12) -> int:
    """Remove leftover job folders from crashed or killed sessions."""
    removed = 0
    cutoff = time.time() - max_age_hours * 3600
    for child in temp_root().iterdir():
        try:
            if child.stat().st_mtime < cutoff:
                if child.is_dir():
                    remove_workdir(child)
                else:
                    child.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def temp_usage() -> int:
    total = 0
    for p in temp_root().rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def resolve_output_dir(src: Path | None, mode: str, custom_dir: str | Path | None) -> Path:
    if mode == "next_to_original" and src is not None:
        target = Path(src).parent
    else:
        target = Path(custom_dir) if custom_dir else Path.home() / "Documents"
    target.mkdir(parents=True, exist_ok=True)
    return target


def deliver(staged: Path, dest_dir: Path) -> Path:
    """Move a staged output (file or folder) into ``dest_dir`` without overwriting anything."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = unique_path(dest_dir, staged.name)
    shutil.move(str(staged), str(final))
    return final


def path_size(path: Path) -> int:
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return path.stat().st_size
