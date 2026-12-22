#!/usr/bin/env bash
# Auto-deploy psy-booking from GitHub main to the reg.ru hosting.
#
# Runs on the server (cron). If the source checkout is ahead of the last
# deployed revision, it:
#   1. backups the SQLite DB,
#   2. copies the repo's tg_psy/ (bot), app/ and site/ over the live dirs
#      (overwrite-only: runtime files .env, bookings.db, .venv, spool, logs,
#      bot.pid/lock are not in git and are preserved),
#   3. syncs Python deps,
#   4. restarts the bot and waits until /api/health.php reports db+bot ok,
#   5. records the deployed revision so the next run is a no-op.
#
# Set REPO_DIR to deploy from an existing checkout instead of cloning.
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

TMP="$(mktemp -d /tmp/psydeploy.XXXXXX)"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

if [ -n "${REPO_DIR:-}" ] && [ -d "$REPO_DIR/.git" ]; then
  SRC="$REPO_DIR"
else
  git clone -q --depth 1 -b "$BRANCH" "$REPO_URL" "$TMP/repo" \
    || { log "ERROR: git clone failed"; exit 1; }
  SRC="$TMP/repo"
fi

SRC_HEAD="$(git -C "$SRC" rev-parse HEAD)"
OLD="$(cat "$MARKER" 2>/dev/null || echo "")"
if [ "$SRC_HEAD" = "$OLD" ]; then log "up to date ($SRC_HEAD)"; exit 0; fi
log "deploying ${OLD:-<none>} -> $SRC_HEAD"

# safety: online backup before touching the live DB
if [ -f "$LIVE_TG/deploy/backup_db.py" ]; then
  "$VENV_PY" "$LIVE_TG/deploy/backup_db.py" >>"$LIVE_TG/cron.log" 2>&1 || log "WARN: db backup failed"
fi

# overwrite-only sync: runtime files are not in git, so they survive
# tg_psy (the bot) is mandatory; app/site are stateless PHP (best effort)
cp -a "$SRC/tg_psy/." "$LIVE_TG/" || { log "ERROR: tg_psy sync failed"; exit 1; }
if [ -w "$LIVE_APP" ]; then
  cp -a "$SRC/app/." "$LIVE_APP/" && log "synced $LIVE_APP"
else
  log "WARN: $LIVE_APP not writable, skipping app"
fi
if [ -w "$LIVE_SITE" ]; then
  cp -a "$SRC/site/." "$LIVE_SITE/" && log "synced $LIVE_SITE"
else
  log "WARN: $LIVE_SITE not writable, skipping site"
fi

# dependencies
"$VENV_PY" -m pip install -q -r "$LIVE_TG/requirements.txt" \
  || { log "ERROR: pip install failed"; exit 1; }

# restart bot (same invocation the watchdog uses)
pkill -f "python -m bot.main" 2>/dev/null || true
sleep 2
cd "$LIVE_TG"
# 9>&- : do not leak the lock fd into the long-running bot, otherwise the
# lock would stay held by the bot and every later cron run would skip.
DB_PATH="$LIVE_TG/bookings.db" nohup "$VENV_PY" -m bot.main >>"$LIVE_TG/bot.stdout" 2>&1 9>&- &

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
  log "ERROR: health check failed after deploy $SRC_HEAD"
  exit 1
fi

echo "$SRC_HEAD" > "$MARKER"
log "deploy OK: $SRC_HEAD (bot restarted, health ok)"