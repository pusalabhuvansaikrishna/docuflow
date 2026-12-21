"""Update check, dialog and installation flow (the network/installation logic is in core.updater)."""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QMessageBox, QProgressBar, QTextBrowser, QVBoxLayout, QWidget,
)

from docuflow import APP_NAME, __version__
from docuflow.config.settings import settings
from docuflow.core import updater
from docuflow.core.file_manager import human_size
from docuflow.ui.components.widgets import button, label, open_path
from docuflow.ui.workers import TaskThread, active_runners, run_task, start_task

log = logging.getLogger(__name__)

AUTO_CHECK_INTERVAL = 20 * 3600   # seconds; "once a day" with some slack for daily use at similar times
AUTO_CHECK_DELAY_MS = 5000


class _DownloadThread(TaskThread):
    progress = Signal(object, object)  # bytes done, total (ints may exceed 32 bits)


class UpdateDialog(QDialog):
    """Offer -> download (with progress, cancellable) -> restart into the new version."""

    def __init__(self, release: updater.Release, install: updater.Install, parent=None):
        super().__init__(parent)
        self.release, self.install = release, install
        self.cancel_event = threading.Event()
        self.thread: TaskThread | None = None
        self.setWindowTitle("Software update")
        self.setMinimumSize(560, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(label(f"{APP_NAME} {release.version} is available", "cardtitle"))
        lay.addWidget(label(f"You have version {__version__}. The update is downloaded from the project's "
                            f"GitHub releases and checked against its published SHA-256 checksum.", "muted", wrap=True))
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(release.notes or "No release notes.")
        lay.addWidget(notes, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.status = label("", "muted", wrap=True)
        lay.addWidget(self.status)
        if not install.can_apply:
            self.status.setText(f"{install.reason} Download the new version from GitHub instead.")

        row = QHBoxLayout()
        self.skip_btn = button("Skip this version", ghost=True)
        self.skip_btn.clicked.connect(self._skip)
        row.addWidget(self.skip_btn)
        row.addStretch(1)
        self.later_btn = button("Later")
        self.later_btn.clicked.connect(self.reject)
        row.addWidget(self.later_btn)
        self.page_btn = button("Open download page", "external-link")
        self.page_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.page_url)))
        row.addWidget(self.page_btn)
        self.update_btn = button("Update now", "download", primary=True)
        self.update_btn.clicked.connect(self._start_download)
        row.addWidget(self.update_btn)
        self.page_btn.setVisible(not install.can_apply)
        self.update_btn.setVisible(install.can_apply)
        lay.addLayout(row)

    # -------------------------------------------------------------- actions
    def _skip(self):
        settings().set("update_skipped_version", self.release.version)
        self.reject()

    def _set_busy(self, busy: bool):
        self.update_btn.setEnabled(not busy)
        self.skip_btn.setEnabled(not busy)
        self.later_btn.setText("Cancel" if busy else "Later")

    def _start_download(self):
        self.cancel_event.clear()
        self._set_busy(True)
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Downloading…")
        release, install, cancel = self.release, self.install, self.cancel_event

        def work():
            path = updater.download_update(release, install, cancel=cancel,
                                           progress=lambda d, t: thread.progress.emit(d, t))
            if cancel.is_set():
                raise updater.UpdateCancelled("Download cancelled.")
            return updater.prepare_update(path, install, release)

        thread = _DownloadThread(work)
        thread.progress.connect(self._on_progress)
        thread.succeeded.connect(self._ready)
        thread.failed.connect(self._failed)
        self.thread = thread
        start_task(thread)

    def _on_progress(self, done, total):
        if total:
            self.progress.setValue(int(done * 1000 / total))
            self.status.setText(f"Downloading… {human_size(done)} of {human_size(total)}")
            if done >= total:
                self.status.setText("Verifying and preparing the update…")

    def _failed(self, message: str):
        self.thread = None
        self._set_busy(False)
        self.progress.hide()
        if self.cancel_event.is_set():
            self.status.setText("Download cancelled.")
            return
        log.warning("update failed: %s", message)
        self.status.setText(f"The update failed: {message}")
        self.update_btn.setText("Try again")
        self.page_btn.show()

    def _ready(self, plan: updater.Plan):
        self.thread = None
        self.progress.setValue(1000)
        if active_runners():
            QMessageBox.information(self, "Jobs running", "The update is ready. Docuflow restarts when you click "
                                    "Update now again after the running jobs have finished.")
            self._set_busy(False)
            return
        self.status.setText("Restarting to finish the update…")
        settings().set("update_pending", self.release.version)
        try:
            updater.launch_helper(plan)
        except OSError as exc:
            settings().set("update_pending", "")
            self._failed(f"Could not start the update helper: {exc}")
            return
        log.info("update to %s prepared; restarting", self.release.version)
        self.accept()
        QTimer.singleShot(0, _quit_app)

    def reject(self):
        if self.thread is not None:  # Cancel during download: stop it, keep the dialog open
            self.cancel_event.set()
            self.status.setText("Cancelling…")
            return
        super().reject()

    def closeEvent(self, event):
        if self.thread is not None:
            self.cancel_event.set()
            event.ignore()
            return
        super().closeEvent(event)


