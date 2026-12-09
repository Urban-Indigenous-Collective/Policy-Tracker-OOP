#!/usr/bin/env python3
"""MMIP review panel: answer pushback with Claude Code on Austin's Mac.

Kept alive by launchd (see install.sh). Every few seconds it asks the review server whether a
pushback job is waiting for Claude (one small request, no Claude usage). When one is, it runs
Claude Code headless (`claude -p`) with the job's prompt, no tools and a fixed JSON reply
shape, and posts the answer back. If Claude fails, it reports the error and the server hands the
job to UIC's Qwen. If this Mac is asleep or off, the server notices the runner stopped checking
in and uses Qwen on its own.

Settings come from ~/.config/mmip-review-runner/env (chmod 600):
  REVIEW_RUNNER_TOKEN       shared secret, the same value as on the server
  REVIEW_API_URL            default https://policy.urbanindigenouscollective.org/api/review
  CLAUDE_CODE_OAUTH_TOKEN   long-lived Claude Code sign-in (claude setup-token)
Standard library only, so it runs on the Mac's own python3.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path.home() / ".config" / "mmip-review-runner" / "env"
WORK_DIR = Path.home() / "Library" / "Application Support" / "mmip-review-runner" / "work"
CLAUDE_TIMEOUT = 300  # seconds; the server gives a job to Qwen after REVIEW_CLAUDE_JOB_TIMEOUT_SECONDS


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%dT%H:%M:%S"), msg, flush=True)


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def http(method: str, url: str, token: str, body: dict | None = None) -> tuple[int, dict | None]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Review-Request": "1",
            "Content-Type": "application/json",
            "User-Agent": "mmip-review-runner",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        return exc.code, None


def run_claude(claude: str, work: dict) -> tuple[str | None, str | None]:
    """(raw JSON reply, None) or (None, error)."""
    cmd = [
        claude, "-p",
        "--model", work["model"],
        "--effort", work["effort"],
        "--system-prompt", work["system"],
        "--tools", "",
        "--json-schema", json.dumps(work["schema"]),
        "--output-format", "json",
        "--no-session-persistence",
        "--strict-mcp-config",
    ]
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    try:
        # The prompt goes in on stdin; the empty working folder keeps project files out of it.
        proc = subprocess.run(cmd, input=work["prompt"], capture_output=True, text=True, timeout=CLAUDE_TIMEOUT, cwd=WORK_DIR)
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except OSError as exc:
        return None, f"couldn't start claude: {exc}"
    try:
        out = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        out = {}
    if proc.returncode != 0 or out.get("is_error"):
        detail = str(out.get("result") or proc.stderr or proc.stdout).strip()[-300:]
        return None, f"exit {proc.returncode}: {detail}"
    structured = out.get("structured_output")
    if structured:
        return json.dumps(structured), None
    text = str(out.get("result") or "").strip()
    return (text, None) if text else (None, "empty reply")


def main() -> int:
    load_env()
    token = os.environ.get("REVIEW_RUNNER_TOKEN", "").strip()
    if not token:
        log("REVIEW_RUNNER_TOKEN missing; see deploy/review-claude-runner/install.sh")
        time.sleep(300)
        return 1
    api = os.environ.get("REVIEW_API_URL", "https://policy.urbanindigenouscollective.org/api/review").rstrip("/")
    claude = os.environ.get("CLAUDE_BIN") or shutil.which("claude") or "/opt/homebrew/bin/claude"
    poll = float(os.environ.get("REVIEW_RUNNER_POLL_SECONDS", "4"))
    log(f"checking {api} every {poll:g}s with {claude}")
    while True:
        try:
            status, work = http("GET", f"{api}/runner/next", token)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log(f"server unreachable: {exc}")
            time.sleep(30)
            continue
        if status == 204 or not work:
            if status not in (200, 204):
                log(f"server said {status}")
                time.sleep(30)
                continue
            time.sleep(poll)
            continue
        started = time.time()
        raw, error = run_claude(claude, work)
        body = {"raw": raw} if raw else {"error": error}
        try:
            status, _ = http("POST", f"{api}/runner/jobs/{work['jobId']}", token, body)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            status = f"unreachable ({exc})"
        outcome = "answered" if raw else f"failed ({error})"
        log(f"job {work['jobId']}: {outcome} in {time.time() - started:.0f}s; server {status}")


if __name__ == "__main__":
    sys.exit(main())
