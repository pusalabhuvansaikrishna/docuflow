#!/usr/bin/env bash
# Install and run the Linux packages on a clean Debian/Ubuntu system (run as root, e.g. in a container):
#
#   docker run --rm -v "$PWD:/src:ro" ubuntu:22.04 bash /src/packaging/linux/test_packages.sh /src/dist 1.2.3
#
# 1. installs Docuflow-<ver>-linux-x64.deb with apt (which must resolve every dependency it declares),
# 2. checks that Qt's X11 platform plugin finds all of its system libraries,
# 3. starts the installed app's window on a virtual X11 display,
# 4. runs the self-test of the installed app, the AppImage and the portable tarball.
set -euo pipefail
DIST="${1:?usage: test_packages.sh DIST_DIR VERSION}"
VERSION="${2:?usage: test_packages.sh DIST_DIR VERSION}"
PKG="Docuflow-$VERSION-linux-x64"
export DEBIAN_FRONTEND=noninteractive QT_QPA_PLATFORM=offscreen
DISTRO="$(. /etc/os-release && echo "$PRETTY_NAME")"  # subshell: os-release defines NAME, VERSION, ...
echo "== $DISTRO"

WORK="$(mktemp -d)"
cp "$DIST/$PKG.deb" "$DIST/$PKG.AppImage" "$DIST/$PKG.tar.gz" "$WORK/"
apt-get update -qq
apt-get install -y -qq --no-install-recommends "$WORK/$PKG.deb" >/dev/null
echo "installed: $(dpkg-query -W -f '${Package} ${Version}' docuflow)"

test -x /usr/bin/docuflow
test -f /usr/share/applications/docuflow.desktop
test -f /usr/share/icons/hicolor/256x256/apps/docuflow.png

# The offscreen self-test does not load the X11 plugin, so check its libraries explicitly.
xcb="$(find /opt/docuflow -name libqxcb.so -print -quit)"
[ -n "$xcb" ] || { echo "error: libqxcb.so not found in /opt/docuflow"; exit 1; }
missing="$(LD_LIBRARY_PATH="$(dirname "$(find /opt/docuflow -name 'libQt6Core.so.6' -print -quit)")" ldd "$xcb" | grep 'not found' || true)"
if [ -n "$missing" ]; then echo "error: missing libraries for the X11 plugin:"; echo "$missing"; exit 1; fi

echo "-- .deb self-test"
docuflow --selftest

echo "-- .deb GUI start on a virtual X11 display (must still be running after 20 s)"
apt-get install -y -qq --no-install-recommends xvfb xauth >/dev/null
rc=0
QT_QPA_PLATFORM=xcb timeout 20 xvfb-run -a docuflow || rc=$?
if [ "$rc" != 124 ]; then
  echo "error: the app exited early (exit code $rc). Diagnostics:"
  apt-get install -y -qq --no-install-recommends gdb fonts-dejavu-core >/dev/null 2>&1 || true
  echo "-- native backtrace"
  QT_QPA_PLATFORM=xcb timeout 60 xvfb-run -a gdb -q -batch -ex run -ex bt --args /opt/docuflow/Docuflow 2>&1 \
    | grep -E '^#[0-9]+|signal|SIG' | head -25 || true
  echo "-- retry with fonts installed"
  r2=0; QT_QPA_PLATFORM=xcb timeout 20 xvfb-run -a docuflow >/dev/null 2>&1 || r2=$?; echo "rc=$r2 (124 = runs)"
  echo "-- retry without OpenGL integration"
  r3=0; QT_XCB_GL_INTEGRATION=none QT_QPA_PLATFORM=xcb timeout 20 xvfb-run -a docuflow >/dev/null 2>&1 || r3=$?; echo "rc=$r3 (124 = runs)"
  exit 1
fi
echo "GUI started and kept running"

echo "-- AppImage self-test"
chmod +x "$WORK/$PKG.AppImage"
(cd "$WORK" && "./$PKG.AppImage" --appimage-extract-and-run --selftest)

echo "-- tarball self-test"
tar -xzf "$WORK/$PKG.tar.gz" -C "$WORK"
"$WORK/$PKG/Docuflow" --selftest

apt-get remove -y -qq docuflow >/dev/null
test ! -e /usr/bin/docuflow
echo "OK: $DISTRO"
