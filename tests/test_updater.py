"""In-app updater: version logic, release parsing, install detection, verified downloads and the helper
scripts that replace the installed version (run for real against temporary folders)."""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

from docuflow import UPDATE_REPO, __version__
from docuflow.core import updater
from docuflow.core.updater import Install, Release, Source, UpdateError

NEW = "99.0.0"


# ----------------------------------------------------------------------------- versions
@pytest.mark.parametrize("a,b", [("1.0.1", "1.0.0"), ("1.1.0", "1.0.9"), ("2.0.0", "1.99.99"), ("v1.2.0", "1.1.0"),
                                 ("1.0.0", "1.0.0-rc.1"), ("1.0.0-rc.2", "1.0.0-rc.1"), ("1.0.0-rc.10", "1.0.0-rc.9"),
                                 ("1.0.0-beta", "1.0.0-alpha"), ("1.0.0-alpha.1", "1.0.0-alpha")])
def test_version_ordering(a, b):
    assert updater.is_newer(a, b)
    assert not updater.is_newer(b, a)


def test_version_rejects_garbage():
    assert not updater.is_newer("latest", "1.0.0")
    assert not updater.is_newer("1.0", "0.1.0")
    assert not updater.is_newer("1.0.0", "1.0.0")
    with pytest.raises(ValueError):
        updater.parse_version("01.0.0")


# ----------------------------------------------------------------------------- releases
def _release_json(version=NEW, base="https://github.com", **extra):
    names = [f"Docuflow-{version}-{s}" for s in updater.ASSET_SUFFIXES.values()] + ["SHA256SUMS.txt"]
    data = {"tag_name": f"v{version}", "draft": False, "prerelease": False, "body": "## Changes\n- things",
            "html_url": f"https://github.com/{UPDATE_REPO}/releases/tag/v{version}", "published_at": "2026-12-01",
            "assets": [{"name": n, "size": 123, "state": "uploaded",
                        "browser_download_url": f"{base}/{UPDATE_REPO}/releases/download/v{version}/{n}"} for n in names]}
    data.update(extra)
    return data


def test_parse_release_and_asset_selection():
    rel = updater.parse_release(_release_json())
    assert rel.version == NEW and rel.tag == f"v{NEW}"
    assert rel.asset_for("windows-setup").name == f"Docuflow-{NEW}-windows-x64-setup.exe"
    assert rel.asset_for("linux-appimage").name.endswith(".AppImage")
    assert rel.asset_for("unknown") is None
    assert "SHA256SUMS.txt" in rel.assets


def test_parse_release_drops_assets_outside_github():
    data = _release_json()
    data["assets"][0]["browser_download_url"] = "https://evil.example.com/Docuflow-setup.exe"
    data["assets"][1]["browser_download_url"] = "http://github.com/x"  # not HTTPS
    rel = updater.parse_release(data)
    assert len(rel.assets) == len(data["assets"]) - 2


@pytest.mark.parametrize("extra", [{"draft": True}, {"prerelease": True}, {"tag_name": "nightly"}])
def test_parse_release_rejects_unstable(extra):
    with pytest.raises(UpdateError):
        updater.parse_release(_release_json(**extra))


def test_parse_checksums():
    h = "a" * 64
    sums = updater.parse_checksums(f"{h}  Docuflow-1.0.0-linux-x64.deb\n{'B' * 64} *file two.zip\nnot a line\n")
    assert sums == {"Docuflow-1.0.0-linux-x64.deb": h, "file two.zip": "b" * 64}


def test_source_url_policy():
    src = Source()
    src.check_url("https://github.com/a/b/releases/download/v1/x")
    src.check_url("https://release-assets.githubusercontent.com/x")
    for bad in ("http://github.com/x", "https://github.com.evil.io/x", "https://example.com/x", "file:///etc/passwd"):
        with pytest.raises(UpdateError):
            src.check_url(bad)


# ----------------------------------------------------------------------------- install detection
def test_detect_source_checkout():
    inst = updater.detect_install(frozen=False)
    assert inst.kind == updater.SOURCE and not inst.can_apply and inst.asset_key is None


