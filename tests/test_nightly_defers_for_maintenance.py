"""The nightly waits while the LLM is in planned maintenance (the overnight Gemma pass)."""

from unittest.mock import MagicMock

import scheduler
from llm import maintenance


def _patch(monkeypatch, states):
    calls = iter(states)
    monkeypatch.setattr(maintenance, "active_maintenance", lambda *a, **k: next(calls))
    sleeps = []
    monkeypatch.setattr(scheduler.time, "sleep", lambda s: sleeps.append(s))
    slack = MagicMock()
    monkeypatch.setattr(scheduler, "SlackNotifier", lambda *a, **k: slack)
    return sleeps, slack


ACTIVE = {"reason": "the overnight eval is running its Gemma check", "until": "2026-12-02T09:00:00+00:00", "started_at": ""}


def test_no_marker_means_no_wait(monkeypatch):
    sleeps, slack = _patch(monkeypatch, [None])
    assert scheduler.wait_for_planned_llm_maintenance() == 0
    assert sleeps == [] and slack.notify_info.call_count == 0


def test_nightly_waits_until_the_marker_clears_and_says_so(monkeypatch):
    sleeps, slack = _patch(monkeypatch, [ACTIVE, ACTIVE, ACTIVE, None])
    assert scheduler.wait_for_planned_llm_maintenance(poll_seconds=60) == 180
    assert sleeps == [60, 60, 60]
    texts = [c.args[0] for c in slack.notify_info.call_args_list]
    assert "waiting for the LLM" in texts[0] and "starting now" in texts[1]


def test_a_stuck_marker_cannot_block_the_nightly_for_good(monkeypatch):
    sleeps, slack = _patch(monkeypatch, [ACTIVE] * 50)
    waited = scheduler.wait_for_planned_llm_maintenance(max_wait_minutes=3, poll_seconds=60)
    assert waited == 180 and len(sleeps) == 3
