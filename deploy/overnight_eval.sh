#!/bin/bash
# Overnight eval (docs/ANALYSIS_EVAL_PLAN.md Phases 1-5). Run on the WSL host as root:
#   nohup bash deploy/overnight_eval.sh <git-sha> <YYYY-MM-DD> &
#
# Runs scripts/overnight_eval.py from an exported copy of <git-sha> in throwaway
# containers built from the prod image. Never writes to Airtable. Order:
#   snapshot -> draft 10 + Qwen score 10 (timing) -> rest of Qwen work
#   -> wait for the 2 AM nightly to finish -> stop Qwen, Gemma via Ollama, score
#   -> Gemma out, Qwen back (always, via trap) -> report + Slack.
set -uo pipefail

SHA="${1:?git sha}"
RUN_DATE="${2:?run date YYYY-MM-DD}"
BASE=/opt/policy-tracker-eval
SRC="$BASE/src-$SHA"
OUT="$BASE/data_eval"
LOG="$BASE/logs/run-$RUN_DATE.log"
IMAGE="${EVAL_IMAGE:-policy-tracker-web:latest}"
QWEN_UNIT=qwen36-llama-server.service
# Second checker: Gemma 4 31B (Q8) on its own llama-server unit, set up like Qwen's (one
# request at a time, all layers on the GPU, 131K context, reasoning off; unit file in
# deploy/gemma4-llama-server.service). It gets the same document room as Qwen; Gemma 3 ran
# through Ollama capped at 32K tokens and 90K characters, which cut long bills short.
GEMMA_UNIT=gemma4-llama-server.service
# Settled UIC examples for the per-question pass (kept on the server, not in the public repo)
# and which versions vote on each answer (release_vote.py).
# Dev-half examples only, so the blind-review test half stays unseen (build_blind_gold.py).
PERQ_EXAMPLES="${PERQ_EXAMPLES:-$BASE/perq_examples_dev.json}"
RELEASE_VOTERS="${RELEASE_VOTERS:-draft,perq,gemma}"
# UIC's blind-review documents as gold (scripts/build_blind_gold.py; server-only file). Only
# mounted when it exists: docker would otherwise create an empty directory in its place.
BLIND_GOLD="${BLIND_GOLD:-$BASE/blind_gold.json}"
BLIND_ARGS=()
[ -f "$BLIND_GOLD" ] && BLIND_ARGS=(-e BLIND_GOLD_PATH=/app/registry/blind_gold.json -v "$BLIND_GOLD":/app/registry/blind_gold.json:ro)
GEMMA_PORT="${GEMMA_PORT:-8081}"
GEMMA_MODEL="${GEMMA_MODEL:-gemma4-eval}"
GEMMA_PRIMARY_LIMIT="${GEMMA_PRIMARY_LIMIT:-400000}"
GEMMA_CONTEXT_TOKENS="${GEMMA_CONTEXT_TOKENS:-131072}"
# Reviewed-set check (daytime): FROM_RUN=<date of an earlier run> re-uses its saved list;
# SKIP_NIGHTLY_WAIT=1 skips waiting for the 2 AM run; NO_SLACK_REPORT=1 keeps the report out of Slack.
FROM_RUN="${FROM_RUN:-}"
EVAL_NAME="${EVAL_NAME:-Overnight eval}"
# GEMMA_DEADLINE="YYYY-MM-DD HH:MM" (server time): the Gemma pass stops there, however far it
# got, and Qwen comes back, so a daytime check can never overlap the 2 AM nightly. Scoring is
# resumable, so a stopped pass can be finished later.
GEMMA_DEADLINE="${GEMMA_DEADLINE:-}"
NIGHTLY_DEADLINE="${NIGHTLY_DEADLINE:-08:00}"
SWAPPED=0

mkdir -p "$OUT" "$BASE/logs"
exec >>"$LOG" 2>&1

