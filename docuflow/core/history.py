"""Recent operations, favourite tools and recent output files (local JSON)."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from docuflow.config.settings import app_data_dir

MAX_RECENT_FILES = 200
MAX_RECENT_OPS = 12


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or (app_data_dir() / "history.json")
        self._lock = threading.RLock()
        self.data = {"recent_ops": [], "favourites": [], "recent_files": []}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for k in self.data:
                if isinstance(raw.get(k), list):
                    self.data[k] = raw[k]
        except (OSError, ValueError):
            pass

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # operations
    def record_op(self, op_id: str):
        with self._lock:
            ops = [o for o in self.data["recent_ops"] if o != op_id]
            self.data["recent_ops"] = [op_id] + ops[: MAX_RECENT_OPS - 1]
            self._save()

    def recent_ops(self) -> list[str]:
        return list(self.data["recent_ops"])

    def favourites(self) -> list[str]:
        return list(self.data["favourites"])

    def is_favourite(self, op_id: str) -> bool:
        return op_id in self.data["favourites"]

    def toggle_favourite(self, op_id: str) -> bool:
        with self._lock:
            favs = self.data["favourites"]
            if op_id in favs:
                favs.remove(op_id)
                state = False
            else:
                favs.append(op_id)
                state = True
            self._save()
            return state

    # files
    def record_output(self, path: Path, op_name: str, source: Path | None = None):
        with self._lock:
            entry = {"path": str(path), "op": op_name, "time": time.time(),
                     "source": str(source) if source else ""}
            files = [f for f in self.data["recent_files"] if f.get("path") != str(path)]
            self.data["recent_files"] = [entry] + files[: MAX_RECENT_FILES - 1]
            self._save()

    def recent_files(self) -> list[dict]:
        return list(self.data["recent_files"])

    def remove_file(self, path: str):
        with self._lock:
            self.data["recent_files"] = [f for f in self.data["recent_files"] if f.get("path") != path]
            self._save()

    def clear_files(self):
        with self._lock:
            self.data["recent_files"] = []
            self._save()


_history: History | None = None


def history() -> History:
    global _history
    if _history is None:
        _history = History()
    return _history
