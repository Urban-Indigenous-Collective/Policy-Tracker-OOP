"""The host watchdog restarts a web service that stops answering, and only then."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "web_watchdog.sh"

FAKE_DOCKER = """#!/bin/bash
case "$1" in
  inspect) cat "$FAKE/health" ;;
  restart) echo "restart $2" >>"$FAKE/restarts" ;;
  exec) echo "${@: -1}" >>"$FAKE/slack" ;;
esac
"""

# "$FAKE/mode": ok, silent, or an HTTP status.
FAKE_CURL = """#!/bin/bash
mode="$(cat "$FAKE/mode")"
case "$mode" in
  silent) echo -n 000; exit 28 ;;
  ok) echo -n 200 ;;
  *) echo -n "$mode" ;;
esac
"""


@pytest.fixture
def watchdog(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)

    def lines(name):
        path = tmp_path / name
        return path.read_text().splitlines() if path.exists() else []

    class Watchdog:
        def check(self, mode, *, health="healthy", times=1):
            (tmp_path / "mode").write_text(mode)
            (tmp_path / "health").write_text(health)
            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "FAKE": str(tmp_path),
                "WATCHDOG_STATE_DIR": str(tmp_path / "state"),
            }
            for _ in range(times):
                subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True)

        restarts = property(lambda self: lines("restarts"))
        slack = property(lambda self: lines("slack"))

    return Watchdog()


def test_healthy_service_is_left_alone(watchdog):
    watchdog.check("ok", times=5)
    assert watchdog.restarts == [] and watchdog.slack == []


def test_brief_silence_does_not_restart(watchdog):
    watchdog.check("silent", times=2)
    watchdog.check("ok")
    watchdog.check("silent", times=2)
    assert watchdog.restarts == []


def test_hung_service_is_restarted_and_reported(watchdog):
    watchdog.check("silent", health="unhealthy", times=3)
    assert watchdog.restarts == ["restart policy-tracker-web-1"]
    assert "Restarted the web service" in watchdog.slack[0]
    watchdog.check("ok")
    watchdog.check("ok")
    assert len(watchdog.slack) == 2 and "answering again" in watchdog.slack[1]


def test_restart_that_does_not_help_asks_for_a_person_once(watchdog):
    watchdog.check("silent", times=12)
    assert len(watchdog.restarts) == 1
    assert len(watchdog.slack) == 2 and "needs a person" in watchdog.slack[1]


def test_error_replies_are_reported_without_restarting(watchdog):
    watchdog.check("503", times=6)
    assert watchdog.restarts == []
    assert len(watchdog.slack) == 1 and "returning errors" in watchdog.slack[0]


def test_starting_container_is_not_counted(watchdog):
    watchdog.check("silent", health="starting", times=6)
    assert watchdog.restarts == []
