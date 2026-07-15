#!/usr/bin/env bash
#
# run_pipeline.sh — nightly F1 data pipeline orchestrator (cron-invoked).
#
# Runs extract → dbt build → story_engine detector in order.  Designed for
# unattended execution on datalab:
#
#   - flock on /tmp/f1-pipeline.lock prevents overlapping runs (single-writer DuckDB).
#     If another run holds the lock, we log and exit 0 (not an error).
#   - All stdout/stderr is tee'd to logs/pipeline_YYYYMMDD_HHMMSS.log and cron mail.
#   - On full success, curls UPTIME_KUMA_PUSH_URL (from .env) as a heartbeat.
#     On any failure, we do NOT ping Kuma — the missing heartbeat triggers its alert.
#
# Manual run (from anywhere):
#   ./run_pipeline.sh
#
# Optional env overrides (via .env or shell):
#   SEASON=2026          — passed to extract modules (update for 2026+)
#   UPTIME_KUMA_PUSH_URL — Uptime Kuma push monitor URL (no secrets in this file)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Self-exec under flock (non-blocking).  If lock is held, exec fails and we exit 0.
[ "${FLOCKED:-}" != "$0" ] && exec env FLOCKED="$0" flock -n /tmp/f1-pipeline.lock "$0" "$@" || :
if [ "${FLOCKED:-}" != "$0" ]; then
  echo "$(date '+%Y-%m-%dT%H:%M:%S') another run in progress, exiting"
  exit 0
fi

mkdir -p logs
LOG="logs/pipeline_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

echo "=== F1 pipeline start $(date '+%Y-%m-%dT%H:%M:%S') ==="
echo "log file: $LOG"
echo "working directory: $SCRIPT_DIR"

# Export variables from .env (UPTIME_KUMA_PUSH_URL, optional SEASON override, etc.)
set -a
[ -f .env ] && . ./.env
set +a

SEASON="${SEASON:-$(date +%Y)}"

source venv/bin/activate

STEP=""
fail() {
  echo "PIPELINE FAILED at step: ${STEP:-unknown}"
  exit 1
}

# --- extract -----------------------------------------------------------------
STEP="extract (race results)"
echo "--- $STEP ---"
python3 -m extract.extract --season "$SEASON"

STEP="extract (sprint results)"
echo "--- $STEP ---"
python3 -m extract.extract_sprint --season "$SEASON"

STEP="extract (standings)"
echo "--- $STEP ---"
python3 -m extract.extract_standings --season "$SEASON"

STEP="extract (race schedule)"
echo "--- $STEP ---"
python3 -m extract.extract_schedule --season "$SEASON"

# --- dbt ---------------------------------------------------------------------
STEP="dbt build"
echo "--- $STEP ---"
dbt_exit=0
(
  cd dbt && dbt build --profiles-dir .
) || dbt_exit=$?
cd "$SCRIPT_DIR"
if [ "$dbt_exit" -ne 0 ]; then
  fail
fi

# --- detector (posts recap when stable; no --dry-run) ------------------------
STEP="story_engine detector"
echo "--- $STEP ---"
python3 -m story_engine.detector --season "$SEASON" || fail

STEP="story_engine preview"
echo "--- $STEP ---"
python3 -m story_engine.preview --season "$SEASON" || fail

# --- success -----------------------------------------------------------------
if [ -n "${UPTIME_KUMA_PUSH_URL:-}" ]; then
  curl -fsS "${UPTIME_KUMA_PUSH_URL}?status=up&msg=OK" -o /dev/null \
    || echo "warning: kuma push failed"
else
  echo "warning: UPTIME_KUMA_PUSH_URL not set; skipping heartbeat"
fi

echo "=== F1 pipeline success $(date '+%Y-%m-%dT%H:%M:%S') ==="
exit 0
