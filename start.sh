#!/usr/bin/env bash
# Start Docuflow in the background (macOS / Linux). Run ./setup.sh first.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$DIR/.docuflow.pid"
VPY="$DIR/.venv/bin/python"
[ -x "$VPY" ] || { echo "Docuflow is not set up yet - run ./setup.sh first."; exit 1; }

if [ -f "$PIDFILE" ]; then
  pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && ps -p "$pid" -o args= 2>/dev/null | grep -q "$DIR/app.py"; then
    echo "Docuflow is already running (PID $pid)."
    exit 0
  fi
  rm -f "$PIDFILE"
fi

cd "$DIR"
nohup "$VPY" "$DIR/app.py" >/dev/null 2>&1 &
echo $! > "$PIDFILE"
echo "Docuflow started (PID $!)."
