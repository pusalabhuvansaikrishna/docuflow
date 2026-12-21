"""Registry of every tool shown in the application."""
from __future__ import annotations

from docuflow.config.settings import settings
from docuflow.core.dependency_manager import deps
from docuflow.core.operations import Operation, Option, Registry
from docuflow.engines.image_engine import FORMAT_CHOICES
from docuflow.engines.pdf_engine import POSITIONS
from docuflow.services import image_service, ocr_service, office_service, pdf_service, security_service

registry = Registry()
add = registry.add

S = settings


# ------------------------------------------------------------------ availability

def _office():
    import sys
    ok = deps().available("libreoffice") or deps().available("msoffice")
    if ok:
        return True, ""
    from docuflow.core.dependency_manager import hint
    need = "LibreOffice or Microsoft Office" if sys.platform == "win32" else "LibreOffice"
    return False, f"Requires {need} for document conversion. Install: {hint('libreoffice')}"


def _office_or_text():
    return True, ""  # .txt works natively; other formats are checked per file by the engine


def _tesseract():
    from docuflow.core.dependency_manager import hint
    ok = deps().available("tesseract")
    return ok, "" if ok else f"Requires Tesseract OCR. Install: {hint('tesseract')}"


# ------------------------------------------------------------------ shared options

def pages_opt(default="all", label="Pages", help_="e.g. 1-3, 5, 8-  |  all  |  odd  |  even  |  last"):
    return Option("pages", label, "pages", default=default, help=help_, placeholder="all")


def position_opt(default):
    return Option("position", "Position", "choice", default=default, choices=POSITIONS)


def quality_opt(default=None, label="Quality"):
    return Option("quality", label, "int", default=default if default is not None else (lambda: S().get("image_quality")),
                  minimum=1, maximum=100, suffix=" %")


def image_format_opt(include_keep=True, default="keep", key="format", label="Output format"):
    choices = ([("keep", "Same as original")] if include_keep else []) + FORMAT_CHOICES
    return Option(key, label, "choice", default=default, choices=choices)


BACKGROUND = Option("background", "Background colour", "color", default="#FFFFFF",
                    help="Used where transparency must be removed (e.g. PNG to JPG).")
ANIMATED = Option("animated", "Animated images", "choice", default="frames",
                  choices=[("frames", "Export every frame as a separate image"), ("first", "Keep only the first frame")],
                  help="Applies only when the output format cannot store animation.")

PDF = ("pdf",)
IMAGES = ("image",)

# ================================================================== PDF tools

add(Operation("pdf_merge", "Merge PDF", "pdf", "merge", "Combine several PDFs into one, in the order you choose.",
              PDF, pdf_service.merge, mode="combine", min_inputs=2, reorderable=True, keywords="combine join",
              options=[Option("bookmarks", "Add a bookmark for each file", "bool", default=True)]))

add(Operation("pdf_split", "Split PDF", "pdf", "split", "Split into single pages, page ranges or equal parts.",
              PDF, pdf_service.split, keywords="separate pages ranges",
              options=[
                  Option("mode", "Split mode", "choice", default="each", choices=[
                      ("each", "Every page into its own file"), ("ranges", "Custom ranges (one file per range)"),
                      ("every_n", "Every N pages"), ("extract", "Extract selected pages into one file")]),
                  Option("ranges", "Ranges", "pages", default="1-2, 3-", placeholder="1-3, 4-6, 7-",
                         help="Each comma-separated range becomes one file.", visible_if={"mode": ("ranges", "extract")}),
                  Option("every_n", "Pages per file", "int", default=2, minimum=1, maximum=10000,
                         visible_if={"mode": ("every_n",)}),
              ]))

add(Operation("pdf_extract", "Extract Pages", "pdf", "file-output", "Copy selected pages into a new PDF.",
              PDF, pdf_service.extract_pages, keywords="select pages",
              options=[Option("ranges", "Pages to extract", "pages", default="1", placeholder="1, 3-5")]))

