#!/usr/bin/env bash
# Stop the Docuflow instance started by ./start.sh (macOS / Linux).
# Sends SIGTERM (Qt closes cleanly, cancelling running jobs), then SIGKILL after 10 seconds.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDFILE="$DIR/.docuflow.pid"
pid="$(cat "$PIDFILE" 2>/dev/null || true)"
if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null || ! ps -p "$pid" -o args= 2>/dev/null | grep -q "$DIR/app.py"; then
  echo "Docuflow is not running."
  rm -f "$PIDFILE"
  exit 0
fi
kill -TERM "$pid" 2>/dev/null || true
for _ in $(seq 1 10); do
  kill -0 "$pid" 2>/dev/null || break
  sleep 1
done
if kill -0 "$pid" 2>/dev/null; then
  pkill -KILL -P "$pid" 2>/dev/null || true
  kill -KILL "$pid" 2>/dev/null || true
fi
rm -f "$PIDFILE"
echo "Docuflow stopped."
