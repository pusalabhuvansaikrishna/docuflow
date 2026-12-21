"""Input validation: file kinds, extensions and magic-byte signature checks."""
from __future__ import annotations

import zipfile
from pathlib import Path

from docuflow.core.errors import ValidationError

# Extension -> logical kind
EXT_KIND: dict[str, str] = {
    ".pdf": "pdf",
    ".jpg": "image", ".jpeg": "image", ".png": "image", ".webp": "image", ".bmp": "image",
    ".tif": "image", ".tiff": "image", ".gif": "image", ".ico": "image",
    ".doc": "word", ".docx": "word", ".docm": "word", ".odt": "word", ".rtf": "rtf",
    ".xls": "excel", ".xlsx": "excel", ".xlsm": "excel", ".ods": "excel",
    ".ppt": "powerpoint", ".pptx": "powerpoint", ".pptm": "powerpoint", ".odp": "powerpoint",
    ".txt": "text", ".csv": "csv",
}

KIND_LABEL = {
    "pdf": "PDF", "image": "Image", "word": "Word document", "excel": "Excel workbook",
    "powerpoint": "PowerPoint presentation", "text": "Text file", "rtf": "RTF document", "csv": "CSV file",
}

# Extensions that must match a specific signature family.
_IMAGE_SIGS = {
    ".jpg": {"jpeg"}, ".jpeg": {"jpeg"}, ".png": {"png"}, ".gif": {"gif"}, ".webp": {"webp"},
    ".bmp": {"bmp"}, ".tif": {"tiff"}, ".tiff": {"tiff"}, ".ico": {"ico", "png"},
}
_OOXML_PART = {
    ".docx": "word/", ".docm": "word/", ".xlsx": "xl/", ".xlsm": "xl/", ".pptx": "ppt/", ".pptm": "ppt/",
}
_ODF = {".odt", ".ods", ".odp"}
_OLE = {".doc", ".xls", ".ppt"}


def sniff(path: Path) -> str | None:
    """Identify a file family from its leading bytes."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(2048)
    except OSError:
        return None
    if not head:
        return "empty"
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        return "tiff"
    if head[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if head.lstrip(b"\xef\xbb\xbf")[:5] == b"{\\rtf":
        return "rtf"
    if head.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" not in head:
        return "text"
    return "binary"


def kind_of(path: Path) -> str | None:
    return EXT_KIND.get(path.suffix.lower())


def validate_file(path: Path | str, accepts: tuple[str, ...] | list[str]) -> str:
    """Validate an input file and return its kind. Raises ValidationError."""
    path = Path(path)
    if not path.exists():
        raise ValidationError(f"{path.name}: file not found.")
    if not path.is_file():
        raise ValidationError(f"{path.name}: not a regular file.")
    ext = path.suffix.lower()
    kind = EXT_KIND.get(ext)
    if kind is None or kind not in accepts:
        allowed = ", ".join(sorted({KIND_LABEL[k] for k in accepts}))
        raise ValidationError(f"{path.name}: unsupported file type. Accepted: {allowed}.")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValidationError(f"{path.name}: cannot read file ({exc}).") from exc
    if size == 0:
        raise ValidationError(f"{path.name}: the file is empty.")

    sig = sniff(path)
    bad = ValidationError(f"{path.name}: the file content does not match its extension (corrupted or mislabeled).")
    if kind == "pdf":
        if sig != "pdf":
            raise bad
    elif kind == "image":
        if sig not in _IMAGE_SIGS[ext]:
            raise bad
    elif ext in _OOXML_PART or ext in _ODF:
        if sig == "ole" and ext in _OOXML_PART:
            raise ValidationError(f"{path.name}: the document is password-protected (encrypted). "
                                  "Remove the password in Office first.")
        if sig != "zip":
            raise bad
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValidationError(f"{path.name}: the document archive is damaged.") from exc
        if ext in _OOXML_PART:
            part = _OOXML_PART[ext]
            if "[Content_Types].xml" not in names or not any(n.startswith(part) for n in names):
                raise bad
        elif "mimetype" not in names:
            raise bad
    elif ext in _OLE:
        # Legacy Office files; Word also writes RTF/HTML with a .doc extension.
        if sig not in ("ole", "rtf", "text"):
            raise bad
    elif kind == "rtf":
        if sig != "rtf":
            raise bad
    elif kind in ("text", "csv"):
        if sig not in ("text", "rtf"):
            raise ValidationError(f"{path.name}: does not look like a text file.")
    return kind


def accepted_extensions(accepts: tuple[str, ...] | list[str]) -> list[str]:
    return sorted(ext for ext, kind in EXT_KIND.items() if kind in accepts)


def file_dialog_filter(accepts: tuple[str, ...] | list[str]) -> str:
    exts = " ".join(f"*{e}" for e in accepted_extensions(accepts))
    label = ", ".join(KIND_LABEL[k] for k in accepts)
    return f"{label} ({exts});;All files (*.*)"