add(Operation("pdf_compress", "Compress PDF", "pdf", "minimize", "Reduce file size while keeping text readable.",
              PDF, pdf_service.compress, keywords="shrink reduce size optimize", requires=("ghostscript",),
              options=[
                  Option("preset", "Compression", "choice", default=lambda: S().get("pdf_compression_preset"), choices=[
                      ("low", "Low - best quality (300 dpi images)"), ("medium", "Medium - recommended (150 dpi)"),
                      ("high", "High - smallest file (72 dpi)"), ("custom", "Custom")]),
                  Option("dpi", "Image resolution", "int", default=150, minimum=36, maximum=600, suffix=" dpi",
                         visible_if={"preset": ("custom",)}, help="Images above this resolution are downsampled."),
                  Option("jpeg_quality", "JPEG quality", "int", default=70, minimum=10, maximum=100, suffix=" %",
                         visible_if={"preset": ("custom",)}),
                  Option("grayscale", "Convert to grayscale", "bool", default=False),
              ]))

for fmt, label in (("jpg", "JPG"), ("png", "PNG"), ("tiff", "TIFF")):
    opts = [pages_opt(), Option("dpi", "Resolution", "int", default=lambda: S().get("default_dpi"), minimum=36,
                                maximum=600, suffix=" dpi"),
            Option("color", "Colour", "choice", default="color", choices=[("color", "Colour"), ("gray", "Grayscale")])]
    if fmt == "jpg":
        opts.insert(2, quality_opt(90, "JPEG quality"))
    if fmt == "tiff":
        opts.append(Option("tiff_multipage", "Save as a single multi-page TIFF", "bool", default=False))
    add(Operation(f"pdf_to_{fmt}", f"PDF to {label}", "pdf", "image-down",
                  f"Export PDF pages as {label} images.", PDF,
                  {"jpg": pdf_service.to_jpg, "png": pdf_service.to_png, "tiff": pdf_service.to_tiff}[fmt],
                  keywords="render image export pages", options=opts))

add(Operation("images_to_pdf", "Images to PDF", "pdf", "images", "Combine JPG, PNG, WEBP, TIFF... into a PDF.",
              IMAGES, pdf_service.images_to_pdf, mode="combine", reorderable=True, keywords="jpg png convert",
              options=[
                  Option("output", "Output", "choice", default="single",
                         choices=[("single", "One PDF with all images"), ("separate", "One PDF per image")]),
                  Option("page_size", "Page size", "choice", default="fit", choices=[
                      ("fit", "Same as image"), ("a4", "A4"), ("letter", "Letter"), ("legal", "Legal"), ("a3", "A3")]),
                  Option("orientation", "Orientation", "choice", default="auto",
                         choices=[("auto", "Automatic"), ("portrait", "Portrait"), ("landscape", "Landscape")],
                         visible_if={"page_size": ("a4", "letter", "legal", "a3")}),
                  Option("margin", "Margin", "int", default=0, minimum=0, maximum=100, suffix=" mm"),
              ]), also_in=("image",))

add(Operation("pdf_to_word", "PDF to Word", "pdf", "file-type", "Convert to an editable DOCX document.",
              PDF, pdf_service.to_word, keywords="docx convert editable",
              notes="Layout is reconstructed: text, images and simple tables become editable. Complex layouts, "
                    "forms and unusual fonts may differ from the original. Scanned pages need OCR first.",
              options=[pages_opt()]), also_in=("word",))

add(Operation("pdf_to_excel", "PDF to Excel", "pdf", "sheet", "Extract tables into an XLSX workbook.",
              PDF, pdf_service.to_excel, keywords="xlsx tables convert",
              notes="Tables are detected heuristically. Borderless or complex tables may need manual review.",
              options=[
                  pages_opt(),
                  Option("layout", "Sheets", "choice", default="per_table", choices=[
                      ("per_table", "One sheet per table"), ("per_page", "One sheet per page"), ("single", "All tables in one sheet")]),
                  Option("convert_numbers", "Convert numeric text to numbers", "bool", default=True),
                  Option("text_fallback", "Export text lines from pages without tables", "bool", default=True),
              ]), also_in=("excel",))

