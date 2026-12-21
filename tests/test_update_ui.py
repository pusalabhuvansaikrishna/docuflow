"""Update dialog and controller (offscreen; GitHub is replaced by a fake release)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from docuflow.config.settings import settings
from docuflow.core import updater
from docuflow.ui import updates
from docuflow.ui.workers import wait_for_tasks

NEW = "99.0.0"


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    yield a
    wait_for_tasks()


@pytest.fixture
def window(app):
    w = QWidget()
    yield w
    wait_for_tasks()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


def _release(version=NEW):
    return updater.Release(version, f"v{version}", "## What's new\n- Faster", "https://github.com/x/y/releases/tag/v1")


def _wait(app, cond, ms=5000):
    import time
    end = time.monotonic() + ms / 1000
    while not cond() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return cond()


def test_automatic_check_opens_dialog_and_skip_is_remembered(app, window, monkeypatch):
    monkeypatch.setattr(updater, "check_latest", lambda *a, **k: _release())
    settings().set("update_skipped_version", "")
    ctl = updates.UpdateController(window)
    statuses = []
    ctl.status_changed.connect(statuses.append)
    ctl.check(manual=False)
    assert _wait(app, lambda: ctl.dialog is not None)
    dlg = ctl.dialog
    assert f"{NEW} is available" in statuses[-1]
    # running from source: no automatic install, offer the download page instead
    assert not dlg.update_btn.isVisibleTo(dlg) and dlg.page_btn.isVisibleTo(dlg)
    assert settings().get("update_last_check") > 0
    dlg.skip_btn.click()
    assert settings().get("update_skipped_version") == NEW

    ctl.dialog = None
    ctl.check(manual=False)  # a skipped version is not offered again automatically
    assert _wait(app, lambda: not ctl.checking)
    assert ctl.dialog is None
    settings().set("update_skipped_version", "")


def test_no_update_and_failure_states(app, window, monkeypatch):
    ctl = updates.UpdateController(window)
    monkeypatch.setattr(updater, "check_latest", lambda *a, **k: _release(updates.__version__))
    ctl.check(manual=False)
    assert _wait(app, lambda: not ctl.checking)
    assert "latest version" in ctl.last_status and ctl.dialog is None

    def boom(*a, **k):
        raise updater.UpdateError("Could not reach GitHub: offline")
    monkeypatch.setattr(updater, "check_latest", boom)
    ctl.check(manual=False)
    assert _wait(app, lambda: not ctl.checking)
    assert "offline" in ctl.last_status


def test_download_failure_is_reported_in_dialog(app, window, monkeypatch):
    inst = updater.Install(updater.LINUX_TAR, "linux-tar", None, None, True)

    def fail(*a, **k):
        raise updater.UpdateError("The downloaded file does not match its published SHA-256 checksum.")
    monkeypatch.setattr(updater, "download_update", fail)
    dlg = updates.UpdateDialog(_release(), inst, window)
    assert dlg.update_btn.isVisibleTo(dlg)
    dlg.update_btn.click()
    assert _wait(app, lambda: dlg.thread is None)
    assert "checksum" in dlg.status.text() and dlg.update_btn.text() == "Try again"
    dlg.close()
