"""Signature Studio engine, storage and compositing tests (no UI)."""
import hashlib
import itertools
import string
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from docuflow.core.errors import ValidationError
from docuflow.signatures import compose, service
from docuflow.signatures import glyphs as G
from docuflow.signatures.generator import ABSTRACT_KINDS, GenerationRequest, generate, normalize_letters
from docuflow.signatures.library import SignatureLibrary, SignatureNotFound
from docuflow.signatures.model import Layer, SignatureArt, SignatureStyle
from docuflow.signatures.render import coverage_mask, layout, to_png_image, to_svg
from docuflow.signatures.outline import flat


def pixels(img) -> list:
    """Pixel values without the getdata() API deprecated in Pillow 13."""
    data = img.tobytes()
    n = len(img.getbands())
    return list(data) if n == 1 else [tuple(data[i:i + n]) for i in range(0, len(data), n)]


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def footprint(art: SignatureArt, w=160, h=48) -> list[int]:
    """Coarse binary raster of the art, fitted into w x h (for structural comparisons)."""
    per_stroke, W, H, _ = layout(art, SignatureStyle(padding=0))
    s = min(w / W, h / H)
    polys = [[(x * s, y * s) for x, y in p] for p in flat(per_stroke)]
    mask = coverage_mask(polys, w, h, ss=1)
    return [1 if v > 0 else 0 for v in pixels(mask)]


@pytest.fixture(scope="module")
def name_sigs():
    return generate(GenerationRequest(name="Alexander Thompson", count=10, seed=11))


# ------------------------------------------------------------------ generation

@pytest.mark.parametrize("count", [8, 10, 12])
def test_generates_requested_number_of_variations(count):
    sigs = generate(GenerationRequest(name="Maria Garcia", count=count, seed=3))
    assert len(sigs) == count
    assert all(not s.art.is_empty() and s.art.point_count() > 100 for s in sigs)


def test_name_mode_spells_the_name(name_sigs):
    for sig in name_sigs:
        assert sig.mode == "name"
        assert sig.letters == normalize_letters("Alexander Thompson") == "AlexanderThompson"


@pytest.mark.parametrize("name", ["Zoë O'Brien-Núñez", "Jean-Luc Picard", "Łukasz Żółć", "Ana María", "Bo", "R2 D2"])
def test_name_mode_supports_accents_and_punctuation(name):
    sig = generate(GenerationRequest(name=name, count=1, seed=1))[0]
    assert sig.letters == normalize_letters(name)


def test_every_basic_latin_letter_and_digit_has_a_glyph():
    for ch in string.ascii_letters + string.digits:
        assert ch in G.GLYPHS, ch
        assert len(G.GLYPHS[ch].main) >= 2


def test_variations_differ_structurally(name_sigs):
    """Not just colour/scale: the handwriting shapes differ (rasterised footprints compared)."""
    prints = [footprint(s.art) for s in name_sigs]
    for a, b in itertools.combinations(range(len(prints)), 2):
        diff = sum(x != y for x, y in zip(prints[a], prints[b])) / len(prints[a])
        assert diff > 0.04, f"variations {a} and {b} are nearly identical ({diff:.3f})"
    assert len({s.label for s in name_sigs}) >= 6
    assert len({len(s.art.strokes) for s in name_sigs}) >= 2


def test_generation_is_deterministic_for_a_seed():
    a = generate(GenerationRequest(name="Sam Lee", count=3, seed=42))
    b = generate(GenerationRequest(name="Sam Lee", count=3, seed=42))
    c = generate(GenerationRequest(name="Sam Lee", count=3, seed=43))
    assert [s.art.to_list() for s in a] == [s.art.to_list() for s in b]
    assert [s.art.to_list() for s in a] != [s.art.to_list() for s in c]


def test_generator_settings_change_the_result():
    base = dict(name="Sam Lee", count=1, seed=5)
    thin = generate(GenerationRequest(**base, thickness=1))[0].art
    thick = generate(GenerationRequest(**base, thickness=10))[0].art
    assert thick.max_width() > thin.max_width() * 2
    wide = generate(GenerationRequest(**base, width=180))[0].art
    narrow = generate(GenerationRequest(**base, width=60))[0].art
    assert wide.size[0] / wide.size[1] > narrow.size[0] / narrow.size[1]