add(Operation("pdf_to_powerpoint", "PDF to PowerPoint", "pdf", "presentation", "Turn each page into a slide.",
              PDF, pdf_service.to_powerpoint, keywords="pptx slides convert",
              notes="'Page images' keeps the exact look but is not editable. 'Editable text' recreates text boxes "
                    "and images with approximate layout.",
              options=[
                  pages_opt(),
                  Option("mode", "Slide content", "choice", default="image", choices=[
                      ("image", "Page images (exact look, not editable)"), ("editable", "Editable text and images (approximate)")]),
                  Option("dpi", "Image resolution", "int", default=150, minimum=72, maximum=300, suffix=" dpi",
                         visible_if={"mode": ("image",)}),
              ]), also_in=("powerpoint",))

add(Operation("pdf_to_text", "PDF to Text", "pdf", "text", "Extract the text layer to a TXT file.",
              PDF, pdf_service.to_text, keywords="txt extract",
              options=[
                  pages_opt(),
                  Option("mode", "Text layout", "choice", default="reading", choices=[
                      ("reading", "Reading order"), ("layout", "Preserve physical layout (Poppler)")]),
                  Option("page_separators", "Insert page separators", "bool", default=True),
              ]))

add(Operation("office_to_pdf", "Office to PDF", "pdf", "file-input",
              "Convert Word, Excel, PowerPoint, RTF and TXT documents to PDF.",
              ("word", "excel", "powerpoint", "rtf", "text"), office_service.to_pdf,
              keywords="docx xlsx pptx doc xls ppt rtf txt convert", availability=_office_or_text,
              notes="Uses LibreOffice (headless) or Microsoft Office locally. Macros are never executed.",
              options=[Option("font_size", "Text font size (TXT files)", "int", default=10, minimum=6, maximum=24, suffix=" pt")]))

add(Operation("pdf_organize", "Organize Pages", "pdf", "layout-grid",
              "Visually reorder, rotate, delete, insert and extract pages.",
              PDF, None, custom_page="organizer", keywords="reorder rotate delete insert blank thumbnails edit"))

add(Operation("pdf_rotate", "Rotate Pages", "pdf", "rotate-cw", "Rotate all or selected pages.",
              PDF, pdf_service.rotate, keywords="turn orientation",
              options=[Option("angle", "Rotation", "choice", default=90, choices=[
                  (90, "90 degrees clockwise"), (180, "180 degrees"), (270, "90 degrees counter-clockwise")]),
                  pages_opt()]))

add(Operation("pdf_delete", "Delete Pages", "pdf", "trash", "Remove selected pages from a PDF.",
              PDF, pdf_service.delete_pages, keywords="remove",
              options=[pages_opt("1", "Pages to delete")]))

WHERE = [Option("where", "Insert at", "choice", default="end", choices=[
    ("start", "Beginning"), ("end", "End"), ("after", "After page...")]),
    Option("after_page", "After page", "int", default=1, minimum=0, maximum=100000, visible_if={"where": ("after",)})]

add(Operation("pdf_insert", "Insert Pages", "pdf", "file-plus", "Insert pages from another PDF.",
              PDF, pdf_service.insert_pdf, keywords="add combine",
              options=[Option("insert_file", "PDF to insert", "file", file_filter="PDF files (*.pdf)", required=True),
                       Option("insert_pages", "Pages to insert", "pages", default="all"), *WHERE]))

