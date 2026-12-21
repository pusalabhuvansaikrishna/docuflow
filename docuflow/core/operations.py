"""Declarative operation definitions.

An ``Operation`` describes a tool (name, icon, accepted inputs, options) and the service
function that performs it. The UI renders option forms from ``Option`` specs, so adding a
new tool rarely requires UI code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from docuflow.core.job_queue import OpContext


@dataclass
class Option:
    key: str
    label: str
    kind: str = "text"   # choice | int | float | bool | text | password | pages | file | color | langs
    default: Any = None  # value or zero-arg callable (e.g. reads Settings)
    choices: list[tuple[Any, str]] = field(default_factory=list)
    minimum: float = 0
    maximum: float = 100000
    step: float = 1
    suffix: str = ""
    help: str = ""
    placeholder: str = ""
    visible_if: dict[str, tuple] | None = None
    file_filter: str = ""
    required: bool = False

    def default_value(self) -> Any:
        return self.default() if callable(self.default) else self.default


@dataclass
class Operation:
    id: str
    name: str
    category: str
    icon: str
    description: str
    accepts: tuple[str, ...]
    run: Callable[["OpContext", list[Path]], list[Path]] | None
    options: list[Option] = field(default_factory=list)
    mode: str = "per_file"        # per_file: each input is an independent job item; combine: all inputs -> one item
    min_inputs: int = 1
    notes: str = ""               # limitations shown in the UI
    requires: tuple[str, ...] = ()  # informational engine keys, see availability()
    availability: Callable[[], tuple[bool, str]] | None = None
    custom_page: str | None = None  # e.g. "organizer" for tools with a bespoke UI
    keywords: str = ""
    reorderable: bool = False

    @property
    def batchable(self) -> bool:
        return self.mode == "per_file" and self.custom_page is None and self.run is not None

    def check_available(self) -> tuple[bool, str]:
        if self.availability is None:
            return True, ""
        try:
            return self.availability()
        except Exception as exc:  # pragma: no cover - defensive
            return False, str(exc)

    def defaults(self) -> dict[str, Any]:
        return {o.key: o.default_value() for o in self.options}


CATEGORIES: list[tuple[str, str, str, str]] = [
    # key, title, icon, description
    ("pdf", "PDF Tools", "file-text", "Merge, split, compress, convert, edit and secure PDF files."),
    ("image", "Image Tools", "image", "Convert, compress, resize and edit JPG, PNG, WEBP, GIF and more."),
    ("word", "Word Tools", "file-type", "Convert Word documents to and from PDF and text."),
    ("excel", "Excel Tools", "sheet", "Convert spreadsheets to PDF, CSV and back."),
    ("powerpoint", "PowerPoint Tools", "presentation", "Convert presentations to PDF and images."),
]

CATEGORY_COLORS = {
    "pdf": "#E5484D", "image": "#8E4EC6", "word": "#2B6CDF", "excel": "#1F9D55", "powerpoint": "#E5762B",
    "security": "#475467", "ocr": "#0E9384",
}


class Registry:
    def __init__(self):
        self._ops: dict[str, Operation] = {}
        self._extra_cats: dict[str, list[str]] = {}

    def add(self, op: Operation, also_in: tuple[str, ...] = ()) -> Operation:
        if op.id in self._ops:
            raise ValueError(f"duplicate operation id {op.id}")
        self._ops[op.id] = op
        for cat in also_in:
            self._extra_cats.setdefault(cat, []).append(op.id)
        return op

    def get(self, op_id: str) -> Operation | None:
        return self._ops.get(op_id)

    def all(self) -> list[Operation]:
        return list(self._ops.values())

    def in_category(self, cat: str) -> list[Operation]:
        ops = [o for o in self._ops.values() if o.category == cat]
        ops += [self._ops[i] for i in self._extra_cats.get(cat, [])]
        return ops

    def search(self, text: str) -> list[Operation]:
        words = text.lower().split()
        if not words:
            return self.all()
        out = []
        for op in self._ops.values():
            hay = " ".join([op.name, op.description, op.keywords, op.category, " ".join(op.accepts)]).lower()
            if all(w in hay for w in words):
                out.append(op)
        return out