# `docker run --env-file` keeps surrounding quotes (compose strips them), which turns
# AIRTABLE_TABLE="Main v3" into a table literally named "Main v3" (403). Strip them.
ENV_FILE="$BASE/eval.env"
umask 077
sed -E "s/^([A-Za-z_][A-Za-z0-9_]*)=\"(.*)\"$/\1=\2/; s/^([A-Za-z_][A-Za-z0-9_]*)='(.*)'$/\1=\2/" \
  /opt/policy-tracker/.env > "$ENV_FILE.tmp.$$" && mv "$ENV_FILE.tmp.$$" "$ENV_FILE"
umask 022

log() { echo "$(date '+%F %T') $*"; }

slack() {
  local url
  url="$(grep -E '^SLACK_WEBHOOK_URL=' /opt/policy-tracker/.env | tail -1 | cut -d= -f2-)"
  [ -n "$url" ] || return 0
  python3 -c 'import json,sys; print(json.dumps({"text": sys.argv[1]}))' "$1" \
    | curl -s -m 15 -X POST -H 'Content-Type: application/json' --data @- "$url" >/dev/null || true
}

stage() {
  docker run --rm --name "pt-eval-$1-$$" \
    --env-file "$ENV_FILE" \
    --add-host host.docker.internal:host-gateway \
    -e GIT_COMMIT_SHA="$SHA" \
    -e INSTRUMENTS_REGISTRY_PATH=/app/registry/instruments.json \
    -e EVAL_HOST_OUT="$OUT" \
    -e LLM_CACHE_DIR=/app/data/eval/llm_cache \
    -e LLM_MAX_CONTEXT_TOKENS="${LLM_MAX_CONTEXT_TOKENS:-131072}" \
    -v "$SRC":/app \
    -v policy-tracker_discovery_data:/app/data \
    -v "$OUT":/app/data/eval \
    -v "$SRC/data/instruments.json":/app/registry/instruments.json:ro \
    -e PERQ_EXAMPLES_PATH=/app/registry/perq_examples.json \
    -v "$PERQ_EXAMPLES":/app/registry/perq_examples.json:ro \
    -e RELEASE_VOTERS="$RELEASE_VOTERS" \
    "${BLIND_ARGS[@]}" \
    "$IMAGE" python scripts/overnight_eval.py "$@" --run-date "$RUN_DATE" --out /app/data/eval
}

