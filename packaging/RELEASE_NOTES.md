## Download Docuflow {{version}}

| System | File | Minimum version |
|---|---|---|
| Windows (64-bit), installer | `Docuflow-{{version}}-windows-x64-setup.exe` | Windows 10 (1809) / Windows 11 |
| Windows (64-bit), portable | `Docuflow-{{version}}-windows-x64-portable.zip` | Windows 10 (1809) / Windows 11 |
| macOS Apple Silicon (M1 and later) | `Docuflow-{{version}}-macos-arm64.dmg` | macOS 12 Monterey |
| macOS Intel | `Docuflow-{{version}}-macos-x64.dmg` | macOS 12 Monterey |
| Linux (x86-64), any distribution | `Docuflow-{{version}}-linux-x64.AppImage` | glibc 2.28+ (Ubuntu 20.04, Debian 11, Fedora 29, RHEL 8 and newer) |
| Debian / Ubuntu (x86-64) | `Docuflow-{{version}}-linux-x64.deb` | Debian 11 / Ubuntu 20.04 |
| Linux (x86-64), portable | `Docuflow-{{version}}-linux-x64.tar.gz` | glibc 2.28+ |

`SHA256SUMS.txt` lists a SHA-256 checksum for every file. Check a download with `sha256sum -c SHA256SUMS.txt --ignore-missing`
(Linux), `shasum -a 256 -c SHA256SUMS.txt --ignore-missing` (macOS) or `Get-FileHash <file>` (PowerShell).

### Install

- **Windows (installer)**: run `Docuflow-{{version}}-windows-x64-setup.exe`. It installs for your user account without administrator rights
  (you can choose "all users" instead), and adds Docuflow to the Start menu and to *Apps & features* for uninstalling.
- **Windows (portable)**: extract the zip anywhere and run `Docuflow\Docuflow.exe`.
- {{windows_signing}}
- **macOS**: open the DMG and drag **Docuflow** into **Applications**. The app is **not signed with an Apple Developer ID and not
  notarized**, so macOS blocks the first start. On macOS 15 or later, try to open it once, then go to
  **System Settings → Privacy & Security → Open Anyway**. On macOS 12–14, right-click the app and choose **Open → Open**.
  Alternatively run `xattr -dr com.apple.quarantine /Applications/Docuflow.app` in Terminal.
- **Linux (AppImage)**: `chmod +x Docuflow-{{version}}-linux-x64.AppImage` and run it. AppImages mount themselves with FUSE
  (`fusermount`, installed on most desktops). Without FUSE, run it with `--appimage-extract-and-run`.
- **Debian / Ubuntu**: `sudo apt install ./Docuflow-{{version}}-linux-x64.deb`. apt installs the required system libraries.
  Start Docuflow from the application menu or with `docuflow`. Remove it with `sudo apt remove docuflow`.
- **Linux (portable)**: `tar xzf Docuflow-{{version}}-linux-x64.tar.gz && cd Docuflow-{{version}}-linux-x64 && ./install.sh`
  (adds a menu entry for your user), or run `./Docuflow` directly.
  Minimal systems may need Qt's X11 libraries: `sudo apt install libxcb-cursor0 libxkbcommon-x11-0` or
  `sudo dnf install xcb-util-cursor libxkbcommon-x11`.

Settings, history and saved signatures are kept in your user data folder and survive upgrades and uninstalls.

### Updating

Docuflow 1.1.0 and later update themselves from this GitHub project: once a day they check for a new release (turn this
off in **Settings → Updates**, or check by hand there). **Update now** downloads the file that matches your installation,
verifies it against `SHA256SUMS.txt`, closes Docuflow, installs the new version in place and starts it again.
The Debian package asks for your password to install the update; on other systems no administrator rights are needed
unless Docuflow was installed for all users. Docuflow 1.0.0 has no updater: install a newer version over it once.

### Optional processing engines

Docuflow works offline and only uses programs already installed on your computer. These add features:

| Engine | Used for | Windows | macOS | Debian/Ubuntu | Fedora/RHEL |
|---|---|---|---|---|---|
| Ghostscript | strong PDF compression | `winget install ArtifexSoftware.GhostScript` | `brew install ghostscript` | `sudo apt install ghostscript` | `sudo dnf install ghostscript` |
| Tesseract | OCR | `winget install UB-Mannheim.TesseractOCR` | `brew install tesseract` | `sudo apt install tesseract-ocr` | `sudo dnf install tesseract` |
| LibreOffice or Microsoft Office | Word/Excel/PowerPoint → PDF | `winget install TheDocumentFoundation.LibreOffice` | `brew install --cask libreoffice` | `sudo apt install libreoffice` | `sudo dnf install libreoffice` |
| Poppler | layout-preserving PDF → text | `winget install oschwartz10612.Poppler` | `brew install poppler` | `sudo apt install poppler-utils` | `sudo dnf install poppler-utils` |

**Dependency Status** inside the app shows what was detected.
