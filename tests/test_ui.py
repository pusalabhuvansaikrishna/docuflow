"""UI integration tests (Qt offscreen): drive real jobs through the widgets."""
import shutil
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from docuflow.core.job_queue import CANCELLED, DONE, FAILED
from tests import samples


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from docuflow.core.dependency_manager import deps
    deps().scan()
    from docuflow.ui.theme import theme
    theme().apply("light")
    return a


@pytest.fixture
def window(app, tmp_path):
    from docuflow.config.settings import settings
    settings().set("output_dir", str(tmp_path / "out"))
    settings().set("output_mode", "custom")
    from docuflow.ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1300, 850)
    w.show()
    yield w
    for r in __import__("docuflow.ui.workers", fromlist=["x"]).active_runners():
        r.cancel()
        r.wait(5000)
    w.close()


def wait_until(app, cond, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_merge_through_ui(app, window, tmp_path):
    a = samples.text_pdf(tmp_path / "a.pdf", pages=2, with_photo=False)
    b = samples.text_pdf(tmp_path / "b.pdf", pages=3, with_photo=False)
    window.open_tool("pdf_merge")
    page = window.tool_pages["pdf_merge"]
    page.files.add_paths([a, b])
    assert [p.name for p in page.files.paths()] == ["a.pdf", "b.pdf"]
    page.files.tree.setCurrentItem(page.files.tree.topLevelItem(1))
    page.files._move(-1)  # reorder: b first
    assert [p.name for p in page.files.paths()] == ["b.pdf", "a.pdf"]
    assert page.process_btn.isEnabled()
    page.process_btn.click()
    wait_until(app, lambda: page.job and not page.is_running and page.results_card.isVisible())
    item = page.job.items[0]
    assert item.status == DONE
    out = item.outputs[0]
    assert out.parent == tmp_path / "out" and out.name == "b_merged.pdf"
    with pymupdf.open(out) as d:
        assert d.page_count == 5 and d.get_toc()[0][1] == "b"
    assert page.result_bar.isVisible() and "success" == page.result_bar.property("kind")
    from docuflow.core.history import history
    assert history().recent_files()[0]["path"] == str(out)
    assert history().recent_ops()[0] == "pdf_merge"


def test_invalid_files_rejected_at_add(app, window, tmp_path):
    fake = samples.fake_pdf(tmp_path / "fake.pdf")
    window.open_tool("pdf_compress")
    page = window.tool_pages["pdf_compress"]
    page.files.add_paths([fake, tmp_path / "notes.docx"])
    assert page.files.paths() == []
    assert page.files.message.isVisible() and "Skipped 2" in page.files.message.text.text()
    assert not page.process_btn.isEnabled()


def test_batch_failure_and_retry(app, window, tmp_path):
    imgs = [samples.jpg(tmp_path / f"img{i}.jpg", size=(400, 300)) for i in range(3)]
    window.navigate("batch")
    batch = window.batch
    batch.combo.setCurrentIndex(batch.combo.findData("img_convert"))
    page = batch.pages["img_convert"]
    page.files.add_paths(imgs)
    page.form.fields["format"].set("webp")
    moved = imgs[1].with_suffix(".bak")
    shutil.move(imgs[1], moved)  # file disappears after being queued -> that item fails
    page.files.subfolders.setChecked(False)
    # bypass the pre-flight missing-file check to exercise per-item failure inside the batch
    page.files.paths = lambda: imgs  # type: ignore[method-assign]
    from docuflow.core.job_queue import Job
    from docuflow.ui.pages.tool_page import ToolPage
    page.job = Job.build(page.op, imgs, page.form.values(), output_mode="custom", output_dir=str(tmp_path / "out"))
    ToolPage._launch(page, None)
    wait_until(app, lambda: not page.is_running and page.job.counts()[DONE] + page.job.counts()[FAILED] == 3)
    assert [i.status for i in page.job.items] == [DONE, FAILED, DONE]
    assert page.retry_btn.isVisible()
    shutil.move(moved, imgs[1])
    page.retry_failed()
    wait_until(app, lambda: not page.is_running and page.job.items[1].status != "pending" and
               page.job.items[1].status != "running")
    assert page.job.items[1].status == DONE
    assert page.job.items[1].outputs[0].suffix == ".webp"


def test_cancel_through_ui(app, window, tmp_path):
    pdf = samples.text_pdf(tmp_path / "long.pdf", pages=8)
    window.open_tool("pdf_to_png")
    page = window.tool_pages["pdf_to_png"]
    copies = []
    for i in range(12):
        c = tmp_path / f"long{i}.pdf"
        shutil.copy(pdf, c)
        copies.append(c)
    page.files.add_paths(copies)
    page.form.fields["dpi"].set(300)
    page.process_btn.click()
    wait_until(app, lambda: page.is_running and page.job.items[0].status == "running")
    page.cancel_btn.click()
    wait_until(app, lambda: not page.is_running, timeout=60)
    statuses = [i.status for i in page.job.items]
    assert CANCELLED in statuses
    assert page.process_btn.isVisible() and page.retry_btn.isVisible()


def test_organizer_save(app, window, tmp_path):
    src = samples.text_pdf(tmp_path / "org.pdf", pages=4, with_photo=False)
    window.open_tool("pdf_organize")
    org = window.tool_pages["pdf_organize"]
    org.load(src)
    wait_until(app, lambda: org.thumbs.count() == 4)
    org.thumbs.item(0).setSelected(True)
    org._rotate(90)
    org.thumbs.clearSelection()
    org.thumbs.item(3).setSelected(True)
    org._delete()
    org._insert_blank()  # appended (nothing selected after delete)
    item = org.thumbs.takeItem(2)  # move page 3 to the front
    org.thumbs.insertItem(0, item)
    org._renumber()
    org._save(selected_only=False)
    wait_until(app, lambda: org.results.count() == 1)
    out = org.results.itemAt(0).widget().path
    with pymupdf.open(out) as d:
        assert d.page_count == 4
        assert "page 3" in d[0].get_text() and d[1].rotation == 90 and d[3].get_text().strip() == ""


def test_theme_toggle_and_search(app, window):
    from docuflow.ui.theme import theme
    window.sidebar.theme_btn.click()
    assert theme().name == "dark"
    window.sidebar.theme_btn.click()
    assert theme().name == "light"
    window.home.search.setText("jpg pdf")
    names = [window.home.results_grid.flow.itemAt(i).widget().op.id for i in range(window.home.results_grid.flow.count())]
    assert "pdf_to_jpg" in names and "images_to_pdf" in names
    window.home.search.clear()
