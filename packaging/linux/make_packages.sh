#!/usr/bin/env bash
# Turn the portable Linux build (dist/Docuflow-<ver>-linux-x64.tar.gz from `build.sh --package`) into
#   dist/Docuflow-<ver>-linux-x64.deb       Debian/Ubuntu package  (/opt/docuflow, menu entry, `docuflow` command)
#   dist/Docuflow-<ver>-linux-x64.AppImage  single-file app for any glibc 2.28+ distribution
#
#   packaging/linux/make_packages.sh dist/Docuflow-1.2.3-linux-x64.tar.gz [--only deb|appimage]
#
# All three formats contain the same PyInstaller binary (built on AlmaLinux 8 = glibc 2.28 in CI).
# Needs: dpkg-deb (Debian/Ubuntu; package "dpkg"), curl, sha256sum. appimagetool and the AppImage
# runtime are downloaded from pinned releases and verified against the SHA-256 checksums below.
set -euo pipefail

APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage"
APPIMAGETOOL_SHA256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
RUNTIME_SHA256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"

# System libraries Qt's X11/Wayland platform plugins need at run time and PyInstaller does not bundle
# (Qt's documented X11 requirements plus what readelf -d shows; which ones get bundled depends on the
# build machine, so all are declared). apt resolves their own dependencies. These package names exist
# on Debian 11+ and Ubuntu 20.04+ (Qt 6 needs libxcb-util.so.1, which Debian 10 does not have).
DEB_DEPENDS="libc6 (>= 2.28), libegl1, libgl1, libdrm2, libfontconfig1, libfreetype6, libglib2.0-0, libdbus-1-3, \
libx11-6, libx11-xcb1, libxext6, libxrender1, libxi6, \
libxcb1, libxcb-cursor0, libxcb-glx0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render0, \
libxcb-render-util0, libxcb-shape0, libxcb-shm0, libxcb-sync1, libxcb-util1, libxcb-xfixes0, libxcb-xinerama0, \
libxcb-xinput0, libxcb-xkb1, libxkbcommon0, libxkbcommon-x11-0, libwayland-client0, libwayland-cursor0, libwayland-egl1"

TARBALL="${1:?usage: make_packages.sh dist/Docuflow-<ver>-linux-x64.tar.gz [--only deb|appimage]}"
ONLY=""
if [ "${2:-}" = "--only" ]; then ONLY="${3:?--only needs deb or appimage}"; fi
[ -f "$TARBALL" ] || { echo "error: $TARBALL not found" >&2; exit 1; }

NAME="$(basename "$TARBALL" .tar.gz)"                     # Docuflow-1.2.3-linux-x64
[[ "$NAME" =~ ^Docuflow-(.+)-linux-x64$ ]] || { echo "error: unexpected tarball name $NAME" >&2; exit 1; }
VERSION="${BASH_REMATCH[1]}"
DEB_VERSION="${VERSION/-/\~}"                              # 1.2.3-rc.1 -> 1.2.3~rc.1 (sorts before 1.2.3)
OUT_DIR="$(cd "$(dirname "$TARBALL")" && pwd)"
REPO_URL="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}"
[ -n "${GITHUB_REPOSITORY:-}" ] || REPO_URL=""

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
tar -xzf "$TARBALL" -C "$WORK"
SRC="$WORK/$NAME"
[ -x "$SRC/Docuflow" ] || { echo "error: $TARBALL does not contain $NAME/Docuflow" >&2; exit 1; }

fetch() {  # fetch URL SHA256 DEST
  curl -fsSL --retry 3 -o "$3" "$1"
  echo "$2  $3" | sha256sum -c --quiet - || { echo "error: checksum mismatch for $1" >&2; exit 1; }
}

desktop_entry() {  # desktop_entry EXEC
  cat <<DESKTOP
[Desktop Entry]
Type=Application
Name=Docuflow
GenericName=PDF & Image Workstation
Comment=Convert, merge, compress, sign and edit PDFs, images and Office files - offline
Exec=$1
Icon=docuflow
Terminal=false
Categories=Office;Graphics;Utility;
Keywords=pdf;image;convert;merge;compress;ocr;signature;
StartupWMClass=Docuflow
DESKTOP
}

