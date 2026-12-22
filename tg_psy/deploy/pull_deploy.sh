#!/usr/bin/env bash
# Auto-deploy psy-booking from GitHub main to the reg.ru hosting.
#
# Runs on the server (cron). If origin/main moved, it:
#   1. backups the SQLite DB,
#   2. copies the repo's tg_psy/ (bot), app/ and site/ over the live dirs
#      (overwrite-only: runtime files .env, bookings.db, .venv, spool, logs,
#      bot.pid/lock are not in git and are preserved),
#   3. syncs Python deps,
#   4. restarts the bot and waits until /api/health.php reports db+bot ok,
#   5. records the deployed revision so the next run is a no-op.
#
# Safe to run repeatedly; exits 0 when there is nothing to deploy.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/devilnevecry/psy-booking.git}"
BRANCH="${BRANCH:-main}"
LIVE_TG="${LIVE_TG:-/var/www/u3579369/data/www/tg_psy}"
LIVE_APP="${LIVE_APP:-/var/www/u3579369/data/www/app}"
LIVE_SITE="${LIVE_SITE:-/var/www/u3579369/data/www/juliaturbasova.ru}"
VENV_PY="$LIVE_TG/.venv/bin/python"
MARKER="$LIVE_TG/.deploy_rev"
LOCK="/tmp/psy_auto_deploy.lock"
HEALTH_URL="${HEALTH_URL:-https://juliaturbasova.ru/api/health.php}"

log() { echo "[$(date -Is)] $*"; }

# single instance
exec 9>"$LOCK"
flock -n 9 || { log "another deploy is running; skipping"; exit 0; }

REMOTE="$(git ls-remote "$REPO_URL" "refs/heads/$BRANCH" | cut -f1)"
if [ -z "$REMOTE" ]; then log "ERROR: cannot resolve origin/$BRANCH"; exit 1; fi
OLD="$(cat "$MARKER" 2>/dev/null || echo "")"
if [ "$REMOTE" = "$OLD" ]; then log "up to date ($REMOTE)"; exit 0; fi
log "deploying ${OLD:-<none>} -> $REMOTE"

TMP="$(mktemp -d /tmp/psydeploy.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

if ! git clone -q --depth 1 -b "$BRANCH" "$REPO_URL" "$TMP/repo"; then
  log "ERROR: git clone failed"; exit 1
fi

# safety: online backup before touching the live DB
if [ -x "$LIVE_TG/deploy/backup_db.py" ] || [ -f "$LIVE_TG/deploy/backup_db.py" ]; then
  "$VENV_PY" "$LIVE_TG/deploy/backup_db.py" >>"$LIVE_TG/cron.log" 2>&1 || log "WARN: db backup failed"
fi

# overwrite-only sync: runtime files are not in git, so they survive
git -C "$TMP/repo" archive "origin/$BRANCH" tg_psy | tar -x -C "$TMP"
cp -a "$TMP/tg_psy/." "$LIVE_TG/"

git -C "$TMP/repo" archive "origin/$BRANCH" app | tar -x -C "$TMP"
cp -a "$TMP/app/." "$LIVE_APP/"

git -C "$TMP/repo" archive "origin/$BRANCH" site | tar -x -C "$TMP"
cp -a "$TMP/site/." "$LIVE_SITE/"

# dependencies
"$VENV_PY" -m pip install -q -r "$LIVE_TG/requirements.txt" || { log "ERROR: pip install failed"; exit 1; }

# restart bot (same invocation the watchdog uses)
pkill -f "python -m bot.main" 2>/dev/null || true
sleep 2
cd "$LIVE_TG"
DB_PATH="$LIVE_TG/bookings.db" nohup "$VENV_PY" -m bot.main >>"$LIVE_TG/bot.stdout" 2>&1 &

# wait for health
ok=0
for _ in $(seq 1 45); do
  if curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null \
      | "$VENV_PY" -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("db") and d.get("bot",{}).get("ok") else 1)' 2>/dev/null; then
    ok=1; break
  fi
  sleep 1
done

if [ "$ok" != "1" ]; then
  log "ERROR: health check failed after deploy $REMOTE"
  exit 1
fi

echo "$REMOTE" > "$MARKER"
log "deploy OK: $REMOTE (bot restarted, health ok)"