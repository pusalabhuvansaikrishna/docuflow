"""My Signatures: a local signature library.

Uses the same storage approach as the rest of Docuflow (JSON in the per-user app data folder, atomic
writes). Each signature is one file ``signatures/<id>.json``. On POSIX the folder is created 0700 and
files 0600; on Windows the per-user %LOCALAPPDATA% folder already restricts access to the user.
Nothing is ever served over a URL or sent anywhere, and signature contents are never logged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from docuflow.config.settings import app_data_dir
from docuflow.signatures.model import SavedSignature, SignatureArt, SignatureStyle

log = logging.getLogger(__name__)
_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_NAME = 80


class SignatureNotFound(KeyError):
    pass


class SignatureLibrary:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or (app_data_dir() / "signatures")
        self.folder.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(self.folder, 0o700)
            except OSError:
                pass
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, SavedSignature]] = {}
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------ helpers
    def _path(self, sig_id: str) -> Path:
        if not _ID.match(sig_id or ""):
            raise SignatureNotFound(sig_id)
        return self.folder / f"{sig_id}.json"

    def _write(self, sig: SavedSignature) -> None:
        path = self._path(sig.id)
        tmp = path.with_suffix(".tmp")
        data = json.dumps(sig.to_dict(), separators=(",", ":"))
        if sys.platform != "win32":
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
        else:
            tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, path)

    def _read(self, path: Path) -> SavedSignature | None:
        try:
            mtime = path.stat().st_mtime
            cached = self._cache.get(path.stem)
            if cached and cached[0] == mtime:
                return cached[1]
            sig = SavedSignature.from_dict(json.loads(path.read_text(encoding="utf-8")))
            if sig.id != path.stem:
                raise ValueError("id mismatch")
            self._cache[path.stem] = (mtime, sig)
            return sig
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("skipping unreadable signature record %s (%s)", path.name, type(exc).__name__)
            return None

    def _notify(self) -> None:
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:  # a listener must never break storage
                log.exception("signature library listener failed")

    def subscribe(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def unsubscribe(self, fn: Callable[[], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    @staticmethod
    def _clean_name(name: str) -> str:
        name = " ".join((name or "").split())[:MAX_NAME]
        if not name:
            raise ValueError("Enter a name for the signature.")
        return name

    # ------------------------------------------------------------ queries
    def list(self, query: str = "") -> list[SavedSignature]:
        with self._lock:
            sigs = [s for s in (self._read(p) for p in self.folder.glob("*.json") if _ID.match(p.stem)) if s]
        q = (query or "").strip().casefold()
        if q:
            sigs = [s for s in sigs if q in s.name.casefold() or q in s.input_name.casefold()
                    or q in s.initials.casefold() or q in s.mode]
        return sorted(sigs, key=lambda s: s.updated, reverse=True)

    def get(self, sig_id: str) -> SavedSignature:
        with self._lock:
            path = self._path(sig_id)
            sig = self._read(path) if path.exists() else None
        if sig is None:
            raise SignatureNotFound(sig_id)
        return sig

    def __len__(self) -> int:
        return len(self.list())

    # ------------------------------------------------------------ changes
    def create(self, name: str, art: SignatureArt, *, mode: str = "name", input_name: str = "", initials: str = "",
               style: SignatureStyle | None = None, params: dict | None = None) -> SavedSignature:
        if art.is_empty():
            raise ValueError("The signature is empty.")
        if mode not in SavedSignature.MODES:
            raise ValueError(f"Unknown signature mode {mode!r}.")
        style = (style or SignatureStyle()).validated()
        now = time.time()
        sig = SavedSignature(id=SavedSignature.new_id(), name=self._clean_name(name), art=art.normalized(), mode=mode,
                             input_name=input_name.strip()[:MAX_NAME], initials=initials.strip()[:8], style=style,
                             original_style=style, params=dict(params or {}), created=now, updated=now)
        with self._lock:
            self._write(sig)
        log.info("signature saved (%s)", sig.id)
        self._notify()
        return sig

    def update(self, sig_id: str, *, name: str | None = None, style: SignatureStyle | None = None) -> SavedSignature:
        with self._lock:
            sig = self.get(sig_id)
            if name is not None:
                sig.name = self._clean_name(name)
            if style is not None:
                sig.style = style.validated()
            sig.updated = time.time()
            self._write(sig)
            self._cache.pop(sig_id, None)
        self._notify()
        return sig

    def rename(self, sig_id: str, name: str) -> SavedSignature:
        return self.update(sig_id, name=name)

    def delete(self, sig_id: str) -> None:
        with self._lock:
            path = self._path(sig_id)
            if not path.exists():
                raise SignatureNotFound(sig_id)
            path.unlink()
            self._cache.pop(sig_id, None)
        log.info("signature deleted (%s)", sig_id)
        self._notify()


_library: SignatureLibrary | None = None


def library() -> SignatureLibrary:
    global _library
    if _library is None:
        _library = SignatureLibrary()
    return _library
