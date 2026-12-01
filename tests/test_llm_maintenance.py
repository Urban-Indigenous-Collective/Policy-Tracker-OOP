"""Planned LLM downtime (overnight eval Qwen->Gemma swap) must not read as an outage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import llm.alerts as alerts
from llm import maintenance
from llm.health import LlmHealthResult


def _down():
    return LlmHealthResult(ok=False, base_url="http://x:8080/v1", model="qwen", error="Connection error.")


def test_marker_active_until_expiry(tmp_path):
    path = tmp_path / "llm_maintenance.json"
    assert maintenance.active_maintenance(path=path) is None
    maintenance.start_maintenance("Gemma eval", datetime.now(timezone.utc) + timedelta(hours=1), path=path)
    active = maintenance.active_maintenance(path=path)
    assert active["reason"] == "Gemma eval"
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    assert maintenance.active_maintenance(now=later, path=path) is None
    maintenance.end_maintenance(path=path)
    assert maintenance.active_maintenance(path=path) is None


def test_malformed_marker_is_ignored(tmp_path):
    path = tmp_path / "llm_maintenance.json"
    path.write_text("{not json")
    assert maintenance.active_maintenance(path=path) is None


def test_planned_downtime_sends_no_alerts(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCOVERY_DB_PATH", str(tmp_path / "discovery.db"))
    maintenance.start_maintenance("Gemma eval", datetime.now(timezone.utc) + timedelta(hours=1))
    monkeypatch.setattr(alerts, "probe_llm", _down)
    slack, email = MagicMock(), MagicMock()
    monkeypatch.setattr(alerts, "notify_llm_down_slack", slack)
    monkeypatch.setattr(alerts, "notify_llm_down_email", email)

    result = alerts.check_and_alert_llm(when="morning Slack summary")

    assert result.ok is False
    assert result.planned_maintenance["reason"] == "Gemma eval"
    assert result.when == "morning Slack summary"
    slack.assert_not_called()
    email.assert_not_called()


def test_real_outage_still_alerts(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCOVERY_DB_PATH", str(tmp_path / "discovery.db"))
    monkeypatch.setattr(alerts, "probe_llm", _down)
    slack, email = MagicMock(), MagicMock()
    monkeypatch.setattr(alerts, "notify_llm_down_slack", slack)
    monkeypatch.setattr(alerts, "notify_llm_down_email", email)

    result = alerts.check_and_alert_llm(when="nightly probe")

    assert result.planned_maintenance == {}
    slack.assert_called_once()
    email.assert_called_once()


def _report(monkeypatch, tmp_path, llm_health):
    import discovery.slack_report as sr

    import json

    monkeypatch.setenv("DISCOVERY_DB_PATH", str(tmp_path / "discovery.db"))
    monkeypatch.setattr(sr, "ensure_legiscan_quota_in_report", lambda report: report)
    sr.merge_llm_health_report(llm_health, run_at="2026-12-01T07:00:00+00:00")
    report = sr.load_deferred_report()
    report.update(discovered=410, skipped=409, rejected=1)
    sr.report_path().write_text(json.dumps(report))
    notifier = MagicMock()
    notifier.notify_llm_health.return_value = True
    notifier.notify_run_complete.return_value = True
    notifier.notify_status_refresh_complete.return_value = True
    sr.send_deferred_report(slack=notifier)
    return notifier


def test_report_shows_planned_note_not_down_banner(monkeypatch, tmp_path):
    planned = {"reason": "the overnight eval is running its Gemma check (82 records)",
               "until": "2026-12-01T15:30:00+00:00", "started_at": ""}
    notifier = _report(monkeypatch, tmp_path, {**_down().to_dict(), "when": "morning Slack summary",
                                               "planned_maintenance": planned})
    notifier.notify_llm_health.assert_not_called()
    kwargs = notifier.notify_run_complete.call_args.kwargs
    assert kwargs["llm_ok"] is None
    assert "planned maintenance" in kwargs["llm_note"]
    assert "Gemma check" in kwargs["llm_note"]


def test_report_names_the_check_that_failed(monkeypatch, tmp_path):
    notifier = _report(monkeypatch, tmp_path, {**_down().to_dict(), "when": "morning Slack summary"})
    notifier.notify_llm_health.assert_called_once()
    assert "morning Slack summary" in notifier.notify_run_complete.call_args.kwargs["llm_note"]


def test_run_complete_uses_note_line():
    from slack_client import SlackNotifier

    n = SlackNotifier(webhook_url="https://hooks.example/x")
    n._post = MagicMock(return_value=True)
    n.notify_run_complete(discovered=1, llm_ok=None, llm_note="LLM offline for planned maintenance: x", always_notify=True)
    text = n._post.call_args.args[0]["text"]
    assert "planned maintenance" in text
    assert "DOWN" not in text