def _quit_app():
    app = QApplication.instance()
    app.closeAllWindows()
    app.quit()


class UpdateController(QObject):
    """Owns the update check: automatic (at most daily, if enabled) and manual (Settings)."""

    status_changed = Signal(str)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.window = parent
        self.install = updater.detect_install()
        self.checking = False
        self.dialog: UpdateDialog | None = None
        self.last_status = ""
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._on_quit)

    def startup(self):
        """Called once the main window is visible."""
        pending = settings().get("update_pending")
        if pending:
            settings().set("update_pending", "")
            if pending == __version__:
                log.info("updated to %s", __version__)
                QTimer.singleShot(300, lambda: QMessageBox.information(
                    self.window, "Update installed", f"{APP_NAME} has been updated to version {__version__}."))
            elif updater.is_newer(pending):
                QTimer.singleShot(300, self._report_failed_update)
        run_task(updater.cleanup_downloads)
        if settings().get("update_check") and \
                time.time() - float(settings().get("update_last_check") or 0) > AUTO_CHECK_INTERVAL:
            QTimer.singleShot(AUTO_CHECK_DELAY_MS, lambda: self.check(manual=False))

    def _report_failed_update(self):
        box = QMessageBox(QMessageBox.Warning, "Update not installed",
                          f"The update did not complete; {APP_NAME} {__version__} is still installed. You can "
                          "try again from Settings → Updates or download the new version from GitHub.",
                          QMessageBox.Ok, self.window)
        log_btn = box.addButton("Open update log", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is log_btn:
            open_path(updater.updates_dir() / "update.log")

    def _set_status(self, text: str):
        self.last_status = text
        self.status_changed.emit(text)

    def check(self, manual: bool = True):
        if self.checking or (self.dialog is not None and self.dialog.isVisible()):
            if self.dialog is not None:
                self.dialog.raise_()
            return
        self.checking = True
        self._set_status("Checking GitHub for updates…")

        def done(release):
            self.checking = False
            settings().set("update_last_check", time.time())
            if release is None or not updater.is_newer(release.version):
                self._set_status(f"Docuflow {__version__} is the latest version.")
                if manual:
                    QMessageBox.information(self.window, "No update available",
                                            f"You are using the latest version of {APP_NAME} ({__version__}).")
                return
            self._set_status(f"Version {release.version} is available.")
            if not manual and release.version == settings().get("update_skipped_version"):
                log.info("update %s available but skipped by the user", release.version)
                return
            self.dialog = UpdateDialog(release, self.install, self.window)
            self.dialog.setAttribute(Qt.WA_DeleteOnClose)
            self.dialog.destroyed.connect(lambda: setattr(self, "dialog", None))
            self.dialog.open()

        def failed(message):
            self.checking = False
            log.info("update check failed: %s", message)
            self._set_status(f"Could not check for updates: {message}")
            if manual:
                QMessageBox.warning(self.window, "Update check failed", message)

        run_task(updater.check_latest, done, failed)

    def _on_quit(self):
        if self.dialog is not None:
            self.dialog.cancel_event.set()


def install_summary() -> str:
    inst = updater.detect_install()
    if inst.kind == updater.SOURCE:
        return "Running from source code; updates are not installed automatically."
    where = f" · {inst.target}" if inst.target else ""
    return f"{inst.label}{where}"
