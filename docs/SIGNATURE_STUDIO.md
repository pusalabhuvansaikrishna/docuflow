# Signature Studio

Signature Studio creates handwritten signatures, stores them in a local library and places them on images
and PDF pages. Everything runs on your computer: Signature Studio makes no network calls and uses no paid APIs or
external signature services.

> Signature artwork is a picture of handwriting for your own authorised use. It is **not** identity
> verification and **not** a certified, cryptographic digital signature.

## Using it

The **SIGNATURE STUDIO** section of the sidebar has five pages:

| Page | What it does |
|---|---|
| Signature Generator | Type your name, choose a mode and style, click **Generate**. You get 8–12 variations. Each one has **Select**, **Customise**, **Save**, **Download** (PNG/SVG) and **Copy**. The selected variation can be sent straight to **Place on image** or **Sign PDF**. |
| Draw Signature | Sign with a mouse, touchscreen or stylus (pen pressure is used when the device reports it). Pen width, black/blue/red/custom ink, undo/redo/clear, live transparent preview, save, export, copy. |
| Place on Image | Open, drop or paste a JPG/PNG/WEBP image, or pick one from Docuflow's recent files. Add signatures from the left panel (click, double-click or drag), create a new one without leaving the editor, or paste one (Ctrl+V). Export PNG, JPEG or WEBP at the original resolution, or copy the result. |
| Sign PDF | Open a PDF, place signatures on any page, move between pages (toolbar, page list or PgUp/PgDn), **Copy to pages…** (e.g. `all`, `1-3`, `last`), export a new PDF. |
| My Signatures | Search, rename, customise, download, copy and delete saved signatures, or send one to the image/PDF editor. |

### Generation modes

* **Name-based** writes every letter of the name, in order, as connected handwriting. Supported: Latin
  letters including accented ones (é, ñ, ü, ł, ø, ß, æ...), digits, hyphens, apostrophes and periods. Other
  scripts are rejected with a clear message; you can draw those signatures instead.
* **Abstract** makes signature-like marks from the initials and the name: initials with a flowing scribble,
  partially readable names, monograms, minimal marks, looped initials, fast zigzags, surname-led marks and
  initials with a paraph (underline loop).

Controls: style (Mixed, Classic, Executive, Elegant, Rapid, Compact, Upright), complexity (1–5: flourishes,
loops, underlines), stroke thickness, slant, width and height (letter proportions), number of variations and ink.

### Image and PDF editor

* Drag a signature to move it. Corner handles resize it (the aspect ratio is kept). The round handle above it
  rotates it (hold Shift to snap to 15°).
* The right panel edits the selected signature: ink, opacity, thickness, width, rotation, centre position,
  flip horizontal/vertical, duplicate, reset and delete.
* Every signature is an independent layer, so you can place several and edit each one separately.
* Toolbar: undo/redo, zoom in/out, actual size, fit, **Preview** (hides the handles), **Reset** (removes all
  signatures), export.
* Keyboard: Ctrl+Z / Ctrl+Y undo/redo, Delete removes, Ctrl+D duplicates, arrow keys nudge (Shift = 10×),
  Ctrl+V pastes, Ctrl+0 fits, Ctrl+1 shows actual size, mouse wheel zooms, dragging the background pans.
* Originals are never changed. Exports are named `<name>_signed.<ext>` and saved to the output folder from
  Settings, without overwriting existing files. They also appear in **Recent Files**.

## Architecture

Docuflow is a PySide6 desktop application, not a web application. There is no HTTP server, so Signature
Studio's "backend" is a set of plain Python modules with no Qt dependency. The UI calls them directly,
running heavy work on background threads (`ui/workers.run_task`).

```
docuflow/signatures/          UI-independent engine and services
  glyphs.py                   single-stroke handwriting skeletons (a-z, A-Z, 0-9, accents, punctuation)
  geometry.py                 centripetal Catmull-Rom splines, resampling, smooth noise, 2-D affine maps
  generator.py                name-based and abstract synthesis, style presets, 8-12 seeded variations
  outline.py                  variable-width strokes -> filled polygons (shared by every renderer)
  render.py                   SVG export, supersampled transparent PNG (Pillow), raster compositing
  model.py                    SignatureArt (strokes), SignatureStyle, Layer (placement), SavedSignature
  library.py                  My Signatures storage (JSON files in the app data folder)
  compose.py                  apply layers to images (Pillow) and PDF pages (PyMuPDF, vector)
  service.py                  validated entry points used by the UI (see the API mapping below)
docuflow/ui/signature/        Qt pages
  common.py                   previews, ink picker, clipboard, result bar, cross-page signal hub
  customize.py                customisation dialog with an export-accurate canvas preview
  generator_page.py           Signature Generator
  draw_page.py                Draw Signature (DrawCanvas: mouse, touch, tablet pressure)
  workspace.py                shared placement editor: LayerDocument (undo/redo), SignatureItem (handles),
                              WorkspaceView (zoom/pan/drops), PropertiesPanel, SourcePanel, NewSignatureDialog
  image_page.py               Place on Image
  pdf_page.py                 Sign PDF
  library_page.py             My Signatures
```

