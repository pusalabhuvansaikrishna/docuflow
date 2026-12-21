import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

# Isolate settings/history/temp from the real user profile before docuflow is imported.
_HOME = Path(tempfile.mkdtemp(prefix="docuflow-test-home-"))
os.environ["DOCUFLOW_HOME"] = str(_HOME)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docuflow.core.job_queue import Job, execute_job  # noqa: E402
from docuflow.tools import registry  # noqa: E402

from tests import samples  # noqa: E402


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("samples")
    s = {
        "pdf": samples.text_pdf(d / "report.pdf", pages=6),
        "pdf2": samples.text_pdf(d / "appendix.pdf", pages=2, with_photo=False),
        "table_pdf": samples.text_pdf(d / "table.pdf", pages=1, with_photo=False, with_table=True),
        "scanned": samples.scanned_pdf(d / "scan.pdf"),
        "jpg": samples.jpg(d / "photo.jpg"),
        "png": samples.png_alpha(d / "logo.png"),
        "gif": samples.animated_gif(d / "anim.gif"),
        "docx": samples.docx(d / "letter.docx"),
        "xlsx": samples.xlsx(d / "numbers.xlsx"),
        "pptx": samples.pptx(d / "deck.pptx"),
        "txt": samples.txt(d / "notes.txt"),
        "rtf": samples.rtf(d / "memo.rtf"),
        "csv": samples.csv_file(d / "data.csv"),
        "corrupt": samples.corrupted_pdf(d / "broken.pdf"),
        "fake": samples.fake_pdf(d / "fake.pdf"),
    }
    return s


@pytest.fixture
def run_op(tmp_path):
    out_dir = tmp_path / "out"

    def _run(op_id, files, cancel_event=None, **options):
        op = registry.get(op_id)
        opts = op.defaults()
        opts.update(options)
        job = Job.build(op, [Path(f) for f in files], opts, output_mode="custom", output_dir=str(out_dir))
        execute_job(job, cancel_event or threading.Event())
        return job

    _run.out_dir = out_dir
    return _run
