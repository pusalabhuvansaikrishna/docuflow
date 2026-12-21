#!/usr/bin/env bash
# Add Docuflow to your application menu (current user only, no root needed).
#   ./install.sh             install from this folder (it is copied to ~/.local/opt/docuflow)
#   ./install.sh --uninstall remove the menu entry and the copied program (your settings are kept)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/opt/docuflow"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"
BIN="$HOME/.local/bin"

if [ "${1:-}" = "--uninstall" ]; then
  rm -f "$APPS/docuflow.desktop" "$ICONS/docuflow.png" "$BIN/docuflow"
  rm -rf "$DEST"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" || true
  echo "Docuflow removed. Settings and logs remain in ~/.local/share/docuflow"
  exit 0
fi

if [ "$SRC" != "$DEST" ]; then
  rm -rf "$DEST"
  mkdir -p "$DEST"
  cp -R "$SRC/." "$DEST/"
fi
mkdir -p "$APPS" "$ICONS" "$BIN"
cp "$DEST/docuflow.png" "$ICONS/docuflow.png"
ln -sf "$DEST/Docuflow" "$BIN/docuflow"
cat > "$APPS/docuflow.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Docuflow
GenericName=PDF & Image Workstation
Comment=Convert, merge, compress and edit PDFs, images and Office files - offline
Exec="$DEST/Docuflow"
Icon=docuflow
Terminal=false
Categories=Office;Graphics;Utility;
StartupWMClass=Docuflow
DESKTOP
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" || true
echo "Docuflow installed to $DEST"
echo "Start it from your application menu, or run: docuflow"
