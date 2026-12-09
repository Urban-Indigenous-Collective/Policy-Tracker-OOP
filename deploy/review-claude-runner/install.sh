#!/usr/bin/env bash
# Install the MMIP review panel's Claude runner on this Mac (launchd, starts at login, kept alive).
#   bash deploy/review-claude-runner/install.sh
# It keeps its settings in ~/.config/mmip-review-runner/env (chmod 600) and never prints a secret:
# - REVIEW_RUNNER_TOKEN: made here if missing; the server's .env needs the same value
#   (the runner and server compare it as a Bearer token).
# - CLAUDE_CODE_OAUTH_TOKEN: the long-lived Claude Code sign-in from `claude setup-token`.
#   Copied from the ShockTalk site runner's env file if that has one; otherwise add it with
#   pbpaste | bash deploy/review-claude-runner/set-claude-token.sh
# Logs: ~/Library/Logs/mmip-review-runner/runner.log
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="org.urbanindigenouscollective.mmip-review-runner"
ENV_DIR="$HOME/.config/mmip-review-runner"
ENV_FILE="$ENV_DIR/env"
LOGS="$HOME/Library/Logs/mmip-review-runner"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SHOCKTALK_ENV="$HOME/Developer/shocktalk_marketing_agent/.site-runner.env"

mkdir -p "$ENV_DIR" "$LOGS"
chmod 700 "$ENV_DIR"
umask 077
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

if ! grep -q '^REVIEW_RUNNER_TOKEN=' "$ENV_FILE"; then
  printf 'REVIEW_RUNNER_TOKEN=%s\n' "$(openssl rand -hex 32)" >> "$ENV_FILE"
  echo "Made a runner token. Put the same REVIEW_RUNNER_TOKEN in the server's .env."
fi
if ! grep -q '^CLAUDE_CODE_OAUTH_TOKEN=' "$ENV_FILE"; then
  if [ -f "$SHOCKTALK_ENV" ] && grep -q '^CLAUDE_CODE_OAUTH_TOKEN=' "$SHOCKTALK_ENV"; then
    grep '^CLAUDE_CODE_OAUTH_TOKEN=' "$SHOCKTALK_ENV" | tail -1 >> "$ENV_FILE"
    echo "Using the ShockTalk runner's Claude Code sign-in."
  else
    echo "No Claude Code token yet: run claude setup-token, then: pbpaste | bash $HERE/set-claude-token.sh"
  fi
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>/usr/bin/python3</string><string>$HERE/runner.py</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>StandardOutPath</key><string>$LOGS/runner.log</string>
  <key>StandardErrorPath</key><string>$LOGS/runner.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Runner installed and started ($LABEL). Log: $LOGS/runner.log"