add(Operation("pdf_blank", "Add Blank Pages", "pdf", "file", "Insert empty pages anywhere.",
              PDF, pdf_service.add_blank, keywords="empty insert",
              options=[Option("count", "Number of pages", "int", default=1, minimum=1, maximum=500), *WHERE,
                       Option("size", "Page size", "choice", default="same", choices=[
                           ("same", "Same as neighbouring page"), ("a4", "A4"), ("letter", "Letter")])]))

add(Operation("pdf_page_numbers", "Page Numbers", "pdf", "hash", "Add page numbers to a PDF.",
              PDF, pdf_service.page_numbers, keywords="numbering footer",
              options=[
                  Option("format", "Format", "choice", default="{n}", choices=[
                      ("{n}", "1"), ("Page {n}", "Page 1"), ("Page {n} of {total}", "Page 1 of 10"), ("{n} / {total}", "1 / 10")]),
                  position_opt("bottom-center"),
                  Option("start", "First number", "int", default=1, minimum=0, maximum=100000),
                  Option("font_size", "Font size", "int", default=10, minimum=5, maximum=72, suffix=" pt"),
                  Option("margin", "Margin", "int", default=12, minimum=0, maximum=100, suffix=" mm"),
                  Option("color", "Colour", "color", default="#000000"),
                  Option("skip_first", "Skip the first page (cover)", "bool", default=False),
                  pages_opt(),
              ]))

add(Operation("pdf_watermark", "Watermark", "pdf", "stamp", "Stamp text or an image over your pages.",
              PDF, pdf_service.watermark, keywords="stamp confidential draft",
              options=[
                  Option("kind", "Watermark type", "choice", default="text", choices=[("text", "Text"), ("image", "Image")]),
                  Option("text", "Text", "text", default="CONFIDENTIAL", visible_if={"kind": ("text",)}),
                  Option("font_size", "Font size", "int", default=60, minimum=6, maximum=300, suffix=" pt",
                         visible_if={"kind": ("text",)}),
                  Option("color", "Colour", "color", default="#9AA3AF", visible_if={"kind": ("text",)}),
                  Option("image_file", "Image", "file", file_filter="Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)",
                         visible_if={"kind": ("image",)}),
                  Option("scale", "Image width", "int", default=40, minimum=5, maximum=100, suffix=" % of page",
                         visible_if={"kind": ("image",)}),
                  Option("opacity", "Opacity", "int", default=30, minimum=5, maximum=100, suffix=" %"),
                  Option("angle", "Rotation", "int", default=45, minimum=-180, maximum=180, suffix=" degrees",
                         visible_if={"kind": ("text",)}),
                  position_opt("center"),
                  Option("layer", "Layer", "choice", default="over",
                         choices=[("over", "Over the content"), ("under", "Behind the content")]),
                  pages_opt(),
              ]))

OFFSETS = [Option("margin", "Margin from edge", "int", default=15, minimum=0, maximum=200, suffix=" mm"),
           Option("offset_x", "Shift right", "float", default=0, minimum=-1000, maximum=1000, suffix=" mm"),
           Option("offset_y", "Shift down", "float", default=0, minimum=-1000, maximum=1000, suffix=" mm")]

add(Operation("pdf_add_text", "Add Text", "pdf", "type", "Write text or a text annotation onto pages.",
              PDF, pdf_service.add_text, keywords="annotate annotation note comment write",
              options=[
                  Option("text", "Text", "multiline", default="", required=True, placeholder="Text to add"),
                  Option("style", "Insert as", "choice", default="flatten", choices=[
                      ("flatten", "Page text (permanent)"), ("annotation", "Text annotation (editable comment box)")]),
                  Option("font_size", "Font size", "int", default=12, minimum=4, maximum=200, suffix=" pt"),
                  Option("color", "Colour", "color", default="#111827"),
                  position_opt("top-left"), *OFFSETS, pages_opt("1"),
              ]))