def test_abstract_mode_is_distinct():
    sigs = generate(GenerationRequest(name="Alexander Thompson", initials="AT", mode="abstract", count=10, seed=2))
    assert len(sigs) == 10
    assert all(s.mode == "abstract" and s.params["kind"] in ABSTRACT_KINDS for s in sigs)
    assert len({s.params["kind"] for s in sigs}) == len(ABSTRACT_KINDS)
    assert all(s.letters and s.letters[0] in "AT" for s in sigs)
    name_print = footprint(generate(GenerationRequest(name="Alexander Thompson", count=1, seed=2))[0].art)
    for s in sigs:
        assert footprint(s.art) != name_print


@pytest.mark.parametrize("bad, msg", [("", "Enter a name"), ("Иван Петров", "not supported"), ("x" * 61, "too long")])
def test_invalid_requests_are_rejected(bad, msg):
    with pytest.raises(ValidationError, match=msg):
        service.generate_signatures(GenerationRequest(name=bad))


# ------------------------------------------------------------------ SVG / PNG

def test_svg_is_valid_scalable_and_transparent(name_sigs):
    art = name_sigs[0].art
    svg = to_svg(art, SignatureStyle(color="#1d3f9e"))
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    assert root.tag == f"{ns}svg" and root.get("viewBox", "").startswith("0 0 ")
    assert root.find(f"{ns}rect") is None  # transparent: no background
    group = root.find(f"{ns}g[@id='signature']")
    paths = group.findall(f"{ns}path")
    assert len(paths) == len(art.strokes) and group.get("fill") == "#1d3f9e"
    assert len(root.find(f"{ns}g[@id='pen-paths']").findall(f"{ns}path")) == len(art.strokes)
    # an independent SVG renderer can read it, at any size
    with pymupdf.open(stream=svg.encode(), filetype="svg") as d:
        small = d[0].get_pixmap(alpha=True)
        big = d[0].get_pixmap(alpha=True, matrix=pymupdf.Matrix(4, 4))
    assert big.width == small.width * 4


def test_png_is_transparent_antialiased_and_sized(name_sigs):
    art = name_sigs[0].art
    img = to_png_image(art)
    assert img.mode == "RGBA"
    alpha = img.getchannel("A")
    assert alpha.getpixel((0, 0)) == 0 and alpha.getextrema() == (0, 255)
    levels = set(pixels(alpha))
    assert len(levels) > 30  # soft edges, not a hard 1-bit mask
    big = to_png_image(art, SignatureStyle(scale=2))
    assert abs(big.width - 2 * img.width) <= 40
    white = to_png_image(art, SignatureStyle(background="#ffffff"))
    assert white.getpixel((0, 0)) == (255, 255, 255, 255)


def test_overlapping_strokes_keep_uniform_opacity(name_sigs):
    """Stroke pieces are unioned: with 50 % opacity no pixel gets darker than 50 %."""
    img = to_png_image(name_sigs[0].art, SignatureStyle(opacity=0.5))
    assert img.getchannel("A").getextrema()[1] in (127, 128)


def test_fixed_canvas_and_position(name_sigs):
    art = name_sigs[0].art
    img = to_png_image(art, SignatureStyle(canvas_w=1600, canvas_h=600, anchor="top-left", padding=20, scale=0.6))
    assert img.size == (1600, 600)
    x0, y0, x1, y1 = img.getchannel("A").getbbox()
    assert 18 <= x0 <= 24 and 18 <= y0 <= 24 and x1 < 1200
    img = to_png_image(art, SignatureStyle(canvas_w=1600, canvas_h=600, anchor="bottom-right", padding=20, scale=0.6))
    x0, y0, x1, y1 = img.getchannel("A").getbbox()
    assert 1576 <= x1 <= 1582 and 576 <= y1 <= 582


def test_style_validation_and_rotation(name_sigs):
    with pytest.raises(ValueError):
        SignatureStyle(color="blue").validated()
    art = name_sigs[0].art
    flat_img = to_png_image(art, SignatureStyle(padding=0))
    upright = to_png_image(art, SignatureStyle(padding=0, rotation=90))
    assert abs(upright.width - flat_img.height) <= 3 and abs(upright.height - flat_img.width) <= 3


