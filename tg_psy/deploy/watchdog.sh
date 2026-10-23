#!/bin/sh
# For hosting WITHOUT systemd. cron:  * * * * * /path/tg_psy/deploy/watchdog.sh
# Starts the bot if it is not running; restarts it if it is alive but its background loop stopped (heartbeat > 180 s old).
APP="$(cd "$(dirname "$0")/.." && pwd)"; cd "$APP" || exit 1
PY="${PYTHON:-$APP/.venv/bin/python}"; DB="${DB_PATH:-$APP/bookings.db}"; LOG="$APP/watchdog.log"
start() { nohup "$PY" -m bot.main >>"$APP/bot.stdout" 2>&1 & echo "$(date -Is) $1" >>"$LOG"; }
if flock -n "$(dirname "$DB")/bot.lock" true 2>/dev/null; then start "bot was not running: started"; exit 0; fi
age=$("$PY" - "$DB" <<'PYEOF'
import sqlite3, sys, time
try:
    r = sqlite3.connect(sys.argv[1], timeout=5).execute("SELECT value FROM meta WHERE key='hb_work'").fetchone()
    print(int(time.time()) - int(r[0]) if r else 9999)
except Exception:
    print(9999)
PYEOF
)
if [ "$age" -gt 180 ]; then
  pid=$(cat "$(dirname "$DB")/bot.lock" 2>/dev/null); [ -n "$pid" ] && kill "$pid" 2>/dev/null; sleep 5; [ -n "$pid" ] && kill -9 "$pid" 2>/dev/null
  start "heartbeat ${age}s old: restarted"
fi
