#!/bin/bash
# Run once on the server (as root, inside WSL) after the code is deployed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
install -m 644 "$here/policy-web-watchdog.service" "$here/policy-web-watchdog.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now policy-web-watchdog.timer
systemctl list-timers policy-web-watchdog.timer --no-pager
