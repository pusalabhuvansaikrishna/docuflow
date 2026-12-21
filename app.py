"""Docuflow entry point.

    python app.py              start the desktop application
    python app.py --selftest   check that all components import and engines are detected
"""
from __future__ import annotations

import sys
import warnings


def _attach_std_streams() -> None:
    """Windowed (no-console) builds start with sys.stdout/stderr = None even when the parent
    passed pipes. Re-open the inherited OS handles so the worker protocol can be written."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    import os
    if sys.platform != "win32":  # POSIX: fds 1/2 are inherited from the parent as-is
        for attr, fd in (("stdout", 1), ("stderr", 2)):
            if getattr(sys, attr) is None:
                try:
                    setattr(sys, attr, os.fdopen(os.dup(fd), "w", encoding="utf-8", buffering=1))
                except OSError:
                    setattr(sys, attr, open(os.devnull, "w"))
        return
    import ctypes
    import msvcrt
    import os
    kernel32 = ctypes.windll.kernel32
    for attr, std_id in (("stdout", -11), ("stderr", -12)):
        if getattr(sys, attr) is not None:
            continue
        handle = kernel32.GetStdHandle(std_id)
        if handle in (0, -1, None):
            setattr(sys, attr, open(os.devnull, "w"))
            continue
        fd = msvcrt.open_osfhandle(handle, os.O_WRONLY)
        setattr(sys, attr, os.fdopen(fd, "w", encoding="utf-8", buffering=1))


def _worker_mode() -> bool:
    """Frozen builds re-launch themselves as out-of-process workers (Office COM, pdf2docx)."""
    if len(sys.argv) > 1 and sys.argv[1] == "--docuflow-worker":
        _attach_std_streams()
        from docuflow.engines.worker_main import main
        sys.exit(main(sys.argv[2:]))
    return False


def _selftest() -> int:
    from docuflow.core.dependency_manager import deps
    from docuflow.tools import registry
    deps().scan()
    print(f"{len(registry.all())} tools registered")
    for t in deps().tools() + deps().packages():
        print(f"  {t.name:22} {t.status:10} {t.version:18} {t.path}")
    # The updater needs a CA bundle (frozen builds cannot use the system's OpenSSL paths).
    from docuflow.core import updater
    try:
        import certifi
        updater.ssl_context()
        print(f"updates: {updater.detect_install().label}, CA bundle {certifi.where()}")
    except Exception as exc:
        print(f"updates: CA bundle missing ({exc})")
        return 1 if getattr(sys, "frozen", False) else 0
    return 0


def main() -> int:
    warnings.filterwarnings("ignore", category=FutureWarning)
    _worker_mode()

    if "--selftest" in sys.argv:
        _attach_std_streams()
    from docuflow.core.logging_config import setup_logging
    setup_logging()
    if "--selftest" in sys.argv:
        return _selftest()

    import logging
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from docuflow import APP_NAME, __version__
    from docuflow.core.file_manager import cleanup_stale_temp

    if sys.platform == "win32":
        try:  # own taskbar group + icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Docuflow.Workstation.{__version__}")
        except Exception:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    from docuflow.ui.theme import app_font, theme
    app.setFont(app_font())
    theme().apply()

    removed = cleanup_stale_temp()
    if removed:
        logging.getLogger(__name__).info("removed %d stale temp entries", removed)

    from docuflow.ui.main_window import MainWindow
    window = MainWindow()
    if sys.platform != "win32":
        # SIGTERM/SIGINT (stop.sh, logout, Ctrl+C) -> close the window normally so running jobs are
        # cancelled and temp files removed. The timer lets Python run signal handlers inside Qt's loop.
        import signal
        from PySide6.QtCore import QTimer
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: QTimer.singleShot(0, app.closeAllWindows))
        heartbeat = QTimer(app)
        heartbeat.timeout.connect(lambda: None)
        heartbeat.start(300)
    window.show()
    window.updates.startup()  # update result of a previous run + the optional daily update check
    code = app.exec()
    # Let background tasks (e.g. the engine scan started at launch) finish before Qt objects are
    # destroyed; a QThread destroyed while running aborts the process.
    from docuflow.ui.workers import wait_for_tasks
    wait_for_tasks()
    return code


if __name__ == "__main__":
    sys.exit(main())
