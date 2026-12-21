"""Render the application icon to assets/icons/app.ico and app.png (used by build.ps1)."""
import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main():
    from PIL import Image
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from docuflow.ui.icons import APP_ICON_SVG, render_svg

    out_dir = ROOT / "docuflow" / "assets" / "icons"
    out_dir.mkdir(parents=True, exist_ok=True)
    pm = render_svg(APP_ICON_SVG.encode(), 256)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    pm.toImage().save(buf, "PNG")
    img = Image.open(io.BytesIO(bytes(data))).convert("RGBA")
    img.save(out_dir / "app.png")
    img.save(out_dir / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big = render_svg(APP_ICON_SVG.encode(), 1024).toImage()
    data2 = QByteArray()
    buf2 = QBuffer(data2)
    buf2.open(QIODevice.WriteOnly)
    big.save(buf2, "PNG")
    Image.open(io.BytesIO(bytes(data2))).convert("RGBA").save(out_dir / "app.icns")  # macOS
    print(out_dir / "app.ico", out_dir / "app.icns")


if __name__ == "__main__":
    main()