Integration points in existing code: `ui/navigation.py` (new sidebar section; the entries now scroll when the
window is short), `ui/main_window.py` (pages plus the "use this signature" routing), `ui/icons.py` (new icons).
The existing **PDF Tools → Sign PDF** tool, which stamps a signature image file at a fixed position, is unchanged.

### Generation engine

A signature is **vector strokes**: lists of `(x, y, width)` samples. Generated and drawn signatures use the
same format, so customising, exporting and placing work the same way for both.

1. **Hand.** Each variation picks a style preset and jitters it with a seeded RNG: slant, letter width/height,
   capital size, spacing, size decay towards the end, baseline drift and uphill tilt, ascender/descender loop
   size, letter-joining habits (lifting before capitals, joining first and last name), i-dot style
   (dot/dash/circle), long t-bars, entry strokes and flourishes (underline, double underline, swoosh back
   under the name, rising or flat tail). Structural choices rotate so that neighbouring variations look clearly
   different, not just recoloured or rescaled.
2. **Layout.** Letters come from hand-made pen skeletons (`glyphs.py`), not from fonts. Every control point is
   jittered. Each letter gets its own scale and baseline offset. Joining letters continue one pen stroke: the
   lead-in of the next letter is dropped, so the exit stroke flows into it. Dots, crossbars and accents are
   added as separate, delayed strokes, the way people write them.
3. **Abstract marks** reuse the real letters but low-pass filter the pen path where "legibility" is low: loops
   collapse into humps and waves that keep the rhythm of the name.
4. **Pen simulation.** The path is smoothed (centripetal Catmull-Rom), resampled evenly and given a subtle
   tremor. The pen width depends on direction (down-strokes are heavier), curvature (slower pen, more ink),
   slowly varying pressure noise, and tapering at the start and end of each stroke.

Same seed + same settings = identical output, which `tests/test_signatures.py` checks.

### One geometry for every output

`outline.py` turns each stroke into smooth polygon "bands" plus round discs at sharp turns and stroke ends.
All polygons have the same orientation, so filling them together with the non-zero rule gives their exact
union. Because of that, opacity is uniform: overlapping pieces never darken each other (also tested). The same
polygons are used by:

* the Qt previews and editor items (`QPainterPath`, winding fill),
* SVG export (one `<path>` per pen stroke, plus a hidden group with editable centre-line paths),
* PNG export and image compositing (Pillow, 6× supersampled coverage mask: 37 alpha levels for smooth edges),
* PDF placement (PyMuPDF vector paths, one filled path per layer with fill opacity; no raster images added).

### Coordinates

* Image editor: scene units are original image pixels after EXIF orientation. Large images (over 36 MP) are
  shown as a downscaled preview pixmap, scaled back up in the scene, so layer coordinates are always
  full-resolution pixels. Zoom and pan only change the view transform, so the exported position matches the
  preview.
* PDF editor: scene units are PDF points in the page's visible coordinate system (rotation applied, y down).
  Pages are rendered at a resolution that follows the zoom level, at most 6×. On export, layers are drawn on
  an overlay page of the visible size and stamped with Docuflow's existing rotation-aware helper
  (`pdf_engine.overlay_onto`), so rotated pages work correctly (tested).
* A `Layer` is the centre, width and height of the signature's centre-line box, plus rotation, flips, colour,
  opacity and thickness. `Layer.transform()` is the single art-to-target mapping that every renderer uses.

## API mapping

The requested REST endpoints map to functions in `docuflow/signatures/service.py`:

