#!/usr/bin/env bash
# Build a standalone Docuflow for macOS or Linux with PyInstaller (no Python needed on the target).
#
#   ./build.sh                 # dist/Docuflow.app (macOS) or dist/Docuflow/ (Linux)
#   ./build.sh --package       # + dist/Docuflow-<ver>-macos-<arch>.dmg  /  dist/Docuflow-<ver>-linux-<arch>.tar.gz
#
# External engines (Ghostscript, Tesseract, Poppler, LibreOffice) are NOT bundled on macOS/Linux:
# users install them with Homebrew or their package manager and Docuflow detects them.
set -euo pipefail
cd "$(dirname "$0")"
PACKAGE=0
[ "${1:-}" = "--package" ] && PACKAGE=1

VPY=.venv/bin/python
[ -x "$VPY" ] || { echo "Run ./setup.sh --dev first (creates .venv with PyInstaller)."; exit 1; }
VERSION="$($VPY -c 'import docuflow; print(docuflow.__version__)')"
OS="$(uname -s)"
case "$(uname -m)" in
  x86_64|amd64) ARCH=x64 ;;
  arm64|aarch64) ARCH=arm64 ;;
  *) ARCH="$(uname -m)" ;;
esac

echo "==> Rendering application icon"
$VPY scripts/make_icon.py

echo "==> Running PyInstaller"
$VPY -m PyInstaller --noconfirm --clean docuflow.spec

if [ "$OS" = Darwin ]; then
  APP=dist/Docuflow.app
  BIN="$APP/Contents/MacOS/Docuflow"
  # PyInstaller ad-hoc signs the bundle (needed on Apple Silicon); this is not a Developer ID signature.
  codesign --verify --deep "$APP" || echo "warning: code signature verification failed"
else
  BIN=dist/Docuflow/Docuflow
fi

if [ "$OS" != Darwin ]; then
  # Use the desktop's own font, graphics, X11/Wayland and D-Bus libraries instead of copies from the build
  # machine (the same rule as the AppImage excludelist): an old bundled fontconfig or X11 library can crash
  # on newer distributions. The .deb declares them as dependencies; every Linux desktop has them.
  echo "==> Removing bundled system libraries"
  find dist/Docuflow/_internal -maxdepth 1 -type f \( -name 'libfontconfig.so*' -o -name 'libfreetype.so*' \
    -o -name 'libdbus-1.so*' -o -name 'libxkbcommon*.so*' -o -name 'libX11*.so*' -o -name 'libxcb*.so*' \
    -o -name 'libGL*.so*' -o -name 'libEGL*.so*' -o -name 'libOpenGL.so*' -o -name 'libdrm.so*' -o -name 'libgbm.so*' \
    -o -name 'libwayland-*.so*' \) -print -delete
fi

echo "==> Self-test of the built application"
QT_QPA_PLATFORM=offscreen "$BIN" --selftest

[ "$PACKAGE" = 1 ] || { echo "Built: $([ "$OS" = Darwin ] && echo "$APP" || echo dist/Docuflow)"; exit 0; }

if [ "$OS" = Darwin ]; then
  OUT="dist/Docuflow-$VERSION-macos-$ARCH.dmg"
  STAGE="$(mktemp -d)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  rm -f "$OUT"
  hdiutil create -volname "Docuflow $VERSION" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$OUT"
  rm -rf "$STAGE"
else
  NAME="Docuflow-$VERSION-linux-$ARCH"
  OUT="dist/$NAME.tar.gz"
  rm -rf "dist/$NAME"
  mkdir -p "dist/$NAME"
  cp -R dist/Docuflow/. "dist/$NAME/"
  cp packaging/linux/install.sh "dist/$NAME/install.sh"
  cp docuflow/assets/icons/app.png "dist/$NAME/docuflow.png"
  chmod +x "dist/$NAME/install.sh" "dist/$NAME/Docuflow"
  tar -C dist -czf "$OUT" "$NAME"
  rm -rf "dist/$NAME"
fi
echo "Package: $OUT"
