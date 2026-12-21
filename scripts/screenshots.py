"""Render the main screens to PNG files (used for visual QA).

    python scripts/screenshots.py <output-dir> [--dark]
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOCUFLOW_HOME", tempfile.mkdtemp(prefix="docuflow-shots-"))


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
    out.mkdir(parents=True, exist_ok=True)
    dark = "--dark" in sys.argv
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    from docuflow.core.dependency_manager import deps
    deps().scan()
    from docuflow.ui.theme import app_font, theme
    app.setFont(app_font())
    theme().apply("dark" if dark else "light")
    from docuflow.ui.main_window import MainWindow
    from docuflow.tools import registry
    w = MainWindow()
    w.resize(1360, 880)
    w.show()

    def pump():
        import time
        for _ in range(25):
            app.processEvents()
            time.sleep(0.02)

    def shot(name):
        pump()
        w.grab().save(str(out / f"{name}{'-dark' if dark else ''}.png"))

    shot("home")
    for key in ("pdf", "image", "batch", "settings", "deps", "recent"):
        w.navigate(key, animate=False)
        shot(key)
    # every tool page must construct without errors
    for op in registry.all():
        w.open_tool(op.id)
        pump()
    sample = Path(tempfile.mkdtemp()) / "sample.pdf"
    from tests.samples import text_pdf, jpg
    text_pdf(sample, pages=4)
    w.open_tool("pdf_compress")
    page = w.tool_pages["pdf_compress"]
    page.files.add_paths([sample])
    shot("tool-compress")
    w.open_tool("img_resize")
    page = w.tool_pages["img_resize"]
    page.files.add_paths([jpg(sample.with_suffix(".jpg"))])
    shot("tool-resize")
    w.open_tool("pdf_organize")
    org = w.tool_pages["pdf_organize"]
    org.load(sample)
    import time
    for _ in range(40):
        pump()
        time.sleep(0.05)
    shot("organizer")
    print("ok", len(registry.all()), "tool pages built")
    w.close()


if __name__ == "__main__":
    main()
