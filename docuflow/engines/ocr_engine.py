"""Tesseract OCR wrapper (local executable, invoked with argument lists)."""
from __future__ import annotations

from pathlib import Path

from docuflow.core.dependency_manager import deps
from docuflow.core.errors import DependencyMissing, ProcessingError

LANG_NAMES = {
    "eng": "English", "deu": "German", "fra": "French", "spa": "Spanish", "ita": "Italian", "por": "Portuguese",
    "nld": "Dutch", "pol": "Polish", "rus": "Russian", "ukr": "Ukrainian", "tur": "Turkish", "ara": "Arabic",
    "hin": "Hindi", "ben": "Bengali", "tam": "Tamil", "tel": "Telugu", "mar": "Marathi", "guj": "Gujarati",
    "kan": "Kannada", "mal": "Malayalam", "pan": "Punjabi", "urd": "Urdu", "chi_sim": "Chinese (Simplified)",
    "chi_tra": "Chinese (Traditional)", "jpn": "Japanese", "kor": "Korean", "swe": "Swedish", "nor": "Norwegian",
    "dan": "Danish", "fin": "Finnish", "ces": "Czech", "ell": "Greek", "heb": "Hebrew", "hun": "Hungarian",
    "ron": "Romanian", "vie": "Vietnamese", "tha": "Thai", "ind": "Indonesian",
}

TESSDATA_URL = "https://github.com/tesseract-ocr/tessdata_fast"


def tesseract_exe() -> str:
    info = deps().get("tesseract")
    if not info.available:
        from docuflow.core.dependency_manager import hint
        raise DependencyMissing(f"Tesseract OCR is not installed. Install it ({hint('tesseract')}) "
                                "or set its path in Settings > Processing engines.")
    return info.path


def installed_languages() -> list[str]:
    info = deps().get("tesseract")
    return list(info.extra.get("languages", [])) if info.available else []


def language_choices() -> list[tuple[str, str]]:
    return [(code, f"{LANG_NAMES.get(code, code)} ({code})") for code in installed_languages()]


def check_languages(langs: str) -> str:
    """Validate a '+'-joined language spec against the installed packs."""
    wanted = [l for l in (langs or "eng").split("+") if l]
    have = set(installed_languages())
    missing = [l for l in wanted if l not in have]
    if missing:
        tessdata = Path(tesseract_exe()).parent / "tessdata"
        raise ProcessingError(
            f"OCR language pack not installed: {', '.join(missing)}. Download "
            f"{', '.join(m + '.traineddata' for m in missing)} from {TESSDATA_URL} and copy it into {tessdata}, "
            "then rescan dependencies."
        )
    return "+".join(wanted)


def ocr_image(ctx, image: Path, out_base: Path, langs: str, dpi: int, outputs: tuple[str, ...],
              text_only_pdf: bool = False) -> None:
    """Run Tesseract on one image. ``outputs`` is a subset of ('pdf', 'txt')."""
    args = [tesseract_exe(), str(image), str(out_base), "-l", langs, "--dpi", str(int(dpi)), "--psm", "3"]
    if text_only_pdf:
        args += ["-c", "textonly_pdf=1"]
    args += list(outputs)
    ctx.run(args, timeout=900)
    for kind in outputs:
        if not out_base.with_suffix("." + kind).exists():
            raise ProcessingError(f"Tesseract did not produce the expected {kind.upper()} output.")
