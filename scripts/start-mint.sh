#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$EUID" -eq 0 ]; then
  echo 'Run as your normal user; only the emulator worker needs sudo.' >&2
  exit 2
fi
if [ ! -x .emulator-venv/bin/python ] || [ ! -x .venv/bin/python ]; then
  echo 'First run: bash scripts/install-mint.sh' >&2
  exit 2
fi
sudo -v
sudo modprobe mac80211_hwsim radios=0
sudo systemctl start openvswitch-switch
sudo .emulator-venv/bin/python -m simulation.preflight
# SQLite uses the database mode for new WAL and shared-memory files.
umask 0002
mkdir -p var
chmod g+s var
.venv/bin/python -m backend.app --init-only
if [ -O var/monitor.sqlite3 ]; then chmod g+w var/monitor.sqlite3; fi
# Shared group + umask lets the unprivileged UI and privileged worker use SQLite WAL.
sudo -u root -g "$(id -gn)" sh -c 'umask 0002; exec "$@"' sh \
  "$PWD/.emulator-venv/bin/python" -m simulation.worker \
  > >(grep -v --line-buffered 'sch_htb: quantum of class' >var/worker.log) 2>&1 &
worker_pid=$!
web_pid=''
cleanup() {
  trap - EXIT INT TERM
  sudo kill -TERM "$worker_pid" 2>/dev/null || true
  if [ -n "$web_pid" ]; then kill -TERM "$web_pid" 2>/dev/null || true; fi
  wait "$worker_pid" 2>/dev/null || true
  if [ -n "$web_pid" ]; then wait "$web_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Wait for the DB heartbeat rather than assuming a live PID means readiness.
.venv/bin/python - <<'PY'
import time
from backend.database import Database
db=Database('var/monitor.sqlite3')
for _ in range(30):
    rows=db.query('SELECT * FROM worker_state WHERE singleton=1')
    if rows and rows[0]['ready'] and 0<=time.time()-rows[0]['heartbeat_epoch']<5:
        break
    time.sleep(.5)
else:
    raise SystemExit('Worker did not become ready; inspect var/worker.log')
PY
.venv/bin/python -m backend.app &
web_pid=$!
echo 'Open http://127.0.0.1:5000 on this PC. Press Ctrl+C here to stop both services.'
exited=''
status=0
wait -n -p exited "$worker_pid" "$web_pid" || status=$?
if [ "${exited:-}" = "$worker_pid" ]; then
  echo 'Emulator worker exited; inspect var/worker.log and var/runs/experiment-*/error.log' >&2
fi
exit "$status"
