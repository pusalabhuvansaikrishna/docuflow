"""In-app updates from the project's GitHub Releases (no other source is ever contacted).

Flow:
  1. check_latest()     GET https://api.github.com/repos/<UPDATE_REPO>/releases/latest (stable releases only)
  2. detect_install()   how this copy was installed (Windows installer / portable, macOS app, AppImage,
                        Debian package, tarball, source checkout) and therefore which release asset fits
  3. download_update()  downloads that asset from github.com over HTTPS and checks its SHA-256 against the
                        release's SHA256SUMS.txt (and its size against the GitHub API)
  4. prepare_update() + launch_helper()
                        stages the new version, then starts a small helper script that waits for Docuflow to
                        exit, installs the new version in place and starts it again

Nothing is sent to GitHub except the HTTP requests themselves (User-Agent "Docuflow/<version>"); no
identifiers, settings or file information. Only release metadata and the installer files are downloaded.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from docuflow import APP_NAME, UPDATE_REPO, __version__

log = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
CHECKSUMS_NAME = "SHA256SUMS.txt"
TIMEOUT = 30
# Release downloads start at github.com and are redirected to GitHub's asset storage.
GITHUB_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com",
                "release-assets.githubusercontent.com")

_SEMVER = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
_SUMS_LINE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(\S.*?)\s*$")

# install kind -> release asset key (see scripts/release_assets.py for the file names)
WINDOWS_INSTALLER = "windows-installer"
WINDOWS_PORTABLE = "windows-portable"
MACOS_APP = "macos-app"
APPIMAGE = "appimage"
DEB = "deb"
LINUX_TAR = "linux-tar"
SOURCE = "source"

KIND_LABELS = {
    WINDOWS_INSTALLER: "Windows installer",
    WINDOWS_PORTABLE: "Windows portable (zip)",
    MACOS_APP: "macOS app",
    APPIMAGE: "AppImage",
    DEB: "Debian/Ubuntu package",
    LINUX_TAR: "Linux archive (tar.gz)",
    SOURCE: "Source checkout",
}
ASSET_SUFFIXES = {
    "windows-setup": "windows-x64-setup.exe",
    "windows-portable": "windows-x64-portable.zip",
    "macos-arm64": "macos-arm64.dmg",
    "macos-x64": "macos-x64.dmg",
    "linux-appimage": "linux-x64.AppImage",
    "linux-deb": "linux-x64.deb",
    "linux-tar": "linux-x64.tar.gz",
}


class UpdateError(Exception):
    """A user-presentable update failure."""


class UpdateCancelled(UpdateError):
    pass


# ----------------------------------------------------------------------------- versions
def parse_version(text: str) -> tuple:
    """'1.2.3' / 'v1.2.3-rc.1' -> sortable key. Raises ValueError for anything else."""
    m = _SEMVER.match(text.strip())
    if not m:
        raise ValueError(f"not a version: {text!r}")
    major, minor, patch, pre = m.groups()
    if pre is None:
        pre_key: tuple = (1,)  # a release sorts after all of its pre-releases
    else:
        pre_key = (0, *((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")))
    return int(major), int(minor), int(patch), pre_key


def is_newer(candidate: str, current: str = __version__) -> bool:
    try:
        return parse_version(candidate) > parse_version(current)
    except ValueError:
        return False


# ----------------------------------------------------------------------------- source / network
@dataclass(frozen=True)
class Source:
    """Where updates come from. Tests point this at a local server; the app always uses the default."""
    repo: str = UPDATE_REPO
    api_base: str = API_BASE
    hosts: tuple[str, ...] = GITHUB_HOSTS
    https_only: bool = True

    def check_url(self, url: str) -> str:
        parts = urllib.parse.urlsplit(url)
        if self.https_only and parts.scheme != "https":
            raise UpdateError(f"Refusing non-HTTPS update URL: {url}")
        if parts.scheme not in ("https", "http") or (parts.hostname or "").lower() not in self.hosts:
            raise UpdateError(f"Refusing update URL outside GitHub: {url}")
        return url


def ssl_context() -> ssl.SSLContext:
    """Verify TLS with certifi's CA bundle when available: frozen builds cannot rely on the
    certificate paths compiled into their OpenSSL (they differ between distributions and on macOS)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # certifi missing (source checkout without it): use the system store
        return ssl.create_default_context()


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, source: Source):
        super().__init__()
        self.source = source

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.source.check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, source: Source, accept: str = "application/octet-stream", timeout: float = TIMEOUT):
    source.check_url(url)
    handlers = [_CheckedRedirects(source)]
    if url.startswith("https"):
        handlers.append(urllib.request.HTTPSHandler(context=ssl_context()))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{__version__}", "Accept": accept})
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 403 and exc.headers.get("X-RateLimit-Remaining") == "0":
            raise UpdateError("GitHub's request limit was reached. Try again in an hour.") from exc
        raise UpdateError(f"GitHub returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, ssl.SSLError):
            raise UpdateError(f"Secure connection to GitHub failed: {reason}") from exc
        raise UpdateError(f"Could not reach GitHub: {reason}") from exc
    except (TimeoutError, OSError) as exc:
        raise UpdateError(f"Could not reach GitHub: {exc}") from exc


# ----------------------------------------------------------------------------- releases
@dataclass
class Asset:
    name: str
    url: str
    size: int


@dataclass
class Release:
    version: str
    tag: str
    notes: str
    page_url: str
    published: str = ""
    assets: dict[str, Asset] = field(default_factory=dict)

    def asset_for(self, key: str) -> Asset | None:
        suffix = ASSET_SUFFIXES.get(key)
        return self.assets.get(f"{APP_NAME}-{self.version}-{suffix}") if suffix else None


def parse_release(data: dict, source: Source = Source()) -> Release:
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise UpdateError("The latest GitHub release is not a published stable release.")
    tag = str(data.get("tag_name") or "")
    try:
        parse_version(tag)
    except ValueError:
        raise UpdateError(f"The latest release has an unexpected tag: {tag!r}") from None
    version = tag[1:] if tag.startswith("v") else tag
    assets = {}
    for a in data.get("assets") or []:
        try:
            name, url, size = str(a["name"]), str(a["browser_download_url"]), int(a["size"])
            source.check_url(url)
        except (KeyError, TypeError, ValueError, UpdateError):
            continue
        if a.get("state", "uploaded") == "uploaded":
            assets[name] = Asset(name, url, size)
    page = str(data.get("html_url") or f"https://github.com/{source.repo}/releases/tag/{tag}")
    return Release(version=version, tag=tag, notes=str(data.get("body") or ""), page_url=page,
                   published=str(data.get("published_at") or ""), assets=assets)


def check_latest(source: Source = Source()) -> Release | None:
    """The newest stable release, or None when the repository has no release yet."""
    url = f"{source.api_base}/repos/{source.repo}/releases/latest"
    try:
        with _open(url, source, accept="application/vnd.github+json") as resp:
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
    except UpdateError as exc:
        if "HTTP 404" in str(exc):
            return None
        raise
    except ValueError as exc:
        raise UpdateError("GitHub sent an unreadable release description.") from exc
    return parse_release(data, source)


def releases_page(source: Source = Source()) -> str:
    return f"https://github.com/{source.repo}/releases/latest"


# ----------------------------------------------------------------------------- installation kind
@dataclass
class Install:
    kind: str
    asset_key: str | None          # release asset that updates this installation (None: no automatic update)
    target: Path | None            # what gets replaced: app folder, .app bundle or AppImage file
    executable: Path | None        # what to start after the update
    can_apply: bool
    reason: str = ""               # why can_apply is False
    all_users: bool = False        # Windows installer: installed for all users (needs elevation)

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


def _writable(path: Path) -> bool:
    return path.exists() and os.access(path, os.W_OK)


def detect_install(executable: str | None = None, frozen: bool | None = None, platform: str | None = None,
                   machine: str | None = None, env: dict | None = None) -> Install:
    import platform as _platform
    exe = Path(executable or sys.executable)
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    platform = platform or sys.platform
    machine = (machine or _platform.machine()).lower()
    env = os.environ if env is None else env

    if not frozen:
        return Install(SOURCE, None, None, None, False, "Docuflow is running from source code; update it with git.")
    folder = exe.parent

    if platform == "win32":
        if (folder / "unins000.exe").exists():
            local = Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            per_user = _is_within(folder, local)
            return Install(WINDOWS_INSTALLER, "windows-setup", folder, exe, True, all_users=not per_user)
        ok = _writable(folder)
        return Install(WINDOWS_PORTABLE, "windows-portable", folder, exe, ok,
                       "" if ok else f"The folder {folder} is not writable.")

    if platform == "darwin":
        app = next((p for p in exe.parents if p.suffix == ".app"), None)
        key = "macos-arm64" if machine in ("arm64", "aarch64") else "macos-x64"
        if app is None:
            return Install(MACOS_APP, key, None, exe, False, "Docuflow is not running from an app bundle.")
        if "AppTranslocation" in str(app) or str(app).startswith("/Volumes/"):
            return Install(MACOS_APP, key, app, app, False,
                           "Move Docuflow to the Applications folder first (it is running from a disk "
                           "image or a temporary location).")
        ok = _writable(app.parent) and _writable(app)
        return Install(MACOS_APP, key, app, app, ok, "" if ok else f"{app.parent} is not writable.")

    if machine not in ("x86_64", "amd64"):
        return Install(LINUX_TAR, None, folder, exe, False, f"No release is published for {machine}.")
    appimage = env.get("APPIMAGE")
    if appimage:
        path = Path(appimage)
        ok = _writable(path.parent) and _writable(path)
        return Install(APPIMAGE, "linux-appimage", path, path, ok, "" if ok else f"{path.parent} is not writable.")
    if _is_within(exe.resolve(), Path("/opt/docuflow")):
        ok = shutil.which("pkexec") is not None and shutil.which("apt-get") is not None
        return Install(DEB, "linux-deb", Path("/opt/docuflow"), Path("/usr/bin/docuflow"), ok,
                       "" if ok else "Installing the package needs pkexec and apt-get.")
    ok = _writable(folder)
    return Install(LINUX_TAR, "linux-tar", folder, exe, ok, "" if ok else f"The folder {folder} is not writable.")


def _is_within(path: Path, parent: Path) -> bool:
    try:
        return os.path.normcase(str(path.resolve())).startswith(os.path.normcase(str(parent.resolve())) + os.sep)
    except OSError:
        return False


# ----------------------------------------------------------------------------- download
def parse_checksums(text: str) -> dict[str, str]:
    sums = {}
    for line in text.splitlines():
        m = _SUMS_LINE.match(line)
        if m:
            sums[m.group(2)] = m.group(1).lower()
    return sums


def updates_dir() -> Path:
    from docuflow.config.settings import app_data_dir
    path = app_data_dir() / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def download_update(release: Release, install: Install, dest: Path | None = None,
                    progress: Callable[[int, int], None] | None = None,
                    cancel: threading.Event | None = None, source: Source = Source()) -> Path:
    """Download the asset for this installation and verify its SHA-256. Returns the file path."""
    if not install.asset_key:
        raise UpdateError(install.reason or "No automatic update is available for this installation.")
    asset = release.asset_for(install.asset_key)
    if asset is None:
        raise UpdateError(f"Release {release.version} has no {install.label} download.")
    sums_asset = release.assets.get(CHECKSUMS_NAME)
    if sums_asset is None:
        raise UpdateError(f"Release {release.version} has no {CHECKSUMS_NAME}; refusing an unverifiable update.")
    with _open(sums_asset.url, source) as resp:
        expected = parse_checksums(resp.read(1_000_000).decode("utf-8", "replace")).get(asset.name)
    if not expected:
        raise UpdateError(f"{CHECKSUMS_NAME} has no entry for {asset.name}.")

    dest = dest or updates_dir()
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / asset.name
    part = out.with_name(out.name + ".part")
    digest = hashlib.sha256()
    done = 0
    try:
        with _open(asset.url, source, timeout=60) as resp, part.open("wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateCancelled("Download cancelled.")
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done > asset.size:
                    raise UpdateError("The download is larger than GitHub reported.")
                if progress:
                    progress(done, asset.size)
        if done != asset.size:
            raise UpdateError(f"The download is incomplete ({done} of {asset.size} bytes).")
        if digest.hexdigest() != expected:
            raise UpdateError("The downloaded file does not match its published SHA-256 checksum.")
        os.replace(part, out)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    log.info("downloaded and verified %s (%d bytes)", asset.name, done)
    return out


# ----------------------------------------------------------------------------- apply
@dataclass
class Plan:
    """A prepared update: the helper script to run once Docuflow has exited."""
    script: Path
    argv: list[str]
    log_file: Path


def child_env(env: dict | None = None) -> dict:
    """Environment for the helper and for the relaunched app: drop the variables a frozen build or the
    AppImage runtime set for *this* process so that the new version starts as an independent program."""
    env = dict(os.environ if env is None else env)
    for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        orig = env.pop(var + "_ORIG", None)
        if orig is not None:
            env[var] = orig
        elif var in env and getattr(sys, "frozen", False):
            env.pop(var)
    for var in list(env):
        if var.startswith("_PYI_") or var in ("_MEIPASS2", "APPDIR", "APPIMAGE", "ARGV0", "OWD"):
            env.pop(var)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _ps(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _sh(value) -> str:
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    root = dest.resolve()
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            target = (dest / member.filename).resolve()
            if target != root and not _is_within(target, root):
                raise UpdateError(f"Unsafe path in the update archive: {member.filename}")
        z.extractall(dest)


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    try:
        with tarfile.open(archive, "r:gz") as t:
            t.extractall(dest, filter="data")  # rejects absolute paths, '..', links leaving dest, devices
    except tarfile.FilterError as exc:
        raise UpdateError(f"Unsafe entry in the update archive: {exc}") from exc


def _app_folder(staging: Path, exe_name: str) -> Path:
    """The extracted folder that holds the executable (archives contain one top-level folder)."""
    if (staging / exe_name).is_file():
        return staging
    hits = [p for p in staging.iterdir() if p.is_dir() and (p / exe_name).is_file()]
    if len(hits) != 1:
        raise UpdateError("The update archive does not have the expected layout.")
    return hits[0]


def prepare_update(package: Path, install: Install, release: Release, pid: int | None = None,
                   work: Path | None = None, relaunch: bool = True) -> Plan:
    """Stage the downloaded package and write the helper script. Nothing is replaced yet."""
    if not install.can_apply or install.target is None:
        raise UpdateError(install.reason or "This installation cannot be updated automatically.")
    pid = os.getpid() if pid is None else pid
    work = work or package.parent
    log_file = work / "update.log"
    kind, target, exe = install.kind, install.target, install.executable

    def _write_ps1(work, pid, body, start, log_file):
        return _ps1_plan(work, pid, body, start if relaunch else None, log_file)

    def _write_sh(work, pid, body, start, log_file):
        return _sh_plan(work, pid, body, start if relaunch else None, log_file)

    if kind == WINDOWS_INSTALLER:
        args = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                "/ALLUSERS" if install.all_users else "/CURRENTUSER", f'/DIR="{target}"',
                f'/LOG="{work / "setup.log"}"']
        body = f"""
$setup = {_ps(package)}
$p = Start-Process -FilePath $setup -ArgumentList {', '.join(_ps(a) for a in args)} -Wait -PassThru
Log "installer exit code $($p.ExitCode)"
Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
"""
        return _write_ps1(work, pid, body, exe, log_file)

    if kind in (WINDOWS_PORTABLE, LINUX_TAR):
        staging = work / f"staged-{release.version}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        (_safe_extract_zip if kind == WINDOWS_PORTABLE else _safe_extract_tar)(package, staging)
        src = _app_folder(staging, exe.name)
        package.unlink(missing_ok=True)
        if kind == WINDOWS_PORTABLE:
            body = f"""
$src = {_ps(src)}; $dst = {_ps(target)}; $exe = {_ps(exe.name)}
$int = Join-Path $dst '_internal'; $old = Join-Path $dst '_internal.old'; $oldExe = Join-Path $dst ($exe + '.old')
Remove-Item -LiteralPath $old, $oldExe -Recurse -Force -ErrorAction SilentlyContinue
$moved = $false
for ($i = 0; $i -lt 30 -and -not $moved; $i++) {{
  try {{ Rename-Item -LiteralPath (Join-Path $dst $exe) -NewName ($exe + '.old') -ErrorAction Stop
         Rename-Item -LiteralPath $int -NewName '_internal.old' -ErrorAction Stop; $moved = $true }}
  catch {{ if ((Test-Path -LiteralPath $oldExe) -and -not (Test-Path -LiteralPath (Join-Path $dst $exe))) {{
             Rename-Item -LiteralPath $oldExe -NewName $exe -ErrorAction SilentlyContinue }}
           Start-Sleep -Seconds 1 }}
}}
if (-not $moved) {{ Log 'files are still in use; update not applied' }} else {{
  & robocopy.exe $src $dst /E /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) {{
    Log "copy failed (robocopy $LASTEXITCODE); restoring the previous version"
    Remove-Item -LiteralPath $int, (Join-Path $dst $exe) -Recurse -Force -ErrorAction SilentlyContinue
    Rename-Item -LiteralPath $old -NewName '_internal'; Rename-Item -LiteralPath $oldExe -NewName $exe
  }} else {{
    Log 'files replaced'
    Remove-Item -LiteralPath $old, $oldExe -Recurse -Force -ErrorAction SilentlyContinue
  }}
}}
Remove-Item -LiteralPath {_ps(staging)} -Recurse -Force -ErrorAction SilentlyContinue
"""
            return _write_ps1(work, pid, body, exe, log_file)
        body = f"""
SRC={_sh(src)}; DST={_sh(target)}; EXE={_sh(exe.name)}
rm -rf "$DST/_internal.old" "$DST/$EXE.old"
if mv "$DST/_internal" "$DST/_internal.old" && mv "$DST/$EXE" "$DST/$EXE.old"; then
  if cp -R "$SRC/." "$DST/"; then
    log "files replaced"; rm -rf "$DST/_internal.old" "$DST/$EXE.old"
  else
    log "copy failed; restoring the previous version"
    rm -rf "$DST/_internal" "$DST/$EXE"; mv "$DST/_internal.old" "$DST/_internal"; mv "$DST/$EXE.old" "$DST/$EXE"
  fi
else
  log "could not move the old version aside; update not applied"
  [ -e "$DST/_internal" ] || mv "$DST/_internal.old" "$DST/_internal"
fi
rm -rf {_sh(staging)}
"""
        return _write_sh(work, pid, body, [str(exe)], log_file)

    if kind == MACOS_APP:
        staging = work / f"staged-{release.version}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        mount = work / "mnt"
        mount.mkdir(exist_ok=True)
        _run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(mount), str(package)])
        try:
            app = next((p for p in mount.iterdir() if p.suffix == ".app"), None)
            if app is None:
                raise UpdateError("The disk image does not contain the app.")
            _run(["ditto", str(app), str(staging / target.name)])
        finally:
            _run(["hdiutil", "detach", "-force", str(mount)], check=False)
        package.unlink(missing_ok=True)
        body = f"""
NEW={_sh(staging / target.name)}; APP={_sh(target)}
rm -rf "$APP.old"
if mv "$APP" "$APP.old"; then
  if ditto "$NEW" "$APP"; then log "app replaced"; rm -rf "$APP.old"
  else log "copy failed; restoring the previous version"; rm -rf "$APP"; mv "$APP.old" "$APP"; fi
else log "could not move the old app aside; update not applied"; fi
rm -rf {_sh(staging)}
"""
        return _write_sh(work, pid, body, ["open", str(target)], log_file)

    if kind == APPIMAGE:
        # A running AppImage can be replaced on disk (the old file stays mounted until it exits).
        new_name = target.name.replace(__version__, release.version) if __version__ in target.name else target.name
        new_path = target.with_name(new_name)
        tmp = target.with_name(f".{new_name}.update")
        shutil.copyfile(package, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, new_path)
        if new_path != target:
            target.unlink(missing_ok=True)
        package.unlink(missing_ok=True)
        return _write_sh(work, pid, 'log "AppImage replaced"\n', [str(new_path)], log_file)

    if kind == DEB:
        body = f"""
if pkexec apt-get install -y {_sh(package)}; then log "package installed"; else log "package installation failed or was cancelled"; fi
rm -f {_sh(package)}
"""
        return _write_sh(work, pid, body, [str(exe)], log_file)

    raise UpdateError(f"Unsupported installation type: {kind}")


