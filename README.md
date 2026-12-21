# Docuflow — Local Document & Image Workstation

A local-first desktop app for **Windows, macOS and Linux** (Python + Qt/PySide6) for PDF, image and Office document processing. It is similar in scope to iLovePDF/Smallpdf, but **everything runs on your computer**:

- No uploads, cloud APIs, telemetry or analytics. Processing uses local libraries and locally installed programs only. The only network request is the optional update check against this project's GitHub Releases (see [Updates](#updates)).
- Originals are never modified. Results go to a new file, either next to the original or in a folder you choose. Names never collide: `report_compressed.pdf`, then `report_compressed (1).pdf`, and so on.
- Each job works in a private temp folder inside the app's data folder. Its files are moved to the destination only after it succeeds, so a cancelled or failed job leaves no partial output behind.

## Download

**Download website: https://pusalabhuvansaikrishna.github.io/docuflow/** — always shows the newest version for Windows, macOS and Linux.
You can also download from the [latest GitHub Release](https://github.com/pusalabhuvansaikrishna/docuflow/releases/latest). No Python is needed.

| System | File | Minimum version |
|---|---|---|
| Windows (64-bit) | `Docuflow-<version>-windows-x64-setup.exe` (installer) or `-portable.zip` | Windows 10 (1809) / Windows 11 |
| macOS Apple Silicon | `Docuflow-<version>-macos-arm64.dmg` | macOS 12 Monterey |
| macOS Intel | `Docuflow-<version>-macos-x64.dmg` | macOS 12 Monterey |
| Linux (x86-64) | `Docuflow-<version>-linux-x64.AppImage`, `.deb` (Debian/Ubuntu) or `.tar.gz` | glibc 2.28+; the `.deb` needs Debian 11 / Ubuntu 20.04 or newer |

The minimums come from the libraries. Qt 6 needs Windows 10 or later. The newest Qt, PyMuPDF and pikepdf releases have already dropped macOS 12/13, Intel Macs and older Linux, so the release builds pin the last versions that still support them (`requirements-release.txt`). Windows 7/8, 32-bit systems and Linux on ARM are not supported. `SHA256SUMS.txt` in each release lets you verify downloads.

- **Windows:** run the setup `.exe`. It installs for your account without admin rights; you can choose "all users" instead. Uninstall it from *Apps & features*. Alternatively, extract the portable zip and run `Docuflow\Docuflow.exe`. The release notes say whether that release's Windows files are code-signed. Unsigned builds may trigger a SmartScreen warning: click **More info → Run anyway**.
- **macOS:** open the DMG and drag Docuflow into Applications. The app is not signed with a Developer ID and not notarized. On macOS 15 and later, open it once, then use **System Settings → Privacy & Security → Open Anyway**. On macOS 12–14, right-click it and choose **Open** the first time. You can also run `xattr -dr com.apple.quarantine /Applications/Docuflow.app`.
- **Linux:**
  - **AppImage:** `chmod +x Docuflow-*.AppImage && ./Docuflow-*.AppImage`. It needs FUSE; without it, add `--appimage-extract-and-run`.
  - **Debian/Ubuntu:** `sudo apt install ./Docuflow-*-linux-x64.deb` gives you a menu entry and the `docuflow` command.
  - **Tarball:** extract it and run `./install.sh` for a per-user menu entry (`./install.sh --uninstall` removes it), or start `./Docuflow` directly. Minimal installs may need Qt's X11 libraries: `sudo apt install libxcb-cursor0 libxkbcommon-x11-0` or `sudo dnf install xcb-util-cursor libxkbcommon-x11`.

### Updates

Docuflow 1.1.0 and later update themselves. Once a day they ask GitHub whether a newer release of this project exists. You can turn this off, or check by hand, in **Settings → Updates**. **Update now** downloads the file that matches your installation (installer, portable zip, DMG, AppImage, `.deb` or tarball) from this repository's GitHub Releases only. It checks the file against the release's `SHA256SUMS.txt`, closes Docuflow, installs the new version in place and starts it again. The Debian package asks for your password. Other installs need no administrator rights, unless Docuflow was installed for all users. Nothing about you or your files is sent; the request only identifies itself as `Docuflow/<version>`. Version 1.0.0 has no updater, so install a newer version over it once. Details: [docs/RELEASING.md](docs/RELEASING.md#in-app-updates).

### Optional processing engines

These are separate programs. Docuflow finds them if they are installed and never downloads them itself. Everything else works without them. **Dependency Status** in the app shows what was found.

| Engine | Used for | Windows | macOS (Homebrew) | Debian/Ubuntu | Fedora/RHEL |
|---|---|---|---|---|---|
| Ghostscript | Strong PDF compression (otherwise a weaker built-in optimizer is used) | `winget install ArtifexSoftware.GhostScript` | `brew install ghostscript` | `sudo apt install ghostscript` | `sudo dnf install ghostscript` |
| Tesseract | OCR / searchable PDFs | `winget install UB-Mannheim.TesseractOCR` | `brew install tesseract` | `sudo apt install tesseract-ocr` | `sudo dnf install tesseract` |
| LibreOffice *or* Microsoft Office (Windows) | Word/Excel/PowerPoint/RTF → PDF | `winget install TheDocumentFoundation.LibreOffice` | `brew install --cask libreoffice` | `sudo apt install libreoffice` | `sudo dnf install libreoffice` |
| Poppler | "Preserve layout" PDF → text | `winget install oschwartz10612.Poppler` | `brew install poppler` | `sudo apt install poppler-utils` | `sudo dnf install poppler-utils` |

## Run from source

Requires Python 3.11–3.13.

**Windows**

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1        # venv + packages + engine detection
start.bat                                                   # start (stop.bat to stop)
powershell -ExecutionPolicy Bypass -File .\run.ps1 -Console # start with a console (log output)
```

**macOS / Linux**

```bash
bash setup.sh        # venv + packages + engine detection (prints install commands for missing engines)
bash start.sh        # start in the background (bash stop.sh to stop)
.venv/bin/python app.py --selftest   # check components without the UI
```

## Build standalone apps

| Platform | Command | Output |
|---|---|---|
| Windows | `.\setup.ps1 -Dev` then `.\build.ps1 -Zip -Installer` | `dist\Docuflow\Docuflow.exe`, `dist\Docuflow-<ver>-windows-x64-portable.zip`, `-setup.exe` (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php): `winget install JRSoftware.InnoSetup`) |
| macOS | `bash setup.sh --dev` then `bash build.sh --package` | `dist/Docuflow.app`, `dist/Docuflow-<ver>-macos-<arch>.dmg` |
| Linux | `bash setup.sh --dev`, `bash build.sh --package`, then `bash packaging/linux/make_packages.sh dist/Docuflow-<ver>-linux-x64.tar.gz` | `dist/Docuflow/Docuflow`, `.tar.gz`, `.deb`, `.AppImage` |

PyInstaller can't cross-compile, so each platform has to be built on that platform. GitHub Actions does this automatically (see below). On Windows, `build.ps1 -BundleTools` also copies the locally installed Ghostscript, Tesseract and Poppler into `vendor\`. Office suites can never be bundled.

### Releases and the download website

- **Version:** `__version__` in `docuflow/__init__.py` is the only place it is defined. Use semantic versioning.
- **Release:** set the version, commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`. `.github/workflows/release.yml` then:
  1. builds and tests the installers on native Windows, macOS (Apple Silicon and Intel) and Linux runners;
  2. checks every file and writes `SHA256SUMS.txt`;
  3. publishes the GitHub Release, only if every platform succeeded.

  Running the workflow manually builds the files without publishing them.
- **Website:** `.github/workflows/pages.yml` deploys `website/` to GitHub Pages. The page finds the newest release through the GitHub API, so it needs no update per release.
- **CI:** `.github/workflows/ci.yml` runs the test suite on Windows, Ubuntu (with Ghostscript, Tesseract, Poppler and LibreOffice) and macOS for every push and pull request. It also tests the website and the release tooling.

See **[docs/RELEASING.md](docs/RELEASING.md)** for the step-by-step release procedure, the one-time GitHub settings, code-signing requirements and website details.

### Licensing

PyMuPDF and pdf2docx are licensed under the **AGPL-3.0**, and Qt for Python (PySide6) under the LGPL-3.0. A publicly distributed Docuflow must therefore be released under an AGPL-compatible licence, with its source available (which a public GitHub repository already does). Bundling Ghostscript (AGPL) or Poppler (GPL) adds the same obligations. The alternative is commercial PyMuPDF/Ghostscript licences from Artifex.

## Features

**PDF:** merge (drag to reorder, bookmark per file) · split (each page / ranges / every N / extract) · compress (Low/Medium/High/Custom presets showing original and new size and % reduction; text stays selectable, and the result is verified) · PDF → JPG/PNG/TIFF (page ranges, DPI, quality, grayscale, multi-page TIFF) · PDF → DOCX / XLSX (table detection) / PPTX (exact images or editable text) / TXT (reading order or layout) · images → PDF · Office/RTF/TXT → PDF · visual **page organizer** (thumbnails, drag reorder, rotate, delete, blank pages, insert from another PDF, extract) · rotate · delete · insert · blank pages · page numbers · text/image watermarks · text (permanent or editable annotation) · image stamps · signature images · protect (AES-256/128, print/copy/edit/comment permissions) · unlock with the correct password · info and security status (encryption, permissions, scanned-page detection) · OCR to a searchable PDF and/or text.

**Images (JPG, PNG, WEBP, BMP, TIFF, GIF, ICO):** convert · compress (shows before/after sizes) · resize (pixels, %, presets, fit/cover, aspect lock) · DPI (metadata only, or resample to keep print size) · target file size in KB/MB (the result is checked on disk, and the app reports clearly when the target can't be reached) · crop (aspect / margins / box) · rotate · flip · colour mode (grayscale, 1-bit, RGB, CMYK, palette) · fill transparency.
Animated GIF/WEBP/APNG keep all their frames. If the output format can't animate, you choose explicitly between **exporting every frame** and keeping only the first frame — frames are never dropped silently.

**Office:** Word/Excel/PowerPoint → PDF · Word → text · Excel → CSV · CSV → Excel · slides → images · slides → text (including speaker notes).

**Signature Studio:** generate 8–12 handwritten-style signatures from a name (name-based or abstract, 7 styles, complexity/thickness/slant/proportions) · draw with mouse, touch or stylus (pressure) · customise (ink, thickness, opacity, scale, size, rotation, flips, background, canvas) · transparent PNG / SVG export and clipboard copy · **My Signatures** library (search, rename, delete) · place signatures on JPG/PNG/WEBP images and PDF pages (drag, resize, rotate, opacity, multiple layers, undo/redo, zoom, copy to pages) with exports at the original resolution. Everything is local. See [docs/SIGNATURE_STUDIO.md](docs/SIGNATURE_STUDIO.md).

**App:** searchable home screen, favourites, recently used tools, recent outputs · batch processing (any per-file tool, add folders including subfolders, status per file, overall progress, cancel, retry failed, open the output folder) · settings that persist · Dependency Status page · light/dark theme.

### Known limitations

These are shown in the app as well:

- PDF → Word/Excel/PowerPoint rebuilds the layout and is **not** a pixel-perfect editable copy. Complex layouts, borderless tables and vector art may differ.
- Scanned PDFs have no text to convert. Run OCR first.
- "Sign PDF" and Signature Studio place a picture of your signature. This is not identity verification or a certificate-based digital signature.
- The signature generator writes Latin-script names only. For other scripts, draw the signature instead.
- Office → PDF needs Microsoft Office or LibreOffice installed.
- The app never bypasses an unknown password. Removing owner restrictions requires the owner password.

## Architecture

```
app.py                         entry point (+ worker mode for frozen builds)
docuflow/
  config/settings.py           JSON settings in the per-OS app data folder
  core/                        dependency_manager, process_manager (safe subprocess), job_queue
                               (executor, cancellation, staging), file_manager (naming, temp, collisions),
                               validators (extension + magic-byte checks), operations (tool model), history,
                               updater (GitHub release check, verified download, in-place update helpers)
  engines/                     pdf_engine (PyMuPDF, Ghostscript, Poppler), image_engine (Pillow),
                               office_engine (LibreOffice headless / MS Office COM on Windows), ocr_engine (Tesseract),
                               worker_main (out-of-process worker for Office COM and pdf2docx)
  services/                    pdf, image, office, security, ocr operations: fn(ctx, inputs) -> outputs
  signatures/                  Signature Studio engine (handwriting synthesis, outlines, SVG/PNG, library,
                               image/PDF compositing) — no Qt dependency; see docs/SIGNATURE_STUDIO.md
  tools.py                     registry: every tool's name, icon, accepted inputs and options
  ui/                          theme, icons (Lucide-style SVG), components, pages; ui/signature/ = Studio pages
tests/                         generated sample files + service and UI integration tests
packaging/                     Windows installer (Inno Setup), Linux .deb/AppImage packaging and tests, release notes
scripts/                       icon rendering, release-file validation/checksums, website build
website/                       download website (static HTML/CSS/JS, deployed to GitHub Pages)
.github/workflows/             ci.yml (tests), release.yml (builds + GitHub Release), pages.yml (website)
```

How it fits together:

- Each tool is declared once in `tools.py`. The UI builds the option form from that declaration, so most tools need no UI code of their own.
- Jobs run on background threads, so the window never freezes. PyMuPDF isn't thread-safe, so every call into it goes through one shared lock.
- External programs are called with argument lists, never a shell string. They run with no console window and are killed (with their whole process tree / process group) on cancel or timeout.
- Microsoft Office automation and pdf2docx run in a child process, so they can be stopped at any time. Office opens files read-only, with macros force-disabled (`AutomationSecurity = 3`), and an Office instance left over by a cancel is terminated.
- LibreOffice runs with a throwaway profile that turns off macro execution.

## Tests

```bash
python -m pytest tests -q          # use .venv\Scripts\python.exe or .venv/bin/python
node --test "website/tests/*.test.mjs"   # download-page release detection (Node 18+)
```

The tests generate their own PDFs, images, DOCX/XLSX/PPTX, TXT, RTF and CSV files, plus corrupted files. They then run the real operations and check the results: page counts, pixel dimensions, formats, file sizes, extracted text, encryption, animation frames, filename collisions, cancellation (including killing a running Ghostscript process) and temp cleanup. Tests that need Ghostscript, Tesseract or an Office engine are skipped when that engine is missing.

## Data locations

Saved signatures are stored as one JSON file each in the `signatures/` subfolder.

| | Settings, history, logs, temp, signatures |
|---|---|
| Windows | `%LOCALAPPDATA%\Docuflow\` |
| macOS | `~/Library/Application Support/Docuflow/` |
| Linux | `$XDG_DATA_HOME/docuflow/` (default `~/.local/share/docuflow/`) |

Override the location with the `DOCUFLOW_HOME` environment variable. The default output folder is `Documents/Docuflow Output`; you can change it in Settings.

## License

Docuflow is free software under the **GNU Affero General Public License v3.0** ([LICENSE](LICENSE)). You may use, study, share and modify it. If you distribute it, or offer a modified version to users over a network, you must make the corresponding source code available under the same licence. Docuflow bundles PyMuPDF, which is also AGPL-3.0. The other bundled libraries (Qt/PySide6 under LGPL-3.0, pikepdf under MPL-2.0, Pillow, OpenCV, NumPy, lxml and others) keep their own licences.