build_deb() {
  local root="$WORK/deb" out="$OUT_DIR/$NAME.deb"
  mkdir -p "$root/DEBIAN" "$root/opt/docuflow" "$root/usr/bin" "$root/usr/share/applications" \
           "$root/usr/share/icons/hicolor/256x256/apps" "$root/usr/share/doc/docuflow"
  cp -R "$SRC/." "$root/opt/docuflow/"
  rm -f "$root/opt/docuflow/install.sh" "$root/opt/docuflow/docuflow.png"   # tarball-only helpers
  cp "$SRC/docuflow.png" "$root/usr/share/icons/hicolor/256x256/apps/docuflow.png"
  ln -s /opt/docuflow/Docuflow "$root/usr/bin/docuflow"
  desktop_entry "/opt/docuflow/Docuflow" > "$root/usr/share/applications/docuflow.desktop"
  printf 'Docuflow %s\n%s\n' "$VERSION" "${REPO_URL:-}" > "$root/usr/share/doc/docuflow/README"
  local size
  size="$(du -sk --exclude=DEBIAN "$root" | cut -f1)"
  {
    echo "Package: docuflow"
    echo "Version: $DEB_VERSION"
    echo "Architecture: amd64"
    echo "Maintainer: Docuflow maintainers <noreply@github.com>"
    echo "Installed-Size: $size"
    echo "Depends: $DEB_DEPENDS"
    echo "Recommends: ghostscript, tesseract-ocr, poppler-utils"
    echo "Suggests: libreoffice-writer, libreoffice-calc, libreoffice-impress"
    echo "Section: utils"
    echo "Priority: optional"
    [ -n "$REPO_URL" ] && echo "Homepage: $REPO_URL"
    echo "Description: Local document & image workstation"
    echo " Docuflow converts, merges, compresses, signs and edits PDFs, images and Office"
    echo " documents entirely on this computer. Nothing is uploaded."
  } > "$root/DEBIAN/control"
  for script in postinst postrm; do
    cat > "$root/DEBIAN/$script" <<'SH'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
SH
    chmod 0755 "$root/DEBIAN/$script"
  done
  # Normalise permissions (the tarball may come from a filesystem without Unix modes).
  find "$root" -type d -exec chmod 0755 {} +
  find "$root/opt" "$root/usr/share" -type f -exec chmod 0644 {} +
  chmod 0755 "$root/opt/docuflow/Docuflow"
  find "$root/opt/docuflow" -type f \( -name '*.so' -o -name '*.so.*' \) -exec chmod 0755 {} +
  rm -f "$out"
  dpkg-deb --root-owner-group -Zxz --build "$root" "$out" >/dev/null
  dpkg-deb --info "$out" | sed -n '1,12p'
  echo "Package: $out"
}

build_appimage() {
  local appdir="$WORK/Docuflow.AppDir" out="$OUT_DIR/$NAME.AppImage" tools="$WORK/tools"
  mkdir -p "$appdir/usr/lib/docuflow" "$appdir/usr/share/applications" \
           "$appdir/usr/share/icons/hicolor/256x256/apps" "$tools"
  cp -R "$SRC/." "$appdir/usr/lib/docuflow/"
  rm -f "$appdir/usr/lib/docuflow/install.sh" "$appdir/usr/lib/docuflow/docuflow.png"
  cp "$SRC/docuflow.png" "$appdir/docuflow.png"
  cp "$SRC/docuflow.png" "$appdir/.DirIcon"
  cp "$SRC/docuflow.png" "$appdir/usr/share/icons/hicolor/256x256/apps/docuflow.png"
  desktop_entry "Docuflow" > "$appdir/docuflow.desktop"
  cp "$appdir/docuflow.desktop" "$appdir/usr/share/applications/docuflow.desktop"
  cat > "$appdir/AppRun" <<'SH'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/docuflow/Docuflow" "$@"
SH
  chmod 0755 "$appdir/AppRun" "$appdir/usr/lib/docuflow/Docuflow"

  local tool="${APPIMAGETOOL:-}"
  if [ -z "$tool" ]; then
    tool="$tools/appimagetool"
    fetch "$APPIMAGETOOL_URL" "$APPIMAGETOOL_SHA256" "$tool"
    chmod +x "$tool"
  fi
  fetch "$RUNTIME_URL" "$RUNTIME_SHA256" "$tools/runtime-x86_64"
  rm -f "$out"
  # --appimage-extract-and-run: works in containers/CI without FUSE. --no-appstream: no AppStream metadata.
  ARCH=x86_64 "$tool" --appimage-extract-and-run --no-appstream --runtime-file "$tools/runtime-x86_64" \
    "$appdir" "$out" >/dev/null
  chmod 0755 "$out"
  echo "AppImage: $out"
}

case "$ONLY" in
  "") build_deb; build_appimage ;;
  deb) build_deb ;;
  appimage) build_appimage ;;
  *) echo "error: --only must be deb or appimage" >&2; exit 1 ;;
esac
