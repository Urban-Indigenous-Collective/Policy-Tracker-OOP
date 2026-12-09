#!/usr/bin/env bash
# Give the review runner a long-lived Claude Code sign-in, without it touching the screen or a
# command line:   claude setup-token   (copy the sk-ant-oat… line), then
#                 pbpaste | bash deploy/review-claude-runner/set-claude-token.sh
set -euo pipefail
F="$HOME/.config/mmip-review-runner/env"
mkdir -p "$(dirname "$F")"; umask 077; touch "$F"; chmod 600 "$F"
if [ -t 0 ]; then
  printf 'Paste the token from claude setup-token (nothing shows as you paste), then press Return: '
  IFS= read -rs RAW; echo
else
  RAW="$(cat)"
fi
VALUE="$(printf '%s' "$RAW" | tr -d '\r\n[:space:]')"
[[ "$VALUE" == sk-ant-* ]] || { echo "That isn't a Claude Code token (it starts with sk-ant-oat); nothing saved."; exit 1; }
{ grep -v '^CLAUDE_CODE_OAUTH_TOKEN=' "$F" || true; printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$VALUE"; } > "$F.tmp"
mv "$F.tmp" "$F"; chmod 600 "$F"
launchctl kickstart -k "gui/$(id -u)/org.urbanindigenouscollective.mmip-review-runner" 2>/dev/null || true
echo "Saved CLAUDE_CODE_OAUTH_TOKEN (${#VALUE} characters) and restarted the runner."
