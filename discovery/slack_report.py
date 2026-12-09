"""Persist discovery run results for deferred morning Slack delivery."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from discovery.legiscan_quota import merge_legiscan_quota, legiscan_quota_payload, ensure_legiscan_quota_in_report
from discovery.models import utc_now_iso
from slack_client import SlackNotifier

logger = logging.getLogger(__name__)


def report_path() -> Path:
    db_path = Path(os.getenv("DISCOVERY_DB_PATH", "data/discovery.db"))
    return db_path.parent / "pending_slack_report.json"


def should_defer_slack() -> bool:
    if os.getenv("SLACK_BACKFILL_SUMMARY", "false").lower() in ("1", "true", "yes"):
        return False
    return os.getenv("SLACK_DEFER_DISCOVERY", "true").lower() in ("1", "true", "yes")


def discovery_slack_always() -> bool:
    """When true, post a Slack summary even when the run found nothing."""
    return os.getenv("DISCOVERY_SLACK_ALWAYS", "true").lower() in ("1", "true", "yes")


def save_deferred_report(stats, run_at: str | None = None) -> None:
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_deferred_report() or {}
    legiscan_quota = dict(existing.get("legiscan_quota") or {})
    if getattr(stats, "legiscan_limited", False):
        legiscan_quota = merge_legiscan_quota(
            legiscan_quota,
            legiscan_quota_payload(
                reason=getattr(stats, "legiscan_limit_reason", ""),
                discovery_limited=True,
            ),
        )
    payload = {
        "run_at": run_at or stats.run_started_at or utc_now_iso(),
        "run_started_at": stats.run_started_at or existing.get("run_started_at") or "",
        "run_finished_at": stats.run_finished_at or existing.get("run_finished_at") or "",
        "discovered": stats.discovered,
        "analyzed": stats.analyzed,
        "rejected": stats.rejected,
        "skipped": stats.skipped,
        "errors": stats.errors,
        "llm_errors": int(getattr(stats, "llm_errors", 0) or 0),
        "slack_items": stats.slack_items,
        "by_state": stats.by_state,
        "sources_attempted": stats.sources_attempted or existing.get("sources_attempted") or {},
        "sources_crawled": stats.sources_crawled or existing.get("sources_crawled") or {},
        "status_items": existing.get("status_items") or [],
        "identity_mismatch_items": existing.get("identity_mismatch_items") or [],
        "status_refresh": existing.get("status_refresh") or {},
        "legiscan_quota": legiscan_quota,
        "llm_health": existing.get("llm_health") or {},
        "airtable_rate_limited": bool(getattr(stats, "airtable_rate_limited", False)),
        "airtable_limit_reason": getattr(stats, "airtable_limit_reason", ""),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    logger.info("Deferred Slack report saved to %s", path)


def merge_status_refresh_report(
    status_items: list[dict[str, Any]],
    refresh_stats: dict[str, Any],
    run_at: str | None = None,
    identity_mismatch_items: list[dict[str, Any]] | None = None,
    legiscan_quota: dict[str, Any] | None = None,
) -> None:
    """Append status refresh results to the overnight deferred Slack report."""
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    report = load_deferred_report() or {}
    # One status refresh run produces the full list; do not accumulate across merges
    # (pytest or retries used to append the same fixture rows dozens of times).
    report["status_items"] = list(status_items)
    report["identity_mismatch_items"] = list(identity_mismatch_items or [])
    report["status_refresh"] = refresh_stats
    if legiscan_quota:
        report["legiscan_quota"] = merge_legiscan_quota(
            report.get("legiscan_quota"), legiscan_quota
        )
    elif int(refresh_stats.get("getbill_failed", 0)) > 0:
        report = ensure_legiscan_quota_in_report(report)
    report.setdefault("run_at", run_at or utc_now_iso())
    report.setdefault("discovered", 0)
    report.setdefault("analyzed", 0)
    report.setdefault("rejected", 0)
    report.setdefault("skipped", 0)
    report.setdefault("errors", 0)
    report.setdefault("llm_errors", 0)
    report.setdefault("slack_items", [])
    report.setdefault("by_state", {})
    report.setdefault("llm_health", {})
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info(
        "Merged %d status refresh item(s) and %d identity mismatch item(s) "
        "into deferred Slack report at %s",
        len(status_items),
        len(identity_mismatch_items or []),
        path,
    )


def merge_llm_health_report(health: dict[str, Any], *, run_at: str | None = None) -> None:
    """Attach LLM probe results to the overnight deferred Slack report."""
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    report = load_deferred_report() or {}
    report["llm_health"] = dict(health or {})
    report.setdefault("run_at", run_at or utc_now_iso())
    report.setdefault("discovered", 0)
    report.setdefault("analyzed", 0)
    report.setdefault("rejected", 0)
    report.setdefault("skipped", 0)
    report.setdefault("errors", 0)
    report.setdefault("llm_errors", 0)
    report.setdefault("slack_items", [])
    report.setdefault("by_state", {})
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info(
        "Merged LLM health ok=%s into deferred Slack report at %s",
        health.get("ok"),
        path,
    )


def load_deferred_report() -> dict[str, Any] | None:
    path = report_path()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read deferred Slack report: %s", exc)
        return None


def clear_deferred_report() -> None:
    path = report_path()
    if path.exists():
        path.unlink()


def archive_deferred_report(report: dict[str, Any]) -> Path | None:
    """Copy the deferred Slack report to data/backups/ before clearing."""
    path = report_path()
    if not path.exists():
        return None
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    run_at = str(report.get("run_at") or utc_now_iso())
    stamp = run_at.replace(":", "").replace("+00:00", "Z").replace("-", "")[:15]
    if not stamp:
        from datetime import datetime, timezone

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = backup_dir / f"pending_slack_report-{stamp}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info("Archived deferred Slack report to %s", out)
    return out


def send_deferred_report(slack: SlackNotifier | None = None) -> bool:
    """Post the overnight discovery digest and clear the pending report."""
    report = load_deferred_report()
    if not report:
        logger.info("No deferred discovery report to send")
        return False

    report = ensure_legiscan_quota_in_report(report)
    notifier = slack or SlackNotifier(backfill_summary=True)
    status_items = report.get("status_items") or []
    identity_items = report.get("identity_mismatch_items") or []
    slack_items = report.get("slack_items") or []
    has_discovery = bool(slack_items) or any(
        int(report.get(key, 0)) > 0
        for key in ("discovered", "analyzed", "rejected", "skipped", "errors")
    )
    send_empty = discovery_slack_always() and not status_items and not identity_items and not slack_items
    status_refresh = report.get("status_refresh") or {}
    has_status_refresh = bool(status_refresh)
    llm_health = report.get("llm_health") or {}
    llm_errors = int(report.get("llm_errors", 0) or 0)
    planned = llm_health.get("planned_maintenance") or {}
    # Planned downtime (overnight eval swap) is a note, not a "model is down" banner.
    llm_down = (llm_health.get("ok") is False and not planned) or llm_errors > 0
    llm_note = ""
    if planned:
        from llm.maintenance import describe

        llm_note = describe(planned)
    elif llm_health.get("ok") is False and llm_health.get("when"):
        llm_note = f"LLM health: DOWN at the {llm_health['when']} check"
    if (
        not status_items
        and not identity_items
        and not slack_items
        and not has_discovery
        and not has_status_refresh
        and not send_empty
        and not llm_down
    ):
        logger.info("Deferred report has nothing to send")
        clear_deferred_report()
        return False

    ok = True
    if llm_down:
        # Morning banner — do not let quiet heartbeats hide a dead model.
        ok = notifier.notify_llm_health(
            ok=False,
            base_url=str(llm_health.get("base_url") or ""),
            model=str(llm_health.get("model") or ""),
            error=str(llm_health.get("error") or ""),
            llm_errors=llm_errors,
            checked_at=str(llm_health.get("checked_at") or ""),
        ) and ok

    quota = report.get("legiscan_quota") or {}
    quota_limited = bool(quota.get("limited"))
    if quota_limited:
        ok = notifier.notify_legiscan_quota_digest(report) and ok

    if status_items:
        ok = notifier.notify_status_changes(status_items) and ok
    if identity_items:
        ok = notifier.notify_identity_mismatches(identity_items) and ok
    if slack_items:
        from discovery.vote_links import attach_votes, load_vote_results

        slack_items = attach_votes(slack_items, load_vote_results())
        ok = notifier.notify_discovery_batch(slack_items) and ok
    from discovery.vote_links import load_vote_results as _votes, wave_summary

    summary = wave_summary(_votes())
    if summary:
        ok = notifier.notify_info(summary) and ok
    if not quota_limited and (has_status_refresh or discovery_slack_always()):
        ok = notifier.notify_status_refresh_complete(
            checked=int(status_refresh.get("checked", 0)),
            updated=int(status_refresh.get("updated", 0)),
            unchanged=int(status_refresh.get("unchanged", 0)),
            skipped_non_legiscan=int(status_refresh.get("skipped_non_legiscan", 0)),
            resolve_failed=int(status_refresh.get("resolve_failed", 0)),
            getbill_failed=int(status_refresh.get("getbill_failed", 0)),
            identity_mismatch=int(status_refresh.get("identity_mismatch", 0)),
            errors=int(status_refresh.get("errors", 0)),
            always_notify=discovery_slack_always(),
        ) and ok
    if not quota_limited and (has_discovery or send_empty or discovery_slack_always() or llm_down):
        ok = notifier.notify_run_complete(
            discovered=int(report.get("discovered", 0)),
            analyzed=int(report.get("analyzed", 0)),
            rejected=int(report.get("rejected", 0)),
            skipped=int(report.get("skipped", 0)),
            errors=int(report.get("errors", 0)),
            llm_errors=llm_errors,
            llm_ok=None if (not llm_health or llm_note) else bool(llm_health.get("ok")),
            llm_note=llm_note,
            by_state=report.get("by_state") or {},
            run_started_at=report.get("run_started_at") or report.get("run_at") or "",
            run_finished_at=report.get("run_finished_at") or "",
            sources_attempted=report.get("sources_attempted") or {},
            sources_crawled=report.get("sources_crawled") or {},
            always_notify=send_empty or discovery_slack_always() or llm_down or bool(planned),
        ) and ok

    if ok:
        archive_deferred_report(report)
        clear_deferred_report()
        logger.info("Deferred discovery Slack report sent (run_at=%s)", report.get("run_at"))
    return ok