| Requested endpoint | Docuflow function |
|---|---|
| `POST /api/signatures/generate` | `generate_signatures(GenerationRequest)` |
| `POST /api/signatures/draw` | `signature_from_drawing(DrawingInput)` |
| `GET /api/signatures` | `list_signatures(query="")` |
| `POST /api/signatures` | `save_signature(name, art, mode=..., input_name=..., initials=..., style=..., params=...)` |
| `GET /api/signatures/{id}` | `get_signature(id)` |
| `PUT /api/signatures/{id}` | `update_signature(id, name=..., style=...)` |
| `DELETE /api/signatures/{id}` | `delete_signature(id)` |
| `POST /api/signatures/export` | `export_signature(art, style, "png" \| "svg", name, out_dir)` |
| `POST /api/images/apply-signature` | `apply_signatures_to_image(src, layers, fmt, quality, out_dir)` |
| `POST /api/documents/apply-signature` | `apply_signatures_to_pdf(src, {page_index: [layers]}, out_dir)` |

Request and response types are dataclasses (`GenerationRequest`, `DrawingInput`, `SignatureStyle`, `Layer`,
`SavedSignature`, `GeneratedSignature`), validated in `validated()` / `validate()` methods. Pydantic and
FastAPI were not added: Docuflow uses neither, and adding a web server to a desktop app would add
dependencies and an attack surface without any benefit. User-facing errors are raised as
`docuflow.core.errors.ValidationError`, like the rest of the app.

## Storage (database changes)

No new database. Docuflow keeps its data as JSON files in the per-user app data folder
(`%LOCALAPPDATA%\Docuflow`, `~/Library/Application Support/Docuflow`, `~/.local/share/docuflow`, or
`DOCUFLOW_HOME`), and Signature Studio follows the same pattern:

```
<app data>/signatures/<32-hex-id>.json
{
  "id", "name", "mode" (name|abstract|drawn), "input_name", "initials",
  "style": {color, thickness, opacity, scale, width_pct, height_pct, rotation, flip_h, flip_v,
            background, padding, canvas_w, canvas_h, anchor},
  "original_style": {... used by "Reset" in the customise dialog ...},
  "params": {generator settings: style, seed, complexity, thickness, slant, width, height, ...},
  "created", "updated", "strokes": [[[x, y, width], ...], ...], "format": 1
}
```

* Files are written atomically (temp file + replace). Unreadable files are skipped, not fatal.
* IDs are validated against `^[0-9a-f]{32}$`, so no path traversal.
* On macOS/Linux the folder is created with mode 0700 and the files with 0600. On Windows the per-user
  `%LOCALAPPDATA%` folder already restricts access to the user.
* Signatures are never served over a URL, uploaded or logged. Logs contain only signature IDs.

## Security and validation

* Inputs: images must be JPG/JPEG/PNG/WEBP and pass Docuflow's magic-byte check, up to 200 MB (decompression
  bombs are blocked by Pillow's pixel limit, 250 MP). PDFs must pass the PDF signature check, up to 1 GB.
  Password-protected PDFs need to be unlocked with Docuflow's Unlock tool first.
* An export refuses to overwrite its source. Failed exports leave no partial file.
* Drawing input is limited to 500 strokes and 60,000 points. Names are limited to 60 characters.

## Dependencies and configuration

No new dependencies. Signature Studio uses packages Docuflow already requires: PySide6-Essentials (QtSvg is
included), Pillow and PyMuPDF. No new environment variables or settings.

## Running and testing

```bash
python app.py                                    # or start.bat / start.sh
python -m pytest tests -q                        # whole suite
python -m pytest tests/test_signatures.py -q     # engine, storage, PNG/SVG, image + PDF compositing
python -m pytest tests/test_signature_ui.py -q   # UI workflows (Qt offscreen)
```

On a headless machine, set `QT_QPA_PLATFORM=offscreen`, as CI does.

The UI tests drive real widgets. They generate, select, customise, save and download signatures. They draw
with simulated mouse and stylus events (pressure, undo/redo/clear). In the image editor they drag, resize and
rotate signatures with real mouse events on the canvas, change opacity, colour and flips, add a second layer,
undo/redo, zoom, and export, then check the output pixels. In the PDF editor they navigate pages, copy to
pages, export, and check page count, page sizes, text and signature pixels on every page. They also cover
library search, rename and delete, clipboard copy and paste, and the generate/draw dialog inside the editor.

## Known limitations

* The generator covers Latin-script names. Other scripts (Cyrillic, Greek, Arabic, CJK...) aren't
  generated; use Draw Signature for them.
* Pasting an arbitrary picture (not a Docuflow signature) into the image editor opens it as the base image.
  It isn't added as a signature layer: signature layers are vector strokes.
* The JPEG/WEBP export keeps the ICC colour profile and DPI but drops other EXIF metadata (orientation is
  applied to the pixels; GPS and camera data are not copied).
* Clipboard images are standard bitmaps. Most apps paste them with transparency (PNG data is offered too),
  but some older apps flatten transparency to black or white.