add(Operation("pdf_add_image", "Add Image", "pdf", "image-plus", "Place a logo or picture on pages.",
              PDF, pdf_service.add_image, keywords="logo picture annotation stamp",
              options=[
                  Option("image_file", "Image", "file", file_filter="Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)", required=True),
                  Option("width", "Width", "float", default=60, minimum=2, maximum=1000, suffix=" mm"),
                  Option("opacity", "Opacity", "int", default=100, minimum=5, maximum=100, suffix=" %"),
                  position_opt("center"), *OFFSETS, pages_opt("1"),
              ]))

add(Operation("pdf_sign", "Sign PDF", "pdf", "signature", "Add your handwritten signature image.",
              PDF, pdf_service.sign, keywords="signature autograph",
              notes="Places your signature image visually. This is not a certificate-based digital signature.",
              options=[
                  Option("signature_file", "Signature image", "file", file_filter="Images (*.png *.jpg *.jpeg *.webp)", required=True),
                  Option("remove_white", "Make white background transparent", "bool", default=True),
                  Option("width", "Width", "float", default=50, minimum=5, maximum=300, suffix=" mm"),
                  position_opt("bottom-right"), *OFFSETS, pages_opt("last"),
              ]))

add(Operation("pdf_protect", "Protect PDF", "pdf", "lock", "Add a password and set permissions.",
              PDF, security_service.protect, keywords="encrypt password security permissions",
              options=[
                  Option("user_password", "Open password", "password", required=True),
                  Option("owner_password", "Permissions password", "password",
                         help="Optional. Needed to change permissions later. Leave empty to auto-generate."),
                  Option("allow_print", "Printing", "choice", default="high", choices=[
                      ("high", "Allowed"), ("low", "Low resolution only"), ("none", "Not allowed")]),
                  Option("allow_copy", "Allow copying text and images", "bool", default=True),
                  Option("allow_modify", "Allow editing and page assembly", "bool", default=False),
                  Option("allow_annotate", "Allow comments and form filling", "bool", default=True),
                  Option("encryption", "Encryption", "choice", default="aes256", choices=[
                      ("aes256", "AES-256 (recommended)"), ("aes128", "AES-128 (older readers)")]),
              ]))

add(Operation("pdf_unlock", "Unlock PDF", "pdf", "unlock", "Remove a password you know.",
              PDF, security_service.unlock, keywords="decrypt remove password security",
              notes="Requires the correct password. Unknown passwords are never bypassed.",
              options=[Option("password", "Password", "password", required=True)]))

add(Operation("pdf_info", "PDF Info & Security", "pdf", "info", "Check encryption, permissions, scans and metadata.",
              PDF, security_service.info, keywords="encrypted properties metadata scanned check"))

add(Operation("ocr", "OCR - Searchable PDF", "pdf", "scan-text",
              "Recognize text in scanned PDFs and images, locally with Tesseract.",
              ("pdf", "image"), ocr_service.ocr, availability=_tesseract, requires=("tesseract",),
              keywords="scan recognize text searchable tesseract image to text",
              options=[
                  Option("langs", "Languages", "langs", default="eng"),
                  Option("output", "Output", "choice", default="pdf", choices=[
                      ("pdf", "Searchable PDF"), ("txt", "Text file"), ("both", "Searchable PDF and text file")]),
                  Option("mode", "Pages with existing text", "choice", default="skip", choices=[
                      ("skip", "Skip them (recommended)"), ("force", "OCR every page")]),
                  Option("dpi", "OCR resolution", "choice", default=300, choices=[
                      (200, "200 dpi - faster"), (300, "300 dpi - recommended"), (400, "400 dpi - small text")]),
                  pages_opt(),
              ]), also_in=("image",))

# ================================================================== Image tools

add(Operation("img_convert", "Convert Format", "image", "repeat", "Convert between JPG, PNG, WEBP, GIF, TIFF, BMP, ICO.",
              IMAGES, image_service.convert, keywords="jpg png webp gif tiff bmp ico",
              options=[image_format_opt(False, lambda: S().get("image_format") or "png"), quality_opt(), BACKGROUND, ANIMATED]))