def test_export_signature_files(tmp_path, name_sigs):
    art = name_sigs[0].art
    png = service.export_signature(art, SignatureStyle(), "png", "Jane Doe", out_dir=tmp_path)
    svg = service.export_signature(art, SignatureStyle(), "svg", "Jane Doe", out_dir=tmp_path)
    again = service.export_signature(art, SignatureStyle(), "png", "Jane Doe", out_dir=tmp_path)
    assert png.name == "Jane Doe.png" and svg.name == "Jane Doe.svg" and again.name == "Jane Doe (1).png"
    assert Image.open(png).mode == "RGBA"
    with pytest.raises(ValidationError):
        service.export_signature(art, SignatureStyle(), "gif", out_dir=tmp_path)


# ------------------------------------------------------------------ drawing data

def test_drawing_is_smoothed_and_normalised():
    raw = [[(100 + i * 3, 200 + (i % 2) * 2, 0.6) for i in range(60)], [(400, 150, 1.0)]]
    art = service.signature_from_drawing(service.DrawingInput(raw, pen_width=6))
    assert len(art.strokes) == 2
    x0, y0, _, _ = art.bbox()
    assert (round(x0, 6), round(y0, 6)) == (0, 0)
    ys = [p[1] for p in art.strokes[0][5:-5]]
    assert max(ys) - min(ys) < 2.0  # the 2 px zig-zag jitter is smoothed out
    widths = [p[2] for p in art.strokes[0]]
    assert max(widths) <= 6 and min(widths) < max(widths)  # tapered ends
    with pytest.raises(ValidationError):
        service.signature_from_drawing(service.DrawingInput([]))


# ------------------------------------------------------------------ library

def test_library_crud_search_and_persistence(tmp_path, name_sigs):
    lib = SignatureLibrary(tmp_path / "sigs")
    events = []
    lib.subscribe(lambda: events.append(1))
    a = lib.create("Work signature", name_sigs[0].art, mode="name", input_name="Alexander Thompson",
                   initials="AT", style=SignatureStyle(color="#1d3f9e", thickness=1.4), params={"seed": 1})
    b = lib.create("Initials", name_sigs[1].art, mode="abstract", input_name="Alexander Thompson")
    assert len(lib.list()) == 2 and len(events) == 2
    assert [s.id for s in lib.list("initials")] == [b.id]
    assert [s.id for s in lib.list("abstract")] == [b.id]

    fresh = SignatureLibrary(tmp_path / "sigs")  # persisted on disk
    got = fresh.get(a.id)
    assert got.name == "Work signature" and got.style.color == "#1d3f9e" and got.style.thickness == 1.4
    assert got.initials == "AT" and got.params == {"seed": 1} and got.mode == "name"
    assert got.art.to_list() == a.art.to_list() and got.original_style == got.style

    lib.rename(a.id, "  Renamed   signature ")
    lib.update(a.id, style=SignatureStyle(color="#b3202a"))
    got = SignatureLibrary(tmp_path / "sigs").get(a.id)
    assert got.name == "Renamed signature" and got.style.color == "#b3202a"
    assert got.original_style.color == "#1d3f9e"  # reset target preserved

    lib.delete(b.id)
    assert [s.id for s in lib.list()] == [a.id]
    with pytest.raises(SignatureNotFound):
        lib.get(b.id)
    with pytest.raises(ValueError):
        lib.rename(a.id, "   ")


def test_library_rejects_bad_ids_and_skips_corrupt_files(tmp_path, name_sigs):
    lib = SignatureLibrary(tmp_path / "sigs")
    for bad in ("../settings", "..\\x", "abc", ""):
        with pytest.raises(SignatureNotFound):
            lib.get(bad)
    (tmp_path / "sigs" / ("0" * 32 + ".json")).write_text("{broken", encoding="utf-8")
    lib.create("ok", name_sigs[0].art, mode="name")
    assert [s.name for s in lib.list()] == ["ok"]
    with pytest.raises(ValueError):
        lib.create("empty", SignatureArt([]), mode="name")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_library_files_are_private(tmp_path, name_sigs):
    lib = SignatureLibrary(tmp_path / "sigs")
    sig = lib.create("x", name_sigs[0].art, mode="name")
    assert (tmp_path / "sigs").stat().st_mode & 0o077 == 0
    assert (tmp_path / "sigs" / f"{sig.id}.json").stat().st_mode & 0o077 == 0


# ------------------------------------------------------------------ images

def _white(path, size=(800, 500), fmt="PNG"):
    Image.new("RGB", size, (255, 255, 255)).save(path, fmt)
    return path