def _run(cmd: list[str], check: bool = True) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if check and r.returncode != 0:
        raise UpdateError(f"{cmd[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")


def _ps1_plan(work: Path, pid: int, body: str, relaunch: Path | None, log_file: Path) -> Plan:
    script = work / "apply-update.ps1"
    text = f"""$ErrorActionPreference = 'Continue'
$log = {_ps(log_file)}
function Log($m) {{ Add-Content -LiteralPath $log -Value ("{{0:s}} {{1}}" -f (Get-Date), $m) }}
Log 'waiting for Docuflow to exit'
Wait-Process -Id {int(pid)} -Timeout 120 -ErrorAction SilentlyContinue
{body}
{"Log 'starting Docuflow'; Start-Process -FilePath " + _ps(relaunch) if relaunch else ""}
"""
    script.write_text(text, encoding="utf-8-sig")
    exe = shutil.which("powershell.exe") or str(Path(os.environ.get("SystemRoot", r"C:\Windows"))
                                                 / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    argv = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", str(script)]
    return Plan(script, argv, log_file)


def _sh_plan(work: Path, pid: int, body: str, relaunch: list[str] | None, log_file: Path) -> Plan:
    script = work / "apply-update.sh"
    text = f"""#!/bin/sh
LOG={_sh(log_file)}
log() {{ echo "$(date '+%Y-%m-%dT%H:%M:%S') $*" >> "$LOG"; }}
log "waiting for Docuflow to exit"
i=0; while kill -0 {int(pid)} 2>/dev/null && [ $i -lt 240 ]; do sleep 0.5; i=$((i+1)); done
{body}
{'log "starting Docuflow"; ' + ' '.join(_sh(a) for a in relaunch) + ' >/dev/null 2>&1 &' if relaunch else ''}
"""
    script.write_text(text, encoding="utf-8")
    os.chmod(script, 0o755)
    return Plan(script, ["/bin/sh", str(script)], log_file)


def launch_helper(plan: Plan) -> subprocess.Popen:
    """Start the helper detached from Docuflow; the caller must then quit the application."""
    kwargs: dict = {"env": child_env(), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL, "close_fds": True, "cwd": str(plan.script.parent)}
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            return subprocess.Popen(plan.argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
        except OSError:  # the job object does not allow breakaway
            return subprocess.Popen(plan.argv, creationflags=flags, **kwargs)
    return subprocess.Popen(plan.argv, start_new_session=True, **kwargs)


def cleanup_downloads() -> None:
    """Remove leftovers of earlier updates (called at startup, after any helper has finished)."""
    from docuflow.config.settings import app_data_dir
    path = app_data_dir() / "updates"
    if not path.exists():
        return
    for child in path.iterdir():
        if child.name.endswith(".log"):
            continue
        try:
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        except OSError:
            pass
