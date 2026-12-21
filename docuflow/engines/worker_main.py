"""Out-of-process workers for tasks that cannot be interrupted in-thread.

Run as ``python -m docuflow.engines.worker_main <task> ...`` (or ``Docuflow.exe
--docuflow-worker <task> ...`` when frozen). Running Office automation and pdf2docx in a
child process lets the app kill them on cancel/timeout and isolates crashes.

Protocol: the worker prints ``PROGRESS <done> <total>`` / ``OFFICE_PID <pid>`` lines and
finishes with ``OK`` (exit 0) or ``ERROR <message>`` (exit 1).
"""
from __future__ import annotations

import os
import subprocess
import sys
import traceback

CREATE_NO_WINDOW = 0x08000000

# Word/Excel refuse to prompt for a password when given a wrong one; they raise instead.
_NOT_THE_PASSWORD = "docuflow-not-the-password"


def _emit(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _pids(image: str) -> set[int]:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=15).stdout
    except Exception:
        return set()
    pids = set()
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def office_to_pdf(app_kind: str, src: str, dst: str) -> None:
    import pythoncom
    import win32com.client

    image = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}[app_kind]
    before = _pids(image)
    pythoncom.CoInitialize()
    app = None
    try:
        progid = {"word": "Word.Application", "excel": "Excel.Application", "powerpoint": "PowerPoint.Application"}[app_kind]
        app = win32com.client.DispatchEx(progid)
        for pid in _pids(image) - before:
            _emit(f"OFFICE_PID {pid}")
        # msoAutomationSecurityForceDisable: never run macros in the opened file.
        try:
            app.AutomationSecurity = 3
        except Exception:
            pass
        if app_kind == "word":
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(FileName=src, ConfirmConversions=False, ReadOnly=True,
                                     AddToRecentFiles=False, PasswordDocument=_NOT_THE_PASSWORD,
                                     WritePasswordDocument=_NOT_THE_PASSWORD, Visible=False,
                                     NoEncodingDialog=True)
            try:
                doc.ExportAsFixedFormat(OutputFileName=dst, ExportFormat=17, OpenAfterExport=False,
                                        OptimizeFor=0, CreateBookmarks=1, DocStructureTags=True)
            finally:
                doc.Close(0)
        elif app_kind == "excel":
            app.Visible = False
            app.DisplayAlerts = False
            app.EnableEvents = False
            app.ScreenUpdating = False
            wb = app.Workbooks.Open(Filename=src, UpdateLinks=0, ReadOnly=True, Password=_NOT_THE_PASSWORD,
                                    WriteResPassword=_NOT_THE_PASSWORD, IgnoreReadOnlyRecommended=True,
                                    Notify=False, AddToMru=False)
            try:
                wb.ExportAsFixedFormat(Type=0, Filename=dst, Quality=0, IncludeDocProperties=True,
                                       IgnorePrintAreas=False, OpenAfterPublish=False)
            finally:
                wb.Close(False)
        else:
            app.DisplayAlerts = 1  # ppAlertsNone
            pres = app.Presentations.Open(FileName=src, ReadOnly=-1, Untitled=0, WithWindow=0)
            try:
                pres.SaveAs(dst, 32)  # ppSaveAsPDF
            finally:
                pres.Close()
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        app = None
        pythoncom.CoUninitialize()
    if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        raise RuntimeError("Office did not produce a PDF file.")


def pdf_to_docx(src: str, dst: str, first: int, last: int) -> None:
    import logging
    import re
    import warnings
    warnings.filterwarnings("ignore")

    class ProgressHandler(logging.Handler):
        def emit(self, record):
            m = re.match(r"\((\d+)/(\d+)\)", record.getMessage())
            if m:
                _emit(f"PROGRESS {m.group(1)} {m.group(2)}")

    root = logging.getLogger()
    root.handlers = [ProgressHandler()]
    root.setLevel(logging.INFO)
    from pdf2docx import Converter

    cv = Converter(src)
    try:
        cv.convert(dst, start=first, end=last + 1)
    finally:
        cv.close()


def main(argv: list[str]) -> int:
    if not argv:
        _emit("ERROR no task")
        return 2
    task, args = argv[0], argv[1:]
    try:
        if task == "office-to-pdf":
            office_to_pdf(*args)
        elif task == "pdf-to-docx":
            pdf_to_docx(args[0], args[1], int(args[2]), int(args[3]))
        else:
            _emit(f"ERROR unknown task {task}")
            return 2
    except Exception as exc:
        msg = str(exc)
        try:
            import pywintypes  # noqa: F401
            if hasattr(exc, "excepinfo") and exc.excepinfo and exc.excepinfo[2]:
                msg = exc.excepinfo[2]
        except ImportError:
            pass
        sys.stderr.write(traceback.format_exc())
        _emit("ERROR " + " ".join(msg.split()))
        return 1
    _emit("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
