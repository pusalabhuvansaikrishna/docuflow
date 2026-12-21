"""Application logging: rotating log file in the app-data folder plus stderr."""
from __future__ import annotations

import logging
import logging.handlers
import sys

from docuflow.config.settings import logs_dir

_configured = False


def setup_logging(level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    try:
        file_handler = logging.handlers.RotatingFileHandler(
            logs_dir() / "docuflow.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError:
        pass
    if sys.stderr is not None:  # windowed builds have no console
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        stream.setLevel(logging.WARNING)
        root.addHandler(stream)
    # Third-party libraries are chatty at INFO.
    for noisy in ("pdf2docx", "PIL", "pikepdf", "fontTools"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
