"""Office document conversion engines: LibreOffice (headless) and Microsoft Office (COM).

Both run as separate processes so a stuck conversion can be cancelled or timed out.
Macros are disabled in both engines, files are opened read-only and nothing is shown.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from docuflow.config.settings import settings
from docuflow.core.dependency_manager import deps
from docuflow.core.errors import Cancelled, DependencyMissing, ProcessingError
from docuflow.core.process_manager import kill_pid

OFFICE_TIMEOUT = 600

APP_FOR_EXT = {
    ".doc": "word", ".docx": "word", ".docm": "word", ".odt": "word", ".rtf": "word", ".txt": "word",
    ".xls": "excel", ".xlsx": "excel", ".xlsm": "excel", ".ods": "excel", ".csv": "excel",
    ".ppt": "powerpoint", ".pptx": "powerpoint", ".pptm": "powerpoint", ".odp": "powerpoint",
}

# LibreOffice profile settings: disable macro execution completely.
_LO_REGISTRY = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
</oor:items>
"""


def worker_command(task: str, *args: str) -> list[str]:
    """Command line that runs ``docuflow.engines.worker_main`` in a child process."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--docuflow-worker", task, *args]
    return [sys.executable, "-m", "docuflow.engines.worker_main", task, *args]


def worker_env() -> dict[str, str]:
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):
        root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_worker(ctx, task: str, *args: str, timeout: float = OFFICE_TIMEOUT, on_progress=None) -> None:
    office_pids: list[int] = []
    errors: list[str] = []

    def on_output(line: str):
        if line.startswith("OFFICE_PID "):
            office_pids.append(int(line.split()[1]))
        elif line.startswith("PROGRESS ") and on_progress:
            _, done, total = line.split()
            on_progress(int(done), int(total))
        elif line.startswith("ERROR "):
            errors.append(line[6:])

    try:
        result = ctx.run(worker_command(task, *args), timeout=timeout, on_output=on_output,
                         env=worker_env(), check=False)
    except (Cancelled, ProcessingError):
        for pid in office_pids:  # do not leave an invisible Office instance behind
            kill_pid(pid)
        raise
    if result.returncode != 0:
        for pid in office_pids:
            kill_pid(pid)
        raise ProcessingError(errors[-1] if errors else f"Conversion worker failed (exit {result.returncode}).")


def choose_engine(app_kind: str) -> str:
    pref = settings().get("office_engine") or "auto"
    lo, ms = deps().get("libreoffice"), deps().get("msoffice")
    ms_ok = ms.available and app_kind in ms.extra.get("apps", [])
    if pref == "libreoffice" and lo.available:
        return "libreoffice"
    if pref == "msoffice" and ms_ok:
        return "msoffice"
    if lo.available:
        return "libreoffice"
    if ms_ok:
        return "msoffice"
    from docuflow.core.dependency_manager import hint
    raise DependencyMissing(f"No Office conversion engine is available. Install LibreOffice: {hint('libreoffice')}")


def engine_label(engine: str) -> str:
    return {"libreoffice": "LibreOffice (headless)", "msoffice": "Microsoft Office"}.get(engine, engine)


def convert_to_pdf(ctx, src: Path, dst: Path) -> str:
    """Convert an Office/RTF document to PDF at ``dst``. Returns the engine used."""
    app_kind = APP_FOR_EXT.get(src.suffix.lower())
    if app_kind is None:
        raise ProcessingError(f"{src.name}: unsupported document type.")
    engine = choose_engine(app_kind)
    local = ctx.local_copy(src, "document" + src.suffix.lower())
    if engine == "libreoffice":
        _libreoffice_pdf(ctx, local, dst)
    else:
        run_worker(ctx, "office-to-pdf", app_kind, str(local), str(dst))
    if not dst.exists() or dst.stat().st_size == 0:
        raise ProcessingError("The Office engine did not produce a PDF.")
    return engine


def _libreoffice_pdf(ctx, src: Path, dst: Path) -> None:
    exe = deps().get("libreoffice").path
    profile = ctx.tmp("lo-profile")
    (profile / "user").mkdir(parents=True, exist_ok=True)
    (profile / "user" / "registrymodifications.xcu").write_text(_LO_REGISTRY, encoding="utf-8")
    outdir = ctx.tmp("lo-out")
    outdir.mkdir(exist_ok=True)
    args = [exe, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible", "--nodefault",
            "--nofirststartwizard", "--nolockcheck", "--nologo", "--norestore",
            "--convert-to", "pdf", "--outdir", str(outdir), str(src)]
    ctx.run(args, timeout=OFFICE_TIMEOUT)
    produced = outdir / (src.stem + ".pdf")
    if not produced.exists():
        raise ProcessingError("LibreOffice did not produce a PDF (the document may be damaged or password-protected).")
    shutil.move(str(produced), str(dst))