add(Operation("img_compress", "Compress Images", "image", "minimize", "Reduce image file size.",
              IMAGES, image_service.compress, keywords="shrink reduce optimize",
              options=[quality_opt(), image_format_opt(),
                       Option("max_dimension", "Limit longest side", "int", default=0, minimum=0, maximum=20000, suffix=" px",
                              help="0 = keep dimensions"),
                       Option("strip_metadata", "Remove metadata (EXIF)", "bool", default=True),
                       Option("png_reduce_colors", "Reduce PNG/GIF colours (lossy, much smaller)", "bool", default=False),
                       BACKGROUND, ANIMATED]))

add(Operation("img_resize", "Resize Images", "image", "scaling", "Resize by pixels, percentage or preset.",
              IMAGES, image_service.resize, keywords="scale dimensions width height",
              options=[
                  Option("mode", "Resize by", "choice", default="dimensions", choices=[
                      ("dimensions", "Custom dimensions"), ("percent", "Percentage"), ("preset", "Preset size")]),
                  Option("width", "Width", "int", default=1920, minimum=0, maximum=30000, suffix=" px",
                         help="0 = automatic from height", visible_if={"mode": ("dimensions",)}),
                  Option("height", "Height", "int", default=0, minimum=0, maximum=30000, suffix=" px",
                         help="0 = automatic from width", visible_if={"mode": ("dimensions",)}),
                  Option("percent", "Scale", "float", default=50, minimum=1, maximum=1000, suffix=" %",
                         visible_if={"mode": ("percent",)}),
                  Option("preset", "Preset", "choice", default="1080p", choices=image_service.RESIZE_PRESET_CHOICES,
                         visible_if={"mode": ("preset",)}),
                  Option("keep_aspect", "Maintain aspect ratio", "bool", default=True, visible_if={"mode": ("dimensions", "preset")}),
                  Option("fit", "When aspect differs", "choice", default="fit", choices=[
                      ("fit", "Fit inside the box"), ("cover", "Fill the box and crop the excess")],
                         visible_if={"mode": ("dimensions", "preset")}),
                  Option("allow_upscale", "Allow enlarging", "bool", default=False),
                  Option("resample", "Resampling", "choice", default="lanczos", choices=[
                      ("lanczos", "Lanczos (best)"), ("bicubic", "Bicubic"), ("bilinear", "Bilinear"), ("nearest", "Nearest (pixel art)")]),
                  image_format_opt(), quality_opt(), BACKGROUND, ANIMATED,
              ]))

add(Operation("img_target_size", "Target File Size", "image", "target", "Shrink images to a size in KB or MB.",
              IMAGES, image_service.target_size, keywords="kb mb limit upload compress",
              options=[
                  Option("target", "Target size", "float", default=200, minimum=1, maximum=100000),
                  Option("unit", "Unit", "choice", default="KB", choices=[("KB", "KB"), ("MB", "MB")]),
                  Option("format", "Output format", "choice", default="keep", choices=[
                      ("keep", "Same as original"), ("jpg", "JPG"), ("webp", "WEBP"), ("png", "PNG")]),
                  Option("allow_resize", "Allow reducing dimensions if needed", "bool", default=True),
                  BACKGROUND, ANIMATED,
              ]))

add(Operation("img_dpi", "Change DPI", "image", "ruler", "Set DPI metadata or resample for print size.",
              IMAGES, image_service.change_dpi, keywords="resolution print ppi",
              options=[
                  Option("dpi", "New DPI", "int", default=300, minimum=1, maximum=4800, suffix=" dpi"),
                  Option("mode", "Method", "choice", default="metadata", choices=[
                      ("metadata", "Change metadata only (pixels unchanged)"),
                      ("resample", "Resample pixels to keep the print size")]),
                  image_format_opt(), quality_opt(), BACKGROUND, ANIMATED,
              ]))

