#!/bin/bash
# Nightly vote on new arrivals (UIC, 2026-12-09: "Vote nightly first"). Runs on the WSL host as
# root from policy-nightly-vote.timer, after the 2 AM discovery run and before the 7:30 AM
# Slack digest:
#
#   close the loop first: a Pending row whose flagged answers are all recorded in the portal gets
#   the reviewer's answers, explanations rewritten for them (answer-locked pass, checked), summary
#   sentences a source contradicts removed, and Review Status = Approved, which the approval sync
#   publishes; a row whose explanations fail their checks is held and named in the digest
#   -> then top the review portal up to 20 open documents (a rolling wave, UIC 2026-12-09): every new
#   arrival, then the oldest waiting Pending Review rows; nothing is skipped for its age
#   -> documents an earlier vote already scored (NIGHTLY_VOTE_REUSE, e.g. the backlog run) are
#      placed from that vote; the rest get Qwen draft, Qwen re-check, second look, per-question
#      pass, then Gemma 4 answers + claim checks, and the release report
#   -> "Needs check" / "Flags open" written on their Pending rows (never approved). 1 in 5 of the
#      documents added get all six answers to check (an honest sample of the answers every version
#      agreed on). A document every version agreed on throughout, and not sampled, takes no room:
#      it waits for auto-release once agreed answers prove >= 95% right (UIC's bar, 2026-12-09)
#   -> nightly_vote_results.json on the data volume: the 7:30 digest links each new policy to
#      its review wave in the portal (main button) and to Airtable (second button), and says
#      how the wave stands. A document that fails 3 nights is parked and named there.
#
# Uses the deployed code (the prod image, no source mount). Writes to Airtable only through
# scripts/apply_release_batch.py --flags-only: analysis fields + Needs check + Flags open, never
# Review Status; the run's snapshot.json holds every row as it was before. Never starts, stops
# or recreates the scheduler. Skips the night (and says why in the digest) if an eval run is
# using the model, the model is in planned maintenance, or the discovery run hasn't finished.
set -uo pipefail

BASE=/opt/policy-tracker-eval
PROD=/opt/policy-tracker
OUT="$BASE/nightly_vote"
DAY="$(date +%F)"
RUN="nightly-$DAY"
LOG="$BASE/logs/nightly-vote-$DAY.log"
IMAGE="${EVAL_IMAGE:-policy-tracker-web:latest}"
VOLUME=policy-tracker_discovery_data
VOLDIR="$(docker volume inspect -f '{{.Mountpoint}}' "$VOLUME")"
MARKER="$VOLDIR/llm_maintenance.json"
RESULTS="$VOLDIR/nightly_vote_results.json"
[ "${NIGHTLY_VOTE_DRY_RUN:-0}" = 1 ] && RESULTS="$BASE/nightly_vote/dry-run-results-$(date +%F-%H%M).json"
PERQ_EXAMPLES="${PERQ_EXAMPLES:-$BASE/perq_examples_dev_v2.json}"
QWEN_UNIT=qwen36-llama-server.service
GEMMA_UNIT=gemma4-llama-server.service
# Qwen has to be back (and the flags written) before the 7:30 digest.
DEADLINE="${NIGHTLY_VOTE_DEADLINE:-07:05}"
NIGHTLY_WAIT_UNTIL="${NIGHTLY_VOTE_WAIT_UNTIL:-05:30}"
SWAPPED=0
# NIGHTLY_VOTE_DRY_RUN=1: plan, vote and report as usual, but write nothing to Airtable and leave the
# digest's results file alone (the would-be results go to the run directory). For the first run by hand.
DRY="${NIGHTLY_VOTE_DRY_RUN:-0}"
APPLY=--apply; [ "$DRY" = 1 ] && APPLY=""
# Server-side settings (not in the repo): NIGHTLY_VOTE_REUSE=finished votes to place documents from,
# as the containers see them, comma-separated: /app/reuse/run-<run>/release-<run>.json ($BASE/data_eval).
[ -f "$BASE/nightly_vote.conf" ] && . "$BASE/nightly_vote.conf"
NIGHTLY_VOTE_REUSE="${NIGHTLY_VOTE_REUSE:-}"
STATE="$OUT/state.json"

mkdir -p "$OUT" "$BASE/logs"
exec >>"$LOG" 2>&1
log() { echo "$(date '+%F %T') $*"; }

# docker --env-file keeps quotes that compose strips; strip them (see deploy/overnight_eval.sh).
ENV_FILE="$BASE/nightly_vote.env"
umask 077
sed -E "s/^([A-Za-z_][A-Za-z0-9_]*)=\"(.*)\"$/\1=\2/; s/^([A-Za-z_][A-Za-z0-9_]*)='(.*)'$/\1=\2/" \
  "$PROD/.env" > "$ENV_FILE.tmp.$$" && mv "$ENV_FILE.tmp.$$" "$ENV_FILE"
