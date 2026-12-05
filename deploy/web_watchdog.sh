#!/bin/bash
# One check of the policy-tracker web service, run every 2 minutes by
# policy-web-watchdog.timer on the host. Docker marks a hung container "unhealthy"
# but never restarts it; this does, and says so in Slack.
#
#   no reply, WATCHDOG_FAILURES checks in a row -> restart web (at most once per cooldown)
#   error replies                               -> Slack only; a restart would not help
#
# It does not watch the Cloudflare tunnel or nginx.
set -uo pipefail

WEB="${WATCHDOG_WEB_CONTAINER:-policy-tracker-web-1}"
SCHEDULER="${WATCHDOG_SCHEDULER_CONTAINER:-policy-tracker-scheduler-1}"
URL="${WATCHDOG_URL:-http://127.0.0.1:8002}"
STATE="${WATCHDOG_STATE_DIR:-/var/lib/policy-web-watchdog}"
FAILURES="${WATCHDOG_FAILURES:-3}"
COOLDOWN="${WATCHDOG_COOLDOWN_SECONDS:-1800}"
TIMEOUT="${WATCHDOG_TIMEOUT_SECONDS:-30}"

mkdir -p "$STATE"

log() { echo "$(date '+%F %T') $*"; }
get() { cat "$STATE/$1" 2>/dev/null || echo 0; }
put() { echo "$2" >"$STATE/$1"; }

# Sends through whichever app container has the Slack settings and can run.
notify() {
  local container
  for container in "$SCHEDULER" "$WEB"; do
    docker exec "$container" python -c \
      'import sys; from slack_client import SlackNotifier; sys.exit(0 if SlackNotifier().notify_info(sys.argv[1]) else 1)' \
      "$1" >/dev/null 2>&1 && return 0
  done
  log "Slack message not sent: $1"
  return 1
}

# Prints ok, silent (no reply in time) or the HTTP status.
probe() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' -m "$TIMEOUT" "$URL$1")" || { echo silent; return; }
  if [[ "$code" == 200 ]]; then echo ok; else echo "$code"; fi
}

if [[ "$(docker inspect -f '{{.State.Health.Status}}' "$WEB" 2>/dev/null)" == starting ]]; then
  log "web is starting; not checked"
  exit 0
fi

health="$(probe /health-check)"
data="$(probe /api/v1/states)"

if [[ "$health" == ok && "$data" == ok ]]; then
  if [[ -f "$STATE/reported" ]]; then
    notify ":white_check_mark: Policy tracker website data is answering again." && rm -f "$STATE/reported"
  fi
  rm -f "$STATE/still_down_reported"
  put failures 0
  exit 0
fi

count=$(($(get failures) + 1))
put failures "$count"
log "check failed ($count/$FAILURES): health=$health data=$data"
((count >= FAILURES)) || exit 0

if [[ "$health" != silent && "$data" != silent ]]; then
  if [[ ! -f "$STATE/reported" ]]; then
    notify ":warning: Policy tracker website data is returning errors (health=$health data=$data). Not restarting; a restart would not fix this." \
      && touch "$STATE/reported"
  fi
  exit 0
fi

now="$(date +%s)"
if ((now - $(get last_restart) < COOLDOWN)); then
  if [[ ! -f "$STATE/still_down_reported" ]]; then
    notify ":rotating_light: Policy tracker website data is still not answering after a restart. It needs a person." \
      && touch "$STATE/still_down_reported" "$STATE/reported"
  fi
  exit 0
fi

put last_restart "$now"
put failures 0
touch "$STATE/reported"
if docker restart "$WEB" >/dev/null; then
  log "restarted $WEB"
  notify ":warning: Policy tracker website data stopped answering ($count checks in a row). Restarted the web service."
else
  log "could not restart $WEB"
  notify ":rotating_light: Policy tracker website data stopped answering and the web service could not be restarted."
fi