def test_detect_windows(tmp_path):
    local = tmp_path / "Local"
    app = local / "Programs" / "Docuflow"
    app.mkdir(parents=True)
    exe = app / "Docuflow.exe"
    exe.touch()
    inst = updater.detect_install(str(exe), True, "win32", "AMD64", {"LOCALAPPDATA": str(local)})
    assert (inst.kind, inst.asset_key) == (updater.WINDOWS_PORTABLE, "windows-portable") and inst.can_apply
    (app / "unins000.exe").touch()
    inst = updater.detect_install(str(exe), True, "win32", "AMD64", {"LOCALAPPDATA": str(local)})
    assert (inst.kind, inst.asset_key, inst.all_users) == (updater.WINDOWS_INSTALLER, "windows-setup", False)
    inst = updater.detect_install(str(exe), True, "win32", "AMD64", {"LOCALAPPDATA": str(tmp_path / "other")})
    assert inst.all_users


def test_detect_macos(tmp_path):
    app = tmp_path / "Applications" / "Docuflow.app"
    exe = app / "Contents" / "MacOS" / "Docuflow"
    exe.parent.mkdir(parents=True)
    exe.touch()
    inst = updater.detect_install(str(exe), True, "darwin", "arm64", {})
    assert (inst.kind, inst.asset_key, inst.target) == (updater.MACOS_APP, "macos-arm64", app) and inst.can_apply
    assert updater.detect_install(str(exe), True, "darwin", "x86_64", {}).asset_key == "macos-x64"
    moved = updater.detect_install("/private/var/folders/x/AppTranslocation/y/Docuflow.app/Contents/MacOS/Docuflow",
                                   True, "darwin", "arm64", {})
    assert not moved.can_apply and "Applications" in moved.reason


def test_detect_linux(tmp_path):
    folder = tmp_path / "Docuflow-1.0.0-linux-x64"
    folder.mkdir()
    exe = folder / "Docuflow"
    exe.touch()
    image = tmp_path / "Docuflow-1.0.0-linux-x64.AppImage"
    image.touch()
    inst = updater.detect_install(str(exe), True, "linux", "x86_64", {"APPIMAGE": str(image)})
    assert (inst.kind, inst.target, inst.can_apply) == (updater.APPIMAGE, image, True)
    inst = updater.detect_install(str(exe), True, "linux", "x86_64", {})
    assert (inst.kind, inst.asset_key, inst.can_apply) == (updater.LINUX_TAR, "linux-tar", True)
    inst = updater.detect_install(str(exe), True, "linux", "aarch64", {})
    assert inst.asset_key is None and not inst.can_apply