umask 022

write_skip() {
  log "skipping tonight's vote: $1"
  python3 -c 'import json,sys,datetime as d; print(json.dumps({"skipped": sys.argv[1], "finished_at": d.datetime.now(d.timezone.utc).isoformat(), "records": []}))' "$1" > "$RESULTS"
}

run() {  # run NAME CMD...: a throwaway container from the prod image (deployed code)
  local name=$1; shift
  docker run --rm --name "pt-vote-$name" --env-file "$ENV_FILE" --add-host host.docker.internal:host-gateway \
    -e INSTRUMENTS_REGISTRY_PATH=/app/registry/instruments.json \
    -e INDIGENOUS_OVERRIDES_PATH=/app/registry/indigenous_ethnicity_overrides.json \
    -e INDIGENOUS_ENRICHMENT_PATH=/app/registry/indigenous_ethnicity_enrichment.json \
    -e PERQ_EXAMPLES_PATH=/app/registry/perq_examples.json -e RELEASE_VOTERS=draft,perq,gemma \
    -e EVAL_HOST_OUT="$OUT" -e LLM_CACHE_DIR=/app/data/eval/llm_cache -e LLM_MAX_CONTEXT_TOKENS=131072 \
    -e NIGHTLY_REVIEW_DB=/app/review_ro/review.db -e NIGHTLY_VOTE_STATE=/app/data/eval/state.json \
    -e NIGHTLY_VOTE_REUSE="$NIGHTLY_VOTE_REUSE" -e EXPLAIN_TEXT_RUNS="${EXPLAIN_TEXT_RUNS:-}" \
    -v "$VOLUME":/app/data -v "$OUT":/app/data/eval \
    -v policy-tracker_review_data:/app/review_ro:ro -v "$BASE/data_eval":/app/reuse \
    -v "$PROD/data/instruments.json":/app/registry/instruments.json:ro \
    -v "$PROD/data/indigenous_ethnicity_overrides.json":/app/registry/indigenous_ethnicity_overrides.json:ro \
    -v "$PROD/data/indigenous_ethnicity_enrichment.json":/app/registry/indigenous_ethnicity_enrichment.json:ro \
    -v "$PERQ_EXAMPLES":/app/registry/perq_examples.json:ro \
    "$IMAGE" "$@"
}
stage() { local s=$1; run "$s" python scripts/overnight_eval.py "$@" --run-date "$RUN" --out /app/data/eval; }