qwen_healthy() { curl -sf -m 5 http://127.0.0.1:8080/health | grep -q ok; }

# Planned-maintenance marker (llm/maintenance.py) on the shared data volume: while it
# is present the scheduler's health checks report planned downtime instead of an outage.
MARKER="$(docker volume inspect -f '{{.Mountpoint}}' policy-tracker_discovery_data)/llm_maintenance.json"

start_maintenance() {
  # Expected end: remaining records x 90s (measured ~70s) + 45 min, so the marker
  # outlives the pass but still expires on its own if this script dies.
  local remaining secs until_utc until_et
  remaining=$(python3 - "$OUT/run-$RUN_DATE" <<'PY'
import json, sys, pathlib
rd = pathlib.Path(sys.argv[1])
def ids(name):
    p = rd / name
    return {json.loads(l)["record_id"] for l in p.read_text().splitlines() if l.strip()} if p.exists() else set()
ok = {json.loads(l)["record_id"] for l in (rd / "staging.jsonl").read_text().splitlines() if l.strip() and json.loads(l).get("status") == "ok"}
print(len(ok - ids("score-gemma.jsonl")))
PY
)
  secs=$(( remaining * 90 + 2700 ))
  if [ -n "$GEMMA_DEADLINE" ]; then
    local cap=$(( $(date -d "$GEMMA_DEADLINE" +%s) - $(date +%s) + 600 ))
    [ "$cap" -lt "$secs" ] && secs=$cap
    [ "$secs" -lt 600 ] && secs=600
  fi
  until_utc=$(date -u -d "+${secs} seconds" --iso-8601=seconds)
  until_et=$(TZ=America/New_York date -d "+${secs} seconds" '+%-I:%M %p ET')
  python3 -c 'import json,sys; print(json.dumps({"reason": sys.argv[1], "started_at": sys.argv[2], "until": sys.argv[3]}))' \
    "the overnight eval is running its Gemma check ($remaining records)" "$(date -u --iso-8601=seconds)" "$until_utc" > "$MARKER"
  log "maintenance marker written (until $until_utc)"
  slack ":arrows_counterclockwise: $EVAL_NAME: swapping Qwen out for the Gemma check now ($remaining records). Qwen should be back by about $until_et. The site's LLM features and any LLM health check will show planned maintenance until then — not an outage."
}

end_maintenance() { rm -f "$MARKER"; }

swap_back() {
  log "swap back: unloading Gemma, starting Qwen"
  systemctl stop "$GEMMA_UNIT" >/dev/null 2>&1 || true
  sleep 5
  systemctl start "$QWEN_UNIT"
  for _ in $(seq 1 60); do
    if qwen_healthy; then
      SWAPPED=0
      end_maintenance
      log "Qwen healthy again"
      slack ":white_check_mark: $EVAL_NAME: Gemma check finished and Qwen is back up."
      return 0
    fi
    sleep 5
  done
  # Clear the marker anyway so real "LLM is down" alerts fire again.
  end_maintenance
  log "ERROR: Qwen did not come back"
  slack ":rotating_light: $EVAL_NAME: Qwen llama-server did not come back after the Gemma pass. Run: systemctl start $QWEN_UNIT"
  return 1
}

on_exit() {
  local code=$?
  if [ "$SWAPPED" = 1 ]; then swap_back; fi
  if [ "$code" != 0 ]; then
    slack ":warning: $EVAL_NAME $RUN_DATE stopped early (exit $code). Log: $LOG"
  fi
}
trap on_exit EXIT

wait_for_nightly() {
  [ "${SKIP_NIGHTLY_WAIT:-0}" = 1 ] && return 0
  # The 2 AM ET nightly uses the same llama-server; never take Qwen away mid-run.
  local start since deadline
  start=$(date -d "$RUN_DATE 02:00" +%s)
  since=$(date -d "$RUN_DATE 01:55" --iso-8601=seconds)
  deadline=0
  [ "$NIGHTLY_DEADLINE" = none ] || deadline=$(date -d "$RUN_DATE $NIGHTLY_DEADLINE" +%s)
  while :; do
    if [ "$(date +%s)" -ge "$start" ] && \
       docker logs --since "$since" policy-tracker-scheduler-1 2>&1 | grep -q "Nightly pipeline finished"; then
      log "nightly finished"
      return 0
    fi
    if [ "$NIGHTLY_DEADLINE" != none ] && [ "$(date +%s)" -ge "$deadline" ]; then
      log "nightly not finished by $NIGHTLY_DEADLINE"
      return 1
    fi
    sleep 60
  done
}

log "=== overnight eval $RUN_DATE @ $SHA ==="
[ -d "$SRC" ] || { log "missing $SRC"; exit 2; }

# MODE=review-sheet: wait for the 2 AM nightly, then draft the bills and resolutions on the
# review list with the current code and write a confirm-or-correct sheet. Qwen only; no Gemma,
# no scoring, nothing written to Airtable. Needs FROM_RUN (an earlier run's saved list).
if [ "${MODE:-}" = review-sheet ]; then
  NIGHTLY_DEADLINE=none   # no cutoff: wait for the nightly however long it takes
  slack ":clipboard: $EVAL_NAME: queued. It waits for tonight's nightly run, however long that takes, then drafts the bills and resolutions on the review list (about 15 minutes) and posts here when the sheet is ready."
  wait_for_nightly
  qwen_healthy || { log "Qwen not healthy after the nightly"; exit 3; }
  slack ":hourglass_flowing_sand: $EVAL_NAME: the nightly run has finished, so drafting the review list now."
  stage prepare-review --from-run "$FROM_RUN" || exit 4
  stage reanalyze || exit 5
  stage second-look --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf || log "second look incomplete; the sheet shows those records as needing a decision"
  stage review-sheet || exit 6
  log "review sheet: $OUT/run-$RUN_DATE/review-sheet-$RUN_DATE.csv"
  slack ":clipboard: $EVAL_NAME: the confirm-or-correct sheet for the bills and resolutions on the review list is ready."
  log "=== done ==="
  exit 0
fi
qwen_healthy || { log "Qwen not healthy at start"; exit 3; }

if [ -n "$FROM_RUN" ]; then stage prepare-gold --from-run "$FROM_RUN" || exit 4; else stage snapshot || exit 4; fi
stage reanalyze --limit 10 || exit 5
stage score --tag qwen --limit 10 --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf || exit 6
log "timing sample written"
touch "$OUT/run-$RUN_DATE/.timing_ready"

stage reanalyze || exit 7
stage score --tag qwen --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf || exit 8
stage second-look --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf || log "second look incomplete; the report holds those records"
stage perq --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf || log "per-question pass incomplete; the report holds those records"
log "Qwen work done"

if wait_for_nightly; then
  if [ -n "$GEMMA_DEADLINE" ] && [ "$(date +%s)" -ge "$(date -d "$GEMMA_DEADLINE" +%s)" ]; then
    log "past the Gemma deadline ($GEMMA_DEADLINE); skipping the Gemma pass"
    slack ":warning: $EVAL_NAME: it was too late to run the Gemma check before the nightly run, so Qwen stays up. The Gemma pass can be finished later."
    stage report --no-slack || exit 9
    log "=== done ==="
    exit 0
  fi
  log "swapping to Gemma"
  start_maintenance
  systemctl stop "$QWEN_UNIT"
  SWAPPED=1
  sleep 5
  systemctl start "$GEMMA_UNIT"
  gemma_up=0
  for _ in $(seq 1 120); do
    curl -sf -m 5 "http://127.0.0.1:$GEMMA_PORT/health" | grep -q ok && { gemma_up=1; break; }
    sleep 5
  done
  if [ "$gemma_up" = 1 ]; then
    log "Gemma loaded: $(nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader 2>/dev/null)"
    WATCHDOG=""
    if [ -n "$GEMMA_DEADLINE" ]; then
      left=$(( $(date -d "$GEMMA_DEADLINE" +%s) - $(date +%s) ))
      [ "$left" -lt 60 ] && left=60
      ( sleep "$left"; log "Gemma deadline $GEMMA_DEADLINE reached; stopping the Gemma pass"; docker stop -t 30 "pt-eval-score-$$" >/dev/null 2>&1 ) &
      WATCHDOG=$!
    fi
    LLM_MAX_CONTEXT_TOKENS="$GEMMA_CONTEXT_TOKENS" stage score --tag gemma --base-url "http://host.docker.internal:$GEMMA_PORT/v1" \
      --model-name "$GEMMA_MODEL" --primary-limit "$GEMMA_PRIMARY_LIMIT" || log "Gemma scoring exited non-zero"
    [ -n "$WATCHDOG" ] && kill "$WATCHDOG" 2>/dev/null
  else
    log "Gemma failed to load; report will hold everything for missing second check"
  fi
  swap_back || true
else
  slack ":warning: $EVAL_NAME: the nightly pipeline had not finished by $NIGHTLY_DEADLINE, so the Gemma pass was skipped (every record will be held for 'no Gemma second-model check')."
fi

if [ "${NO_SLACK_REPORT:-0}" = 1 ]; then stage report --no-slack || exit 9; else stage report || exit 9; fi
log "=== done ==="