add(Operation("img_crop", "Crop Images", "image", "crop", "Crop to an aspect ratio, margins or a box.",
              IMAGES, image_service.crop, keywords="trim cut",
              options=[
                  Option("mode", "Crop by", "choice", default="aspect", choices=[
                      ("aspect", "Aspect ratio"), ("margins", "Margins"), ("box", "Exact box")]),
                  Option("aspect", "Aspect ratio", "choice", default="1:1", choices=[
                      ("1:1", "1:1 Square"), ("4:3", "4:3"), ("3:2", "3:2"), ("16:9", "16:9"), ("9:16", "9:16"),
                      ("3:4", "3:4"), ("2:3", "2:3"), ("a4", "A4 portrait")], visible_if={"mode": ("aspect",)}),
                  Option("anchor", "Keep", "choice", default="center", choices=[
                      ("center", "Center"), ("start", "Top / left"), ("end", "Bottom / right")], visible_if={"mode": ("aspect",)}),
                  *[Option(k, k.capitalize(), "int", default=0, minimum=0, maximum=30000, suffix=" px",
                           visible_if={"mode": ("margins",)}) for k in ("top", "right", "bottom", "left")],
                  Option("x", "X", "int", default=0, minimum=0, maximum=30000, suffix=" px", visible_if={"mode": ("box",)}),
                  Option("y", "Y", "int", default=0, minimum=0, maximum=30000, suffix=" px", visible_if={"mode": ("box",)}),
                  Option("box_width", "Width", "int", default=800, minimum=1, maximum=30000, suffix=" px", visible_if={"mode": ("box",)}),
                  Option("box_height", "Height", "int", default=600, minimum=1, maximum=30000, suffix=" px", visible_if={"mode": ("box",)}),
                  image_format_opt(), quality_opt(), ANIMATED,
              ]))

add(Operation("img_rotate", "Rotate Images", "image", "rotate-cw", "Rotate by 90/180 degrees or any angle.",
              IMAGES, image_service.rotate, keywords="turn",
              options=[
                  Option("angle", "Rotation", "choice", default="cw90", choices=[
                      ("cw90", "90 degrees clockwise"), ("ccw90", "90 degrees counter-clockwise"), ("180", "180 degrees"),
                      ("custom", "Custom angle")]),
                  Option("custom_angle", "Angle (clockwise)", "float", default=15, minimum=-360, maximum=360, suffix=" degrees",
                         visible_if={"angle": ("custom",)}),
                  Option("expand", "Enlarge canvas to fit", "bool", default=True, visible_if={"angle": ("custom",)}),
                  Option("transparent_fill", "Transparent corners (PNG/WEBP)", "bool", default=False, visible_if={"angle": ("custom",)}),
                  image_format_opt(), quality_opt(), BACKGROUND, ANIMATED,
              ]))

add(Operation("img_flip", "Flip Images", "image", "flip-horizontal", "Mirror horizontally or vertically.",
              IMAGES, image_service.flip, keywords="mirror",
              options=[Option("direction", "Direction", "choice", default="horizontal", choices=[
                  ("horizontal", "Horizontal (left-right)"), ("vertical", "Vertical (upside down)"), ("both", "Both")]),
                  image_format_opt(), quality_opt(), ANIMATED]))

add(Operation("img_color", "Colour Mode", "image", "palette", "Grayscale, black & white, CMYK, RGB or palette.",
              IMAGES, image_service.color_mode, keywords="grayscale black white cmyk rgb colour color",
              options=[
                  Option("mode", "Convert to", "choice", default="gray", choices=[
                      ("gray", "Grayscale"), ("bw", "Black & white (1-bit)"), ("rgb", "RGB"), ("cmyk", "CMYK (JPG/TIFF)"),
                      ("palette", "Indexed palette")]),
                  Option("colors", "Colours", "int", default=256, minimum=2, maximum=256, visible_if={"mode": ("palette",)}),
                  Option("dither", "Dithering", "bool", default=True, visible_if={"mode": ("bw", "palette")}),
                  image_format_opt(), quality_opt(), BACKGROUND, ANIMATED,
              ]))

