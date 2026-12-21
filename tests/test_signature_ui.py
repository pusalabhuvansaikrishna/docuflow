"""Signature Studio UI workflows (Qt offscreen): generate, draw, library, image and PDF placement."""
import math
import time

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests import samples


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from docuflow.core.dependency_manager import deps
    deps().scan()  # otherwise MainWindow starts the scan in a background thread
    from docuflow.ui.theme import theme
    theme().apply("light")
    yield a
    from docuflow.ui.workers import wait_for_tasks
    assert wait_for_tasks(30000), "background tasks still running after the tests"
    QApplication.clipboard().clear()  # Qt's offscreen clipboard crashes at exit if it still owns data
    QApplication.processEvents()


@pytest.fixture
def window(app, tmp_path):
    from docuflow.config.settings import settings
    settings().set("output_dir", str(tmp_path / "out"))
    settings().set("output_mode", "custom")
    from docuflow.signatures.library import library
    for sig in library().list():
        library().delete(sig.id)
    from docuflow.ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    QApplication.processEvents()
    yield w
    from docuflow.ui.workers import wait_for_tasks
    w.sig_pdf.stop_thumbnails()
    wait_for_tasks(30000)
    w.close()
    # Delete the window now, while QApplication is alive; leaving Qt objects (graphics scenes and
    # their items) for Python's interpreter shutdown can crash on Linux.
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