qwen_ok() { curl -sf -m 5 http://127.0.0.1:8080/health | grep -q ok; }
gemma_ok() { curl -sf -m 5 "http://127.0.0.1:8081/health" | grep -q ok; }

restore() {
  if [ "$SWAPPED" = 1 ]; then
    log "restore: Gemma off, Qwen on, marker removed"
    docker stop -t 10 pt-vote-score >/dev/null 2>&1
    systemctl stop "$GEMMA_UNIT" 2>/dev/null
    systemctl is-active --quiet "$QWEN_UNIT" || systemctl start "$QWEN_UNIT"
    for _ in $(seq 1 60); do qwen_ok && break; sleep 5; done
    rm -f "$MARKER"
    SWAPPED=0
    log "Qwen healthy: $(qwen_ok && echo yes || echo NO)"
  fi
}
trap restore EXIT
trap 'exit 143' TERM INT

log "=== nightly vote $RUN ==="

log "dry run: $DRY"
# 1. Leave the model alone while anything else uses it.
if docker ps --format '{{.Names}}' | grep -q '^pt-eval-' || pgrep -f '/opt/policy-tracker-eval/[A-Za-z0-9_]+_run\.sh|overnight_eval\.sh' >/dev/null; then
  write_skip "an answer-key or eval run was using the model"; exit 0
fi
if [ -f "$MARKER" ]; then write_skip "the model was in planned maintenance"; exit 0; fi

# 2. Wait for tonight's discovery run to finish (its deferred digest gets a fresh run_finished_at).
nightly_done() {
  python3 - "$VOLDIR/pending_slack_report.json" <<'PY'
import json, sys, datetime as d
try:
    r = json.load(open(sys.argv[1]))
    at = d.datetime.fromisoformat(str(r.get("run_finished_at") or "").replace("Z", "+00:00"))
except Exception:
    sys.exit(1)
sys.exit(0 if d.datetime.now(d.timezone.utc) - at < d.timedelta(hours=8) else 1)
PY
}
until nightly_done; do
  if [ "$(date +%H:%M)" \> "$NIGHTLY_WAIT_UNTIL" ]; then write_skip "the discovery run hadn't finished by $NIGHTLY_WAIT_UNTIL"; exit 0; fi
  sleep 120
done
qwen_ok || { write_skip "the Qwen model wasn't answering"; exit 0; }

# 3. Close the loop: approve the rows reviewers finished in the portal (Qwen writes their explanations).
CRUN="$RUN-close"
# Saved text for the explanations: earlier nights' runs and the runs whose votes are reused.
EXPLAIN_TEXT_RUNS="$(ls -d "$OUT"/run-nightly-* 2>/dev/null | xargs -rn1 basename | sed 's/^run-//' | paste -sd, -)"
for r in ${NIGHTLY_VOTE_REUSE//,/ }; do EXPLAIN_TEXT_RUNS="$EXPLAIN_TEXT_RUNS,$(dirname "$r")"; done
export EXPLAIN_TEXT_RUNS
run settled python scripts/overnight_eval.py prepare-settled --run-date "$CRUN" --out /app/data/eval; log "prepare-settled exit $?"
NS=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$OUT/run-$CRUN/items.json" 2>/dev/null || echo 0)
if [ "$NS" != 0 ]; then
  log "$NS rows finished in the portal"
  run texts python scripts/overnight_eval.py texts --run-date "$CRUN" --out /app/data/eval; log "texts exit $?"
  run explain python scripts/overnight_eval.py explain --base-url http://host.docker.internal:8080/v1 \
    --model-name Qwen3.6-27B-Q8_0.gguf --run-date "$CRUN" --out /app/data/eval; log "explain exit $?"
  run close python scripts/close_review_loop.py --run-dir "/app/data/eval/run-$CRUN" $APPLY \
    --results "/app/data/eval/run-$CRUN/closed.json"
  log "close exit $?"
fi

# 4. Plan tonight's additions to the wave, then run the Qwen voters on the ones needing a fresh vote.
stage prepare-wave; rc=$?; log "prepare-wave exit $rc"
[ $rc = 0 ] || { write_skip "couldn't read Pending"; exit 0; }
RD="$OUT/run-$RUN"
N=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$RD/items.json" 2>/dev/null || echo 0)
log "$N documents to vote on fresh; plan: $(python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); print({k: len(v) if isinstance(v,(list,dict)) else v for k,v in p.items()})' "$RD/wave_plan.json")"
if [ "$N" != 0 ]; then
  for s in reanalyze "score --tag qwen" second-look perq; do
    # shellcheck disable=SC2086
    stage $s --base-url http://host.docker.internal:8080/v1 --model-name Qwen3.6-27B-Q8_0.gguf; log "$s exit $?"
  done

  # Gemma 4 (the third voter), bounded by the deadline; Qwen always comes back (trap).
  secs=$(( $(date -d "$DEADLINE" +%s) - $(date +%s) ))
  if [ "$secs" -gt 600 ]; then
    until_utc=$(date -u -d "+$((secs + 600)) seconds" --iso-8601=seconds)
    python3 -c 'import json,sys,datetime as d; print(json.dumps({"reason": sys.argv[1], "started_at": d.datetime.now(d.timezone.utc).isoformat(), "until": sys.argv[2]}))' \
      "the nightly vote is running its Gemma check ($N policies)" "$until_utc" > "$MARKER"
    SWAPPED=1
    log "swapping to Gemma 4"; systemctl stop "$QWEN_UNIT"; sleep 3; systemctl start "$GEMMA_UNIT"
    for _ in $(seq 1 120); do gemma_ok && break; sleep 5; done
    log "Gemma healthy: $(gemma_ok && echo yes || echo NO)"
    timeout $(( $(date -d "$DEADLINE" +%s) - $(date +%s) )) bash -c "$(declare -f run stage); ENV_FILE='$ENV_FILE' OUT='$OUT' VOLUME='$VOLUME' PROD='$PROD' PERQ_EXAMPLES='$PERQ_EXAMPLES' IMAGE='$IMAGE' RUN='$RUN' BASE='$BASE' NIGHTLY_VOTE_REUSE='$NIGHTLY_VOTE_REUSE'; stage score --tag gemma --base-url http://host.docker.internal:8081/v1 --model-name gemma4-eval --primary-limit 400000"
    log "gemma score exit $?"
    restore
  else
    log "no time left for Gemma before $DEADLINE; answers without it are all flagged"
  fi
  stage report --no-slack; log "report exit $?"
  K=$(python3 -c 'import sys; n=int(sys.argv[1]); print(max(1, round(n * 0.2)))' "$N")
  run apply python scripts/apply_release_batch.py --report "/app/data/eval/run-$RUN/release-$RUN.json" $APPLY --flags-only \
    --sample-full-review "$K" --seed "$RUN" --results "/app/data/eval/run-$RUN/applied-fresh.json"
  log "apply (fresh votes) exit $?"
fi

# 5. Place the documents an earlier vote already scored; 1 in 5 get a full review.
python3 - "$RD/wave_plan.json" "$RD" <<'PY' > "$RD/reuse_batches.txt"
import json, sys, pathlib
plan = json.load(open(sys.argv[1]))
for i, (report, ids) in enumerate(sorted(plan["reuse"].items())):
    (pathlib.Path(sys.argv[2]) / f"reuse-{i}.ids").write_text("\n".join(ids) + "\n")
    print(f"{i} {report} {max(1, round(len(ids) * 0.2)) if ids else 0}")
PY
while read -r i report k; do
  [ -n "$i" ] || continue
  run apply python scripts/apply_release_batch.py --report "$report" $APPLY --flags-only --ids "/app/data/eval/run-$RUN/reuse-$i.ids" \
    --sample-full-review "$k" --seed "$RUN" --results "/app/data/eval/run-$RUN/applied-reuse-$i.json"
  log "apply (reused votes from $report) exit $?"
done < "$RD/reuse_batches.txt"

# 6. Remember failures and refused reuses; leave the results for the 7:30 digest.
python3 - "$RD" "$STATE" "$RESULTS" "$OUT/run-$CRUN/closed.json" $APPLY <<'PY'
import json, sys, pathlib, datetime as d
rd, state_path, results_path = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
closed_path = pathlib.Path(sys.argv[4])
closed = json.loads(closed_path.read_text()) if closed_path.exists() else {}
plan = json.loads((rd / "wave_plan.json").read_text())
state = json.loads(state_path.read_text()) if state_path.exists() else {}
fails, refused = state.setdefault("failures", {}), set(state.get("reuse_skipped") or [])
agreed = set(state.get("agreed") or [])
records = []
for f in sorted(rd.glob("applied-*.json")):
    reuse = f.name.startswith("applied-reuse")
    for r in json.loads(f.read_text()).get("records") or []:
        records.append(r)
        if r.get("written"):
            fails.pop(r["record_id"], None)
        elif r.get("skipped") == "nothing flagged":
            agreed.add(r["record_id"])  # waits for auto-release; takes no room in the wave
            fails.pop(r["record_id"], None)
        elif reuse and r.get("skipped"):
            refused.add(r["record_id"])  # next night it gets a fresh vote instead
        elif not reuse and r.get("skipped") not in ("", None, "nothing flagged"):
            fails[r["record_id"]] = fails.get(r["record_id"], 0) + 1
voted = {r["record_id"] for r in records}
for rid in plan["new"] + plan["fresh"]:
    if rid not in voted:  # never reached the report (the vote broke off)
        fails[rid] = fails.get(rid, 0) + 1
        records.append({"record_id": rid, "written": False, "skipped": "the vote didn't finish"})
state["reuse_skipped"] = sorted(refused)
state["agreed"] = sorted(agreed)
if "--apply" in sys.argv[5:]:  # a dry run leaves the state alone
    state_path.write_text(json.dumps(state, indent=1))
snap = {r["id"]: r.get("fields") or {} for r in json.loads((rd / "snapshot.json").read_text())["pending"]}
written = [r for r in records if r.get("written")]
wave = {
    "open_before": plan["open_before"],
    "added": len(written),
    "added_new": sum(1 for r in written if r["record_id"] in plan["new"]),
    "full_review": sum(1 for r in written if r.get("full_review")),
    "waiting_after": max(0, plan["waiting"] - len(written) - sum(1 for r in records if r.get("skipped") == "nothing flagged")),
    "agreed_waiting": len(agreed),
    "parked": [{"record_id": rid, "title": snap.get(rid, {}).get("Name", ""), "state": snap.get(rid, {}).get("State", "")} for rid in plan["parked"]],
    "not_written": [{"record_id": r["record_id"], "title": snap.get(r["record_id"], {}).get("Name", ""), "why": r.get("skipped", "")} for r in records if not r.get("written") and r.get("skipped") != "nothing flagged"],
}
wave["approved"] = [{k: a.get(k) for k in ("record_id", "state", "title", "changed_answers", "removed_sentences")} for a in closed.get("approved") or []]
wave["held"] = closed.get("held") or []
results_path.write_text(json.dumps({"finished_at": d.datetime.now(d.timezone.utc).isoformat(), "records": records, "wave": wave}, indent=1))
print("wave:", {k: (len(v) if isinstance(v, list) else v) for k, v in wave.items()})
PY
log "=== nightly vote $RUN done ==="