add(Operation("img_background", "Fill Transparency", "image", "paint-bucket", "Replace transparent areas with a colour.",
              IMAGES, image_service.background, keywords="background transparent alpha flatten",
              options=[Option("background", "Background colour", "color", default="#FFFFFF"),
                       image_format_opt(), quality_opt(), ANIMATED]))

# ================================================================== Office tools

add(Operation("word_to_pdf", "Word to PDF", "word", "file-input", "Convert DOC, DOCX, ODT and RTF to PDF.",
              ("word", "rtf"), office_service.to_pdf, availability=_office, keywords="docx doc rtf odt convert",
              notes="Converted locally with LibreOffice or Microsoft Office. Macros are never executed."))
add(Operation("word_to_text", "Word to Text", "word", "text", "Extract plain text from Word documents.",
              ("word", "rtf"), office_service.word_to_text, keywords="docx txt extract"))
add(Operation("text_to_pdf", "Text / RTF to PDF", "word", "file-text", "Convert TXT and RTF files to PDF.",
              ("text", "rtf"), office_service.to_pdf, keywords="txt rtf convert",
              notes="TXT is converted with the built-in layout engine; RTF needs LibreOffice or Microsoft Word.",
              options=[Option("font_size", "Font size", "int", default=10, minimum=6, maximum=24, suffix=" pt"),
                       Option("font", "Font", "choice", default="mono", choices=[("mono", "Monospace"), ("sans", "Sans-serif")])]))

add(Operation("excel_to_pdf", "Excel to PDF", "excel", "file-input", "Convert XLS, XLSX and ODS to PDF.",
              ("excel",), office_service.to_pdf, availability=_office, keywords="xlsx xls convert",
              notes="Uses each sheet's print settings. Macros are never executed."))
add(Operation("excel_to_csv", "Excel to CSV", "excel", "table", "Export worksheets as CSV files.",
              ("excel",), office_service.excel_to_csv, keywords="xlsx csv export",
              options=[Option("sheets", "Sheets", "choice", default="all", choices=[("all", "All sheets"), ("first", "First sheet only")]),
                       Option("delimiter", "Delimiter", "choice", default="comma", choices=[
                           ("comma", "Comma ,"), ("semicolon", "Semicolon ;"), ("tab", "Tab")])]))
add(Operation("csv_to_excel", "CSV to Excel", "excel", "sheet", "Turn CSV files into formatted XLSX workbooks.",
              ("csv",), office_service.csv_to_excel, keywords="csv xlsx import",
              options=[Option("header", "First row is a header", "bool", default=True),
                       Option("convert_numbers", "Convert numeric text to numbers", "bool", default=True)]))

add(Operation("ppt_to_pdf", "PowerPoint to PDF", "powerpoint", "file-input", "Convert PPT, PPTX and ODP to PDF.",
              ("powerpoint",), office_service.to_pdf, availability=_office, keywords="pptx ppt slides convert",
              notes="Macros are never executed."))
add(Operation("ppt_to_images", "Slides to Images", "powerpoint", "image-down", "Export every slide as PNG or JPG.",
              ("powerpoint",), office_service.presentation_to_images, availability=_office, keywords="pptx png jpg export",
              options=[Option("format", "Format", "choice", default="png", choices=[("png", "PNG"), ("jpg", "JPG")]),
                       Option("dpi", "Resolution", "int", default=150, minimum=72, maximum=300, suffix=" dpi"),
                       quality_opt(90, "JPEG quality")]))
add(Operation("ppt_to_text", "Slides to Text", "powerpoint", "text", "Extract slide text and speaker notes.",
              ("powerpoint",), office_service.presentation_to_text, keywords="pptx notes extract",
              options=[Option("notes", "Include speaker notes", "bool", default=True)]))