def wait_until(app, cond, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    raise AssertionError("timed out")


def pump(app, seconds=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def generated(app, window, name="Alexander Thompson", mode="name"):
    g = window.sig_generate
    window.navigate("sig_generate", animate=False)
    g.name_edit.setText(name)
    (g.mode_abstract if mode == "abstract" else g.mode_name).setChecked(True)
    g.generate_btn.click()
    wait_until(app, lambda: g.cards and g._task is None)
    return g


def drag(app, viewport, a: QPoint, b: QPoint, steps=12, modifiers=Qt.NoModifier):
    QTest.mousePress(viewport, Qt.LeftButton, modifiers, a)
    for i in range(1, steps + 1):
        p = QPoint(a.x() + (b.x() - a.x()) * i // steps, a.y() + (b.y() - a.y()) * i // steps)
        QTest.mouseMove(viewport, p)
        app.processEvents()
    QTest.mouseRelease(viewport, Qt.LeftButton, modifiers, b)
    app.processEvents()


def to_view(page, scene_pt: QPointF) -> QPoint:
    return page.view.mapFromScene(scene_pt)


def ink_bbox(img, threshold=200):
    return img.convert("L").point(lambda v: 255 if v < threshold else 0).getbbox()


# ------------------------------------------------------------------ navigation

def test_studio_navigation(app, window):
    for key in ("sig_generate", "sig_draw", "sig_image", "sig_pdf", "sig_library"):
        assert key in window.sidebar.buttons
        window.sidebar.buttons[key].click()
        app.processEvents()
        assert window.stack.currentWidget() is window.pages[key]
    # existing navigation still works
    window.sidebar.buttons["pdf"].click()
    assert window.stack.currentWidget() is window.pages["pdf"]


# ------------------------------------------------------------------ workflow A: generate

def test_workflow_generate_select_customize_save_download(app, window, tmp_path):
    g = generated(app, window)
    assert 8 <= len(g.cards) <= 12 and len(g.cards) == 10
    assert all(r.letters == "AlexanderThompson" for r in g.results)
    g.cards[3].select_btn.click()
    assert g.current == 3 and g.selected_bar.isVisible() and g.cards[3].select_btn.text() == "Selected"

    from docuflow.ui.signature.customize import CustomizeDialog
    dlg = CustomizeDialog(g.results[3].art, g.styles[3], name="test", parent=g)
    dlg.thickness.set(180)
    dlg.thickness.changed.emit(180)
    dlg.ink.set_color("#1d3f9e", emit=True)
    dlg.opacity.spin.setValue(80)
    dlg.rotation.spin.setValue(-8)
    st = dlg.result_style()
    assert (st.thickness, st.color, st.opacity, st.rotation) == (1.8, "#1d3f9e", 0.8, -8)
    assert "PNG size" in dlg.size_label.text()
    dlg.reset()
    assert dlg.result_style().thickness == 1.0 and dlg.result_style().color == g.styles[3].color
    dlg.thickness.spin.setValue(150)
    dlg.accept()
    g.styles[3] = dlg.result_style()

    saved = g.save(3, name="My work signature")
    from docuflow.signatures.library import library
    assert library().get(saved.id).style.thickness == 1.5 and saved.mode == "name"
    assert saved.input_name == "Alexander Thompson"

    png = g.download(3, "png")
    svg = g.download(3, "svg")
    assert png.parent == tmp_path / "out" and png.suffix == ".png" and svg.suffix == ".svg"
    img = Image.open(png)
    assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 0
    assert "<svg" in svg.read_text(encoding="utf-8")
    assert g.bar.isVisible() and g.bar.open_btn.isVisible()


def test_generate_abstract_and_ink(app, window):
    g = generated(app, window, mode="abstract")
    assert all(r.mode == "abstract" for r in g.results)
    g.ink.set_color("#b3202a", emit=True)
    assert all(s.color == "#b3202a" for s in g.styles)


def test_generate_validation_message(app, window):
    g = window.sig_generate
    window.navigate("sig_generate", animate=False)
    g.name_edit.setText("Иван")
    g.generate_btn.click()
    wait_until(app, lambda: g._task is None and g.bar.isVisible())
    assert g.bar.property("kind") == "error" and "not supported" in g.bar.text.text()


def test_copy_and_paste_signature(app, window, tmp_path):
    g = generated(app, window)
    assert g.copy(0)
    from docuflow.ui.signature.common import SIG_MIME, signature_from_clipboard
    mime = QApplication.clipboard().mimeData()
    assert mime.hasImage() and mime.hasFormat(SIG_MIME)
    data = signature_from_clipboard()
    assert data["art"].to_list() == g.results[0].art.normalized().to_list() or data["art"].point_count() > 0
    page = window.sig_image
    page.load(samples.jpg(tmp_path / "p.jpg", size=(900, 600)))
    wait_until(app, page.has_file)
    assert page.paste() and page.doc.count() == 1


# ------------------------------------------------------------------ workflow B: draw

def test_workflow_draw_undo_redo_save_export(app, window):
    window.navigate("sig_draw", animate=False)
    page = window.sig_draw
    c = page.canvas
    pump(app)
    pts = [QPoint(60 + i * 6, int(140 - 35 * math.sin(i / 3.5))) for i in range(60)]
    drag(app, c, pts[0], pts[-1], steps=1)  # straight stroke
    QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, pts[0])
    for p in pts[1:]:
        QTest.mouseMove(c, p)
        QTest.qWait(3)
    QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, pts[-1])
    assert len(c.strokes) == 2 and len(c.strokes[1]) > 30
    assert all(0.3 <= p[2] <= 1.0 for p in c.strokes[1])  # synthetic pen pressure
    assert page.save_btn.isEnabled() and page.preview.art is not None
    page.undo_btn.click()
    assert len(c.strokes) == 1
    page.redo_btn.click()
    assert len(c.strokes) == 2
    page.clear_btn.click()
    assert c.is_empty() and not page.save_btn.isEnabled()
    c.undo()
    assert len(c.strokes) == 2
    page.ink.set_color("#1d3f9e", emit=True)
    page.pen.setValue(7)
    saved = page.save(name="Drawn one")
    assert saved.mode == "drawn" and saved.style.color == "#1d3f9e"
    assert saved.art.max_width() <= 7.01
    page.png_btn.click()
    assert page.bar.open_btn.isVisible()


def test_draw_stylus_pressure(app, window):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QPointingDevice, QTabletEvent
    c = window.sig_draw.canvas
    window.navigate("sig_draw", animate=False)
    pump(app)
    dev = QPointingDevice.primaryPointingDevice()

    def tablet(kind, x, pressure):
        pos = QPointF(x, 120)
        ev = QTabletEvent(kind, dev, pos, QPointF(c.mapToGlobal(pos.toPoint())), pressure, 0.0, 0.0, 0.0, 0.0, 0.0,
                          Qt.NoModifier, Qt.LeftButton, Qt.LeftButton)
        QApplication.sendEvent(c, ev)
    tablet(QEvent.TabletPress, 50, 0.2)
    for i in range(1, 20):
        tablet(QEvent.TabletMove, 50 + i * 8, 0.2 + i * 0.04)
    tablet(QEvent.TabletRelease, 210, 0.9)
    stroke = c.strokes[-1]
    assert stroke[0][2] == pytest.approx(0.2) and stroke[-1][2] > 0.85


# ------------------------------------------------------------------ workflow C: image

@pytest.fixture
def image_page(app, window, tmp_path):
    g = generated(app, window)
    saved = g.save(0, name="Image sig")
    photo = samples.jpg(tmp_path / "photo.jpg", size=(1600, 1000))
    page = window.sig_image
    window.sidebar.buttons["sig_image"].click()
    page.load(photo)
    wait_until(app, page.has_file)
    pump(app)
    return page, saved, photo


def test_workflow_image_place_drag_resize_rotate_export(app, window, image_page, tmp_path):
    page, saved, photo = image_page
    original = photo.read_bytes()
    assert page.status.text().startswith("photo.jpg · 1600 × 1000 px")
    # add from the saved-signature list (double-click equivalent)
    page.sources.refresh()
    assert page.sources.list.count() == 1
    page.sources._add_item(page.sources.list.item(0))
    assert page.doc.count() == 1
    layer = page.doc.layers()[0]
    item = page.items[layer.uid]
    assert page.doc.selected == layer.uid and layer.signature_id == saved.id

    # drag (move)
    z = page.view.zoom()
    start_cx, start_cy = layer.cx, layer.cy
    a = to_view(page, QPointF(layer.cx, layer.cy))
    drag(app, page.view.viewport(), a, a + QPoint(100, 50))
    assert layer.cx == pytest.approx(start_cx + 100 / z, abs=2 / z)
    assert layer.cy == pytest.approx(start_cy + 50 / z, abs=2 / z)

    # resize with the bottom-right handle; aspect ratio kept
    ratio = layer.width / layer.height
    w0 = layer.width
    corner = to_view(page, item.mapToScene(item.corners()[2]))
    drag(app, page.view.viewport(), corner, corner + QPoint(80, 40))
    assert layer.width > w0 * 1.2 and layer.width / layer.height == pytest.approx(ratio, rel=1e-6)

    # rotate with the rotation handle: drag it to the right of the centre -> ~90 degrees
    handle = to_view(page, item.mapToScene(item.rotate_handle()))
    centre = to_view(page, QPointF(layer.cx, layer.cy))
    drag(app, page.view.viewport(), handle, QPoint(centre.x() + 150, centre.y()))
    assert layer.rotation == pytest.approx(90, abs=0.5)

    # properties: opacity, colour, flip
    page.props.opacity.setValue(60)
    page.props.ink.set_color("#b3202a", emit=True)
    page.props.flip_h.click()
    assert (layer.opacity, layer.color, layer.flip_h) == (0.6, "#b3202a", True)

    # second, independent layer
    page.add_payload({"art": saved.art, "style": saved.style, "name": "Second", "signature_id": saved.id},
                     cx=300, cy=800)
    assert page.doc.count() == 2
    second = page.doc.layers()[1]
    assert second.rotation == 0 and second.color == saved.style.color and abs(layer.rotation - 90) < 0.5

    # undo / redo
    page.undo_btn.click()
    assert page.doc.count() == 1
    page.redo_btn.click()
    assert page.doc.count() == 2
    first = page.doc.layers()[0]
    assert first.rotation == pytest.approx(90, abs=0.5) and first.color == "#b3202a"

    # zoom must not affect export coordinates
    page.view.zoom_by(3.0)
    page.view.fit()
    page.format.setCurrentIndex(page.format.findData("png"))
    page.export_btn.click()
    wait_until(app, lambda: page.last_export is not None)
    out = page.last_export
    assert out.parent == tmp_path / "out" and out.name == "photo_signed.png"
    assert photo.read_bytes() == original
    img = Image.open(out).convert("RGB")
    assert img.size == (1600, 1000)
    # the second (black) signature is where the layer says, the first is a red vertical one
    s = second
    box = ink_bbox(img.crop((int(s.cx - s.width), int(s.cy - s.height * 2), int(s.cx + s.width),
                             int(s.cy + s.height * 2))), threshold=60)
    assert box is not None
    reds = img.crop((int(first.cx - first.height), int(first.cy - first.width / 2 - 10),
                     int(first.cx + first.height), int(first.cy + first.width / 2 + 10)))
    raw = reds.tobytes()
    red_px = [i for i in range(0, len(raw), 3) if raw[i] > 200 and raw[i + 1] < 180 and raw[i + 2] < 180]
    assert red_px


def test_image_keyboard_duplicate_delete_and_preview(app, window, image_page):
    page, saved, _ = image_page
    page.sources._add_item(page.sources.list.item(0))
    page.view.setFocus()
    QTest.keyClick(page.view, Qt.Key_D, Qt.ControlModifier)
    assert page.doc.count() == 2
    layer = page.doc.selected_layer()
    x = layer.cx
    QTest.keyClick(page.view, Qt.Key_Right, Qt.ShiftModifier)
    assert layer.cx > x
    page.preview_btn.setChecked(True)
    assert all(i.preview_mode for i in page.items.values())
    QTest.keyClick(page.view, Qt.Key_Delete)
    assert page.doc.count() == 1
    page.reset_btn.click()
    assert page.doc.count() == 0 and not page.export_btn.isEnabled()
    page.doc.undo()
    assert page.doc.count() == 1


def test_image_jpeg_export_and_reset_layer(app, window, image_page):
    page, saved, _ = image_page
    layer = page.add_payload({"art": saved.art, "style": saved.style, "name": "x"})
    initial = layer.state()
    page.props.size.setValue(layer.width * 2)
    page.doc.flush()
    assert layer.width == pytest.approx(initial["width"] * 2)
    page.props.reset_btn.click()
    assert layer.state() == initial
    page.format.setCurrentIndex(page.format.findData("jpg"))
    assert page.quality.isEnabled()
    page.export_btn.click()
    wait_until(app, lambda: page.last_export is not None)
    assert page.last_export.suffix == ".jpg" and Image.open(page.last_export).size == (1600, 1000)


def test_pending_signature_is_placed_after_opening(app, window, tmp_path):
    g = generated(app, window)
    saved = g.save(1, name="Later")
    window.sig_library.use(saved.id, "image")
    assert window.stack.currentWidget() is window.sig_image
    page = window.sig_image
    assert page.doc.count() == 0 and page._pending
    page.load(samples.jpg(tmp_path / "later.jpg", size=(640, 480)))
    wait_until(app, lambda: page.doc.count() == 1)


# ------------------------------------------------------------------ workflow D: PDF

def test_workflow_pdf_place_multipage_export(app, window, tmp_path):
    g = generated(app, window)
    saved = g.save(2, name="PDF sig")
    src = samples.text_pdf(tmp_path / "agreement.pdf", pages=4, with_photo=False)
    original = src.read_bytes()
    with pymupdf.open(src) as d:
        sizes = [p.rect for p in d]
    window.sig_library.use(saved.id, "pdf")       # workflow E: reuse from My Signatures
    page = window.sig_pdf
    assert window.stack.currentWidget() is page
    page.load(src)
    wait_until(app, lambda: page.has_file() and page.doc.count() == 1 and page.page_item is not None)
    assert page.page_count() == 4 and page.page_list.count() == 4

    layer = page.doc.layers()[0]
    a = to_view(page, QPointF(layer.cx, layer.cy))
    z = page.view.zoom()
    x0 = layer.cx
    drag(app, page.view.viewport(), a, a + QPoint(60, 120))
    assert layer.cx == pytest.approx(x0 + 60 / z, abs=2 / z)
    page.props.rotation_spin.setValue(-15)
    page.props.opacity.setValue(90)
    page.doc.flush()

    # page navigation and a second signature on page 3
    page.next_btn.click()
    wait_until(app, lambda: page.doc.page == 1 and page.page_item is not None)
    page.go_to(2)
    assert page.doc.page == 2 and page.doc.count() == 1
    page.add_payload({"art": saved.art, "style": saved.style, "name": "p3"}, cx=150, cy=150)
    assert len(page.doc.layers(2)) == 1

    # copy page 1's signature to every page
    page.go_to(0)
    page.doc.select(page.doc.layers()[0].uid)
    assert page.copy_to_pages("all") == 3
    assert {p: len(ls) for p, ls in page.doc.pages.items() if ls} == {0: 1, 1: 1, 2: 2, 3: 1}
    assert "✎" in page.page_list.item(3).text()

    page.export_btn.click()
    wait_until(app, lambda: page.last_export is not None)
    out = page.last_export
    assert out.name == "agreement_signed.pdf" and src.read_bytes() == original
    with pymupdf.open(out) as d:
        assert d.page_count == 4 and [p.rect for p in d] == sizes
        for i in range(4):
            assert f"page {i + 1}" in d[i].get_text()
            pix = d[i].get_pixmap(alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            ly = page.doc.pages[i][0]
            region = img.crop((int(ly.cx - ly.width / 2 - 20), int(ly.cy - ly.width / 2),
                               int(ly.cx + ly.width / 2 + 20), int(ly.cy + ly.width / 2)))
            assert ink_bbox(region, threshold=120) is not None, f"no signature on page {i + 1}"


def test_pdf_undo_across_pages_and_status(app, window, tmp_path):
    g = generated(app, window)
    saved = g.save(0, name="u")
    page = window.sig_pdf
    page.load(samples.text_pdf(tmp_path / "u.pdf", pages=2, with_photo=False))
    wait_until(app, page.has_file)
    page.add_payload({"art": saved.art, "style": saved.style, "name": "u"})
    page.go_to(1)
    page.add_payload({"art": saved.art, "style": saved.style, "name": "u"})
    assert page.doc.count() == 2 and "pages 1, 2" in page.status.text()
    page.doc.undo()
    assert page.doc.count() == 1
    page.doc.redo()
    assert page.doc.count() == 2


def test_new_signature_dialog_generate_and_draw(app, window, tmp_path):
    from docuflow.ui.signature.workspace import NewSignatureDialog
    dlg = NewSignatureDialog(window, "image")
    dlg.name.setText("Chris Doe")
    dlg.generate()
    wait_until(app, lambda: dlg._task is None and dlg._generated)
    dlg.choose(2)
    dlg.save_box.setChecked(False)
    dlg._accept()
    assert dlg.result and dlg.result["signature_id"] is None and dlg.result["name"] == "Chris Doe"
    dlg = NewSignatureDialog(window, "image")
    dlg.tabs.setCurrentIndex(1)
    dlg.show()
    pump(app)
    drag(app, dlg.canvas, QPoint(40, 80), QPoint(240, 120))
    dlg._accept()
    from docuflow.signatures.library import library
    assert dlg.result["signature_id"] and library().get(dlg.result["signature_id"]).mode == "drawn"


# ------------------------------------------------------------------ workflow E: library

def test_library_page_search_rename_delete(app, window, monkeypatch):
    g = generated(app, window)
    a = g.save(0, name="Alpha")
    g.save(1, name="Beta")
    lib = window.sig_library
    window.navigate("sig_library", animate=False)
    assert set(lib.cards) == {s.id for s in __import__("docuflow.signatures.service", fromlist=["x"]).list_signatures()}
    assert len(lib.cards) == 2 and lib.count.text() == "2 signatures"
    lib.search.setText("alp")
    assert list(lib.cards) == [a.id] and lib.count.text() == "1 of 2"
    lib.search.clear()
    lib.rename(a.id, name="Alpha renamed")
    assert lib.cards[a.id].name_label.text() == "Alpha renamed"
    png = lib.download(a.id, "png")
    assert png.exists()
    lib.delete(a.id, confirm=False)
    assert a.id not in lib.cards and len(lib.cards) == 1
    # the editors' signature lists follow the library
    assert window.sig_image.sources.list.count() == 1