def _ink_bbox(img, threshold=200):
    gray = img.convert("L").point(lambda v: 255 if v < threshold else 0)
    return gray.getbbox()


def test_image_export_maps_coordinates_exactly(tmp_path, name_sigs):
    src = _white(tmp_path / "scan.png")
    before = sha(src)
    art = name_sigs[0].art
    layer = service.initial_layer(art, 800, 500, cx=600, cy=120, fraction=0.3)
    out = service.apply_signatures_to_image(src, [layer], "png", out_dir=tmp_path / "out")
    assert sha(src) == before and out.name == "scan_signed.png"
    img = Image.open(out)
    assert img.size == (800, 500)
    x0, y0, x1, y1 = _ink_bbox(img)
    margin = art.max_width() * layer.width / art.size[0] + 2
    assert abs((x0 + x1) / 2 - 600) < margin and abs((y0 + y1) / 2 - 120) < margin + 4
    assert x0 >= 600 - layer.width / 2 - margin and x1 <= 600 + layer.width / 2 + margin
    assert y0 >= 120 - layer.height / 2 - margin and y1 <= 120 + layer.height / 2 + margin


def test_image_rotation_opacity_colour_and_layers(tmp_path, name_sigs):
    src = _white(tmp_path / "photo.png", (1000, 1000))
    art = name_sigs[0].art
    rotated = service.initial_layer(art, 1000, 1000, cx=250, cy=500, fraction=0.4, rotation=90)
    faint = service.initial_layer(art, 1000, 1000, cx=700, cy=200, fraction=0.3, opacity=0.4, color="#b3202a",
                                  flip_h=True)
    out = service.apply_signatures_to_image(src, [rotated, faint], "png", out_dir=tmp_path)
    img = Image.open(out).convert("RGB")
    left = _ink_bbox(img.crop((0, 0, 500, 1000)))
    assert left[3] - left[1] > (left[2] - left[0]) * 2  # vertical after rotating 90 degrees
    right = img.crop((500, 0, 1000, 500))
    darkest = min(pixels(right), key=sum)
    # 40 % red over white: R stays high, G/B drop to ~255 - 0.4 * (255 - 32)
    assert darkest[0] > 200 and 150 < darkest[1] < 175 and 150 < darkest[2] < 175
    assert _ink_bbox(img.crop((0, 600, 1000, 1000)), threshold=250) is None or \
        _ink_bbox(img.crop((500, 600, 1000, 1000)), threshold=250) is None


@pytest.mark.parametrize("fmt, ext, mode", [("jpg", ".jpg", "RGB"), ("webp", ".webp", "RGB"), ("png", ".png", "RGB")])
def test_image_formats_preserve_dimensions(tmp_path, name_sigs, fmt, ext, mode):
    src = _white(tmp_path / "photo.jpg", (640, 480), "JPEG")
    layer = service.initial_layer(name_sigs[0].art, 640, 480)
    out = service.apply_signatures_to_image(src, [layer], fmt, quality=92, out_dir=tmp_path / "o")
    img = Image.open(out)
    assert out.suffix == ext and img.size == (640, 480) and img.mode == mode


def test_transparent_png_keeps_alpha(tmp_path, name_sigs):
    src = tmp_path / "logo.png"
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(src)
    out = service.apply_signatures_to_image(src, [service.initial_layer(name_sigs[0].art, 300, 200)], "png",
                                            out_dir=tmp_path / "o")
    img = Image.open(out)
    assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 0 and img.getchannel("A").getextrema()[1] > 200


def test_exif_orientation_is_applied(tmp_path, name_sigs):
    src = tmp_path / "phone.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 CW on display
    Image.new("RGB", (400, 300), "white").save(src, "JPEG", exif=exif.tobytes())
    assert compose.load_image(src).size == (300, 400)
    out = service.apply_signatures_to_image(src, [service.initial_layer(name_sigs[0].art, 300, 400)], "jpg",
                                            out_dir=tmp_path / "o")
    assert Image.open(out).size == (300, 400)


def test_image_input_validation(tmp_path, name_sigs):
    bad = tmp_path / "fake.png"
    bad.write_bytes(b"not an image")
    layer = service.initial_layer(name_sigs[0].art, 100, 100)
    with pytest.raises(ValidationError):
        service.apply_signatures_to_image(bad, [layer], out_dir=tmp_path)
    gif = tmp_path / "a.gif"
    Image.new("RGB", (10, 10)).save(gif)
    with pytest.raises(ValidationError, match="JPG, JPEG, PNG or WEBP"):
        compose.validate_image_input(gif)
    src = _white(tmp_path / "ok.png")
    with pytest.raises(ValidationError):
        compose.apply_to_image(src, [layer], src)
    with pytest.raises(ValidationError):
        service.apply_signatures_to_image(src, [], out_dir=tmp_path)


