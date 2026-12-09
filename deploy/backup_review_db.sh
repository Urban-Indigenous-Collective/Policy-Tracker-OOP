#!/bin/bash
# Copy the review panel's newest nightly database snapshot off the Docker volume.
#
# The scheduler's review_db_backup job (03:15 by default) writes a consistent SQLite
# snapshot to /app/review_data/backups inside the review_data volume and keeps 14. That
# volume lives on the same disk as the app, so run this from the host's own backup routine
# (cron, or whatever already backs up /opt/policy-tracker) to keep a copy elsewhere.
#
#   sudo deploy/backup_review_db.sh /path/to/backups/review
set -euo pipefail

DEST="${1:-/opt/policy-tracker-backups/review}"
DEPLOY_PATH="${DEPLOY_PATH:-/opt/policy-tracker}"
KEEP="${KEEP:-30}"

cd "$DEPLOY_PATH"
mkdir -p "$DEST"
chmod 700 "$DEST"

latest="$(docker compose exec -T scheduler sh -c 'ls -1t /app/review_data/backups/review-*.db 2>/dev/null | head -1' || true)"
if [[ -z "$latest" ]]; then
  echo "No review DB snapshot yet (the scheduler's review_db_backup job hasn't run)."
  exit 0
fi

name="$(basename "$latest")"
docker compose cp "scheduler:$latest" "$DEST/$name"
chmod 600 "$DEST/$name"
echo "Copied $name to $DEST"

# Keep the newest $KEEP copies.
ls -1t "$DEST"/review-*.db 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
