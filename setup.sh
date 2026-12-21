#!/usr/bin/env bash
# Prepare Docuflow on macOS / Linux: find Python 3.11+, create .venv, install Python packages and
# detect the external processing engines. Reuses an existing .venv and existing engine installs;
# never installs system packages itself - it prints the command to run instead.
#
#   ./setup.sh            # runtime packages
#   ./setup.sh --dev      # + pytest, PyInstaller
#   ./setup.sh --recreate # delete and recreate .venv
#   PYTHON=/path/to/python3.12 ./setup.sh
set -euo pipefail
cd "$(dirname "$0")"

DEV=0; RECREATE=0
for arg in "$@"; do
  case "$arg" in
    --dev) DEV=1 ;;
    --recreate) RECREATE=1 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
ok()   { printf '    \033[32m[ok]\033[0m %s\n' "$1"; }
warn() { printf '    \033[33m[!]\033[0m  %s\n' "$1"; }

step "Looking for Python 3.11 or newer"
PY=""
for c in ${PYTHON:-} python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  warn "Python 3.11+ was not found."
  case "$(uname -s)" in
    Darwin) echo "    Install it from https://www.python.org/downloads/macos/  or:  brew install python@3.12" ;;
    *)      echo "    Ubuntu/Debian: sudo apt install python3.12 python3.12-venv   (or use the deadsnakes PPA)"
            echo "    Fedora/RHEL:   sudo dnf install python3.12" ;;
  esac
  exit 1
fi
ok "$("$PY" --version) at $PY"

if [ "$RECREATE" = 1 ] && [ -d .venv ]; then step "Recreating .venv"; rm -rf .venv; fi
if [ -x .venv/bin/python ]; then
  step "Reusing existing virtual environment (.venv)"
else
  step "Creating virtual environment (.venv)"
  "$PY" -m venv .venv || { warn "venv creation failed (Debian/Ubuntu: sudo apt install python3-venv)"; exit 1; }
fi
VPY=.venv/bin/python
ok "$($VPY --version)"

step "Installing Python packages"
$VPY -m pip install --disable-pip-version-check -q --upgrade pip
REQ=requirements.txt; [ "$DEV" = 1 ] && REQ=requirements-dev.txt
$VPY -m pip install --disable-pip-version-check -r "$REQ"
ok "Packages from $REQ installed"

step "Detecting local processing engines (each executable is run to verify it)"
$VPY - <<'PY'
import warnings
warnings.filterwarnings("ignore")
from docuflow.core.dependency_manager import deps
deps().scan()
tools = {t.key: t for t in deps().tools()}
for t in tools.values():
    if t.available:
        print(f"    \033[32m[ok]\033[0m {t.name:<22} {t.version or '':<18} {t.path}")
    else:
        print(f"    \033[33m[!]\033[0m  {t.name:<22} not found  ->  {t.install_hint}")
PY

if [ "$(uname -s)" = Linux ]; then
  # Qt 6 needs a few X11/Wayland client libraries that minimal installs may lack.
  if command -v ldconfig >/dev/null 2>&1 && ! ldconfig -p 2>/dev/null | grep -q libxcb-cursor.so.0; then
    warn "libxcb-cursor0 is missing (needed by Qt on X11):  sudo apt install libxcb-cursor0   |   sudo dnf install xcb-util-cursor"
  fi
fi

step "Done. Start Docuflow with ./start.sh (stop it with ./stop.sh)"