# ------------------------------------------------------------------ PDF

def _pdf(path, pages=3, rotate_last=False):
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), f"Contract page {i + 1}", fontsize=14)
    if rotate_last:
        doc[-1].set_rotation(90)
    doc.save(path)
    doc.close()
    return path


def _render(path, index, zoom=1.0):
    with pymupdf.open(path) as d:
        pix = d[index].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def test_pdf_signing_preserves_document_and_maps_coordinates(tmp_path, name_sigs):
    src = _pdf(tmp_path / "contract.pdf", pages=3)
    before = sha(src)
    art = name_sigs[0].art
    layer = service.initial_layer(art, 595, 842, cx=420, cy=720, fraction=0.28)
    out = service.apply_signatures_to_pdf(src, {0: [layer], 2: [layer.copy(cx=150, cy=100, rotation=-30)]},
                                          out_dir=tmp_path / "out")
    assert sha(src) == before and out.name == "contract_signed.pdf"
    with pymupdf.open(out) as d, pymupdf.open(src) as o:
        assert d.page_count == 3
        assert [p.rect for p in d] == [p.rect for p in o]
        assert [p.get_text().strip() for p in d] == [p.get_text().strip() for p in o]
        assert not d[0].get_images()  # vector signature, no raster image added
    page1 = _render(out, 0)
    x0, y0, x1, y1 = _ink_bbox(page1.crop((200, 500, 595, 842)))
    cx, cy = 200 + (x0 + x1) / 2, 500 + (y0 + y1) / 2
    assert abs(cx - 420) < 8 and abs(cy - 720) < 10
    assert _render(out, 1).tobytes() == _render(src, 1).tobytes()  # untouched page
    assert _ink_bbox(_render(out, 2).crop((0, 0, 400, 300))) is not None


def test_pdf_rotated_page_uses_visible_coordinates(tmp_path, name_sigs):
    src = _pdf(tmp_path / "rot.pdf", pages=1, rotate_last=True)
    with pymupdf.open(src) as d:
        w, h = d[0].rect.width, d[0].rect.height
    assert (w, h) == (842, 595)  # landscape as displayed
    layer = service.initial_layer(name_sigs[0].art, w, h, cx=700, cy=500, fraction=0.2)
    out = service.apply_signatures_to_pdf(src, {0: [layer]}, out_dir=tmp_path / "o")
    img = _render(out, 0)
    assert img.size == (842, 595)
    x0, y0, x1, y1 = _ink_bbox(img.crop((500, 350, 842, 595)))
    assert abs(500 + (x0 + x1) / 2 - 700) < 8 and abs(350 + (y0 + y1) / 2 - 500) < 10


def test_pdf_opacity_and_errors(tmp_path, name_sigs):
    src = _pdf(tmp_path / "c.pdf", pages=1)
    layer = service.initial_layer(name_sigs[0].art, 595, 842, opacity=0.5)
    out = service.apply_signatures_to_pdf(src, {0: [layer]}, out_dir=tmp_path / "o")
    # signature area only (the page text above is black)
    darkest = min(pixels(_render(out, 0, 2).convert("L").crop((2 * 150, 2 * 350, 2 * 445, 2 * 490))))
    assert 120 < darkest < 145  # 50 % black, and no darker overlaps
    with pytest.raises(ValidationError, match="does not exist"):
        service.apply_signatures_to_pdf(src, {5: [layer]}, out_dir=tmp_path / "o")
    with pytest.raises(ValidationError, match="at least one"):
        service.apply_signatures_to_pdf(src, {0: []}, out_dir=tmp_path / "o")
    assert not list((tmp_path / "o").glob("c_signed (*.pdf"))  # failed exports leave no files


def test_layer_validation(name_sigs):
    layer = Layer(name_sigs[0].art, 10, 10, 0, 10)
    with pytest.raises(ValueError):
        layer.validate()
    with pytest.raises(ValueError):
        Layer(name_sigs[0].art, 10, 10, 10, 10, color="red").validate()