# ----------------------------------------------------------------------------- downloads (local server)
class _Server:
    """Serves a fake GitHub: /api/repos/<repo>/releases/latest, assets under /dl/, optional redirect."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.latest: dict | None = None
        self.redirect_to: str | None = None
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/api/repos/"):
                    if outer.latest is None:
                        return self._send(404, b'{"message": "Not Found"}')
                    return self._send(200, json.dumps(outer.latest).encode())
                if self.path.startswith("/redirect/") and outer.redirect_to:
                    self.send_response(302)
                    self.send_header("Location", outer.redirect_to)
                    self.end_headers()
                    return
                name = self.path.rsplit("/", 1)[-1]
                if name in outer.files:
                    return self._send(200, outer.files[name])
                self._send(404, b"missing")

            def _send(self, code, body):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.source = Source(api_base=f"{self.base}/api", hosts=("127.0.0.1",), https_only=False)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def publish(self, payloads: dict[str, bytes], version=NEW, sums: dict[str, bytes] | None = None):
        self.files = dict(payloads)
        lines = [f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in (sums or payloads).items()]
        self.files["SHA256SUMS.txt"] = "".join(lines).encode()
        self.latest = {"tag_name": f"v{version}", "body": "notes", "html_url": f"{self.base}/rel",
                       "assets": [{"name": n, "size": len(b), "browser_download_url": f"{self.base}/dl/{n}"}
                                  for n, b in self.files.items()]}
        return updater.parse_release(self.latest, self.source)


@pytest.fixture
def server():
    s = _Server()
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


def _install(kind=updater.LINUX_TAR, key="linux-tar", target=None, exe=None):
    return Install(kind, key, target, exe, True)


def test_check_latest(server):
    assert updater.check_latest(server.source) is None  # repository without releases
    server.publish({f"Docuflow-{NEW}-linux-x64.tar.gz": b"x"})
    rel = updater.check_latest(server.source)
    assert rel.version == NEW and updater.is_newer(rel.version, __version__)


def test_download_verifies_checksum_and_reports_progress(server, tmp_path):
    payload = os.urandom(300_000)
    rel = server.publish({f"Docuflow-{NEW}-linux-x64.tar.gz": payload})
    seen = []
    out = updater.download_update(rel, _install(), tmp_path, progress=lambda d, t: seen.append((d, t)),
                                  source=server.source)
    assert out.read_bytes() == payload
    assert seen[-1] == (len(payload), len(payload))
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_tampered_file(server, tmp_path):
    name = f"Docuflow-{NEW}-linux-x64.tar.gz"
    rel = server.publish({name: b"evil" * 1000}, sums={name: b"good" * 1000})
    with pytest.raises(UpdateError, match="checksum"):
        updater.download_update(rel, _install(), tmp_path, source=server.source)
    assert not any(tmp_path.iterdir())


def test_download_rejects_size_mismatch_and_missing_checksums(server, tmp_path):
    name = f"Docuflow-{NEW}-linux-x64.tar.gz"
    rel = server.publish({name: b"abc" * 100})
    rel.assets[name].size = 10
    with pytest.raises(UpdateError, match="larger"):
        updater.download_update(rel, _install(), tmp_path, source=server.source)
    del rel.assets["SHA256SUMS.txt"]
    with pytest.raises(UpdateError, match="SHA256SUMS"):
        updater.download_update(rel, _install(), tmp_path, source=server.source)
    with pytest.raises(UpdateError, match="no Windows"):
        updater.download_update(rel, _install(updater.WINDOWS_INSTALLER, "windows-setup"), tmp_path,
                                source=server.source)


def test_download_can_be_cancelled(server, tmp_path):
    rel = server.publish({f"Docuflow-{NEW}-linux-x64.tar.gz": os.urandom(500_000)})
    cancel = threading.Event()
    with pytest.raises(updater.UpdateCancelled):
        updater.download_update(rel, _install(), tmp_path, progress=lambda d, t: cancel.set(), cancel=cancel,
                                source=server.source)
    assert not any(tmp_path.iterdir())


def test_redirect_outside_allowed_hosts_is_refused(server, tmp_path):
    name = f"Docuflow-{NEW}-linux-x64.tar.gz"
    rel = server.publish({name: b"x" * 10})
    server.redirect_to = "http://localhost:1/elsewhere"  # 'localhost' is not in the allowed hosts
    rel.assets[name].url = f"{server.base}/redirect/{name}"
    with pytest.raises(UpdateError, match="outside GitHub"):
        updater.download_update(rel, _install(), tmp_path, source=server.source)


# ----------------------------------------------------------------------------- applying updates
def _rel(version=NEW):
    return Release(version, f"v{version}", "", "")


def _old_app(folder: Path, exe_name: str):
    (folder / "_internal" / "old").mkdir(parents=True)
    (folder / "_internal" / "old" / "lib.txt").write_text("old")
    (folder / exe_name).write_text("old exe")
    (folder / "user-note.txt").write_text("keep me")


def _new_tree(root: Path, exe_name: str):
    top = root / f"Docuflow-{NEW}"
    (top / "_internal" / "new").mkdir(parents=True)
    (top / "_internal" / "new" / "lib.txt").write_text("new")
    (top / exe_name).write_text("new exe")
    return top


def _check_replaced(folder: Path, exe_name: str):
    assert (folder / exe_name).read_text() == "new exe"
    assert (folder / "_internal" / "new" / "lib.txt").read_text() == "new"
    assert not (folder / "_internal" / "old").exists()  # no mix of old and new libraries
    assert (folder / "user-note.txt").read_text() == "keep me"
    assert not (folder / "_internal.old").exists() and not (folder / f"{exe_name}.old").exists()


def _run_plan(plan: updater.Plan):
    r = subprocess.run(plan.argv,
                       capture_output=True, text=True, timeout=120, env=updater.child_env())
    assert r.returncode == 0, r.stdout + r.stderr
    return plan.log_file.read_text(encoding="utf-8", errors="replace")


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell helper")
def test_apply_windows_portable(tmp_path):
    app = tmp_path / "Docuflow"
    _old_app(app, "Docuflow.exe")
    work = tmp_path / "updates"
    work.mkdir()
    package = work / f"Docuflow-{NEW}-windows-x64-portable.zip"
    src = _new_tree(tmp_path / "build", "Docuflow.exe")
    with zipfile.ZipFile(package, "w") as z:
        for f in src.rglob("*"):
            z.write(f, Path("Docuflow") / f.relative_to(src))
    inst = Install(updater.WINDOWS_PORTABLE, "windows-portable", app, app / "Docuflow.exe", True)
    plan = updater.prepare_update(package, inst, _rel(), pid=_dead_pid(), work=work, relaunch=False)
    assert not package.exists()
    log = _run_plan(plan)
    assert "files replaced" in log, log
    _check_replaced(app, "Docuflow.exe")
    assert not (work / f"staged-{NEW}").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell helper")
def test_apply_windows_installer_runs_setup_silently(tmp_path):
    app = tmp_path / "Programs" / "Docuflow"
    app.mkdir(parents=True)
    work = tmp_path / "updates"
    work.mkdir()
    record = tmp_path / "args.txt"
    setup = work / "setup.cmd"  # stands in for Docuflow-<v>-windows-x64-setup.exe
    setup.write_text(f'@echo %* > "{record}"\r\n@exit /b 0\r\n')
    inst = Install(updater.WINDOWS_INSTALLER, "windows-setup", app, app / "Docuflow.exe", True)
    plan = updater.prepare_update(setup, inst, _rel(), pid=_dead_pid(), work=work, relaunch=False)
    log = _run_plan(plan)
    assert "installer exit code 0" in log, log
    args = record.read_text()
    for flag in ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f'/DIR="{app}"'):
        assert flag in args
    assert not setup.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell helper")
def test_apply_linux_tarball(tmp_path):
    app = tmp_path / "Docuflow-1.0.0-linux-x64"
    _old_app(app, "Docuflow")
    work = tmp_path / "updates"
    work.mkdir()
    src = _new_tree(tmp_path / "build", "Docuflow")
    package = work / f"Docuflow-{NEW}-linux-x64.tar.gz"
    with tarfile.open(package, "w:gz") as t:
        t.add(src, arcname=f"Docuflow-{NEW}-linux-x64")
    inst = Install(updater.LINUX_TAR, "linux-tar", app, app / "Docuflow", True)
    plan = updater.prepare_update(package, inst, _rel(), pid=_dead_pid(), work=work, relaunch=False)
    log = _run_plan(plan)
    assert "files replaced" in log, log
    _check_replaced(app, "Docuflow")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file semantics")
def test_apply_appimage_renames_versioned_file(tmp_path):
    old = tmp_path / f"Docuflow-{__version__}-linux-x64.AppImage"
    old.write_bytes(b"old")
    work = tmp_path / "updates"
    work.mkdir()
    package = work / f"Docuflow-{NEW}-linux-x64.AppImage"
    package.write_bytes(b"new")
    inst = Install(updater.APPIMAGE, "linux-appimage", old, old, True)
    plan = updater.prepare_update(package, inst, _rel(), pid=_dead_pid(), work=work, relaunch=False)
    new = tmp_path / f"Docuflow-{NEW}-linux-x64.AppImage"
    assert new.read_bytes() == b"new" and os.access(new, os.X_OK) and not old.exists()
    assert "AppImage replaced" in _run_plan(plan)


def test_unsafe_archive_is_rejected(tmp_path):
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("../escape.txt", "x")
    with pytest.raises(UpdateError):
        updater._safe_extract_zip(bad_zip, tmp_path / "out")
    bad_tar = tmp_path / "bad.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as t:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(UpdateError):
        updater._safe_extract_tar(bad_tar, tmp_path / "out2")
    assert not (tmp_path / "escape.txt").exists()


def test_cannot_apply_when_not_supported(tmp_path):
    inst = Install(updater.SOURCE, None, None, None, False, "from source")
    with pytest.raises(UpdateError, match="from source"):
        updater.prepare_update(tmp_path / "x", inst, _rel())


def test_child_env_resets_frozen_state():
    env = updater.child_env({"PATH": "p", "_PYI_APPLICATION_HOME_DIR": "x", "APPIMAGE": "/a", "APPDIR": "/b",
                             "LD_LIBRARY_PATH": "/bundle", "LD_LIBRARY_PATH_ORIG": "/usr/lib"})
    assert env["PATH"] == "p" and env["LD_LIBRARY_PATH"] == "/usr/lib"
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert not {"_PYI_APPLICATION_HOME_DIR", "APPIMAGE", "APPDIR", "LD_LIBRARY_PATH_ORIG"} & set(env)
