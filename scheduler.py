#!/usr/bin/env python3
"""Nightly scheduler for MMIP discovery and approval sync."""

import logging
import os
import signal
import sys
import time

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from dotenv import load_dotenv

from approval_sync import ApprovalSync
from discovery.pipeline import DiscoveryPipeline
from indigenous_database import IndigenousDatabase
from main_application import MainApplication
from slack_client import SlackNotifier

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

_main_app: MainApplication | None = None


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in ("1", "true", "yes")


def get_main_app() -> MainApplication:
    global _main_app
    if _main_app is None:
        legiscan_key = os.getenv("LEGISCAN_KEY")
        if not legiscan_key:
            raise ValueError("LEGISCAN_KEY must be set for scheduler")
        logger.info("Initializing MainApplication...")
        _main_app = MainApplication(legiscan_key)
    return _main_app


def run_discovery_job():
    logger.info("Starting scheduled discovery run")
    slack = SlackNotifier()
    try:
        app = get_main_app()
        pipeline = DiscoveryPipeline(main_app=app)
        stats = pipeline.run()
        logger.info(
            "Discovery run finished: analyzed=%d rejected=%d skipped=%d errors=%d legiscan_limited=%s",
            stats.analyzed,
            stats.rejected,
            stats.skipped,
            stats.errors,
            stats.legiscan_limited,
        )
        if stats.airtable_rate_limited:
            logger.warning("Discovery stopped early on Airtable rate/billing limit: %s", stats.airtable_limit_reason)
    except Exception as exc:
        from discovery.legiscan_quota import is_legiscan_limit_error

        if is_legiscan_limit_error(exc):
            logger.warning("Discovery hit LegiScan quota limit: %s", exc)
            slack.notify_error(
                f"LegiScan API limit reached during discovery; "
                f"non-LegiScan sources may still run. {exc}"
            )
            return
        logger.exception("Discovery job failed: %s", exc)
        slack.notify_error(str(exc))
        raise


def run_status_refresh_job():
    logger.info("Starting scheduled status refresh run")
    slack = SlackNotifier()
    try:
        from discovery.status_refresh import build_pipeline

        pipeline = build_pipeline(dry_run=False)
        stats = pipeline.run()
        logger.info(
            "Status refresh finished: checked=%d updated=%d unchanged=%d "
            "skipped_unchanged_hash=%d getbills_fetched=%d "
            "skipped_non_legiscan=%d resolve_failed=%d getbill_failed=%d "
            "identity_mismatch=%d errors=%d",
            stats.checked,
            stats.updated,
            stats.unchanged,
            stats.skipped_unchanged_hash,
            stats.getbills_fetched,
            stats.skipped_non_legiscan,
            stats.resolve_failed,
            stats.getbill_failed,
            stats.identity_mismatch,
            stats.errors,
        )
        if getattr(stats, "airtable_rate_limited", False):
            logger.warning("Status refresh stopped early on Airtable rate/billing limit; next run resumes")
    except Exception as exc:
        from airtable_client import is_airtable_rate_limit_error

        if is_airtable_rate_limit_error(exc):
            logger.warning("Status refresh hit Airtable rate/billing limit: %s", exc)
            return
        logger.exception("Status refresh job failed: %s", exc)
        slack.notify_error(f"Status refresh failed: {exc}")
        raise


def run_slack_summary_job():
    """Post deferred overnight Slack digest and fan out subscriber emails."""
    from discovery.slack_report import merge_llm_health_report, send_deferred_report
    from llm.alerts import check_and_alert_llm

    logger.info("Starting scheduled Slack summary")
    # Re-check at 7:30 so a dead LLM still surfaces even if overnight crawl looked quiet.
    try:
        morning = check_and_alert_llm(
            when="morning Slack summary",
            # Nightly already Slack'd on failure; morning banner comes from the report.
            send_slack_alert=False,
        )
        merge_llm_health_report(morning.to_dict())
    except Exception:
        logger.exception("Morning LLM health check failed; continuing Slack summary")

    try:
        sent = send_deferred_report()
        if sent:
            logger.info("Deferred Slack summary sent")
        else:
            logger.info("No deferred Slack summary to send")
    except Exception as exc:
        logger.exception("Slack summary job failed: %s", exc)
        SlackNotifier().notify_error(f"Slack summary failed: {exc}")
        raise

    # Digests are independent of Slack quiet/empty rules — always attempt.
    try:
        from subscriptions.digest import send_morning_digests

        digest_stats = send_morning_digests()
        logger.info("Morning subscriber digests: %s", digest_stats)
    except Exception as exc:
        logger.exception("Morning subscriber digests failed: %s", exc)
        SlackNotifier().notify_error(f"Subscriber digests failed: {exc}")
        # Do not re-raise: Slack already posted; digest failure shouldn't retry Slack.


def run_monthly_digest_job():
    """Fan out last month's tracker-wide digest to monthly subscribers."""
    logger.info("Starting scheduled monthly digest")
    try:
        from subscriptions.monthly_digest import send_monthly_digests

        stats = send_monthly_digests()
        logger.info("Monthly digests: %s", stats)
    except Exception as exc:
        logger.exception("Monthly digest job failed: %s", exc)
        SlackNotifier().notify_error(f"Monthly digests failed: {exc}")
        raise


def run_validation_refresh_job():
    from scripts.refresh_pending_validation_warnings import run_validation_refresh

    apply_eval_expl_fixes = _env_flag("VALIDATION_REFRESH_APPLY_EVAL_EXPL_FIXES", "false")
    logger.info(
        "Starting scheduled validation refresh (apply_eval_expl_fixes=%s)",
        apply_eval_expl_fixes,
    )
    slack = SlackNotifier()
    try:
        stats = run_validation_refresh(
            apply=True,
            apply_eval_expl_fixes=apply_eval_expl_fixes,
        )
        logger.info(
            "Validation refresh finished: processed=%d cleared=%d reduced=%d "
            "unchanged=%d failed=%d",
            stats.processed,
            stats.cleared,
            stats.reduced,
            stats.unchanged,
            stats.failed,
        )
        if getattr(stats, "airtable_rate_limited", False):
            logger.warning("Validation refresh stopped early on Airtable rate/billing limit")
    except Exception as exc:
        from airtable_client import is_airtable_rate_limit_error

        if is_airtable_rate_limit_error(exc):
            logger.warning("Validation refresh hit Airtable rate/billing limit: %s", exc)
            return
        logger.exception("Validation refresh job failed: %s", exc)
        slack.notify_error(f"Validation refresh failed: {exc}")
        raise


def run_approval_sync_job():
    logger.info("Starting scheduled approval sync")
    try:
        sync = ApprovalSync()
        stats = sync.run()
        logger.info("Approval sync finished: %s", stats)
    except Exception as exc:
        from airtable_client import is_airtable_rate_limit_error

        if is_airtable_rate_limit_error(exc):
            logger.warning("Approval sync hit Airtable rate limit; next interval will retry: %s", exc)
            return
        logger.exception("Approval sync job failed: %s", exc)
        SlackNotifier().notify_error(f"Approval sync failed: {exc}")


def run_indigenous_roster_refresh_job():
    logger.info("Starting scheduled indigenous roster refresh")
    slack = SlackNotifier()
    try:
        db = IndigenousDatabase()
        db.ensure_loaded()
        stats = db.refresh()
        from scripts.enrich_indigenous_ethnicity import run_post_refresh_enrichment

        enrich_stats = run_post_refresh_enrichment(db_path=db.db_path)
        if enrich_stats.get("skipped"):
            logger.info(
                "Post-refresh ethnicity enrichment skipped (%s)",
                enrich_stats.get("reason"),
            )
        else:
            logger.info(
                "Post-refresh ethnicity enrichment: targets=%s accepted=%s applied=%s",
                enrich_stats.get("targets"),
                enrich_stats.get("accepted"),
                enrich_stats.get("applied"),
            )
        app = get_main_app()
        if app.indigenous_db.reload_if_stale():
            logger.info("Reloaded in-memory indigenous roster after refresh")
        logger.info(
            "Indigenous roster refresh finished: count=%d built_at=%s backup=%s",
            stats["count"],
            stats["built_at"],
            stats.get("backup_path"),
        )
    except Exception as exc:
        logger.exception("Indigenous roster refresh failed: %s", exc)
        slack.notify_error(f"Indigenous roster refresh failed: {exc}")


def run_airtable_webhook_refresh_job():
    logger.info("Refreshing Airtable review-status webhooks")
    try:
        from discovery.airtable_webhook import refresh_registered_webhooks

        stats = refresh_registered_webhooks()
        logger.info("Airtable webhook refresh finished: %s", stats)
    except Exception as exc:
        from airtable_client import is_airtable_rate_limit_error

        if is_airtable_rate_limit_error(exc):
            logger.warning("Airtable webhook refresh hit rate/billing limit: %s", exc)
            return
        logger.exception("Airtable webhook refresh failed: %s", exc)
        SlackNotifier().notify_error(f"Airtable webhook refresh failed: {exc}")


def run_llm_health_check(*, when: str = "nightly probe") -> None:
    """Probe the configured LLM; Slack + email if down; record on deferred report."""
    from discovery.slack_report import merge_llm_health_report
    from llm.alerts import check_and_alert_llm

    result = check_and_alert_llm(when=when)
    merge_llm_health_report(result.to_dict())


def wait_for_planned_llm_maintenance(max_wait_minutes: int | None = None, poll_seconds: int = 60) -> int:
    """Hold the nightly while the LLM is deliberately offline (the overnight eval's Gemma pass).

    The planned-maintenance marker expires on its own, and the wait is capped, so a stuck
    job can delay the nightly but never block it for good. Returns seconds waited.
    """
    from llm.maintenance import active_maintenance, describe

    if max_wait_minutes is None:
        max_wait_minutes = int(os.getenv("NIGHTLY_MAX_MAINTENANCE_WAIT_MIN", "240"))
    limit = max_wait_minutes * 60
    waited = 0
    announced = False
    while True:
        maintenance = active_maintenance()
        if not maintenance:
            break
        if waited >= limit:
            logger.warning("Planned LLM maintenance still active after %d min; starting the nightly anyway", max_wait_minutes)
            break
        if not announced:
            announced = True
            logger.info("Nightly pipeline deferred: %s", describe(maintenance))
            SlackNotifier().notify_info(
                f":hourglass_flowing_sand: Tonight's nightly run is waiting for the LLM to come back ({describe(maintenance)}). It starts automatically as soon as it does."
            )
        time.sleep(poll_seconds)
        waited += poll_seconds
    if announced:
        logger.info("Planned maintenance over after %d s; starting the nightly", waited)
        SlackNotifier().notify_info(":arrow_forward: The LLM is back, so the nightly run is starting now.")
    return waited


def run_nightly_pipeline():
    """Run discovery, status refresh, and validation refresh sequentially.

    Failure policy:
    - Discovery hard-failure aborts the pipeline (no later steps run).
    - Status refresh or validation refresh failures are logged and notified,
      but the pipeline continues with the next enabled step.
    """
    try:
        wait_for_planned_llm_maintenance()
    except Exception:
        logger.exception("Waiting for planned LLM maintenance failed; continuing nightly")
    logger.info("Starting nightly pipeline")
    try:
        run_llm_health_check(when="nightly pipeline start")
    except Exception:
        logger.exception("LLM health check failed unexpectedly; continuing nightly")
    step = 0
    total_steps = 3
    try:
        if _env_flag("DISCOVERY_ENABLED", "true"):
            step += 1
            logger.info("Nightly pipeline step %d/%d: discovery — starting", step, total_steps)
            try:
                run_discovery_job()
            except Exception:
                logger.error("Nightly pipeline aborted after discovery failure")
                return
            logger.info("Nightly pipeline step %d/%d: discovery — complete", step, total_steps)
        else:
            logger.info("Nightly pipeline step 1/%d: discovery — skipped (DISCOVERY_ENABLED=false)", total_steps)

        if _env_flag("STATUS_REFRESH_ENABLED", "true"):
            step += 1
            logger.info("Nightly pipeline step %d/%d: status refresh — starting", step, total_steps)
            try:
                run_status_refresh_job()
            except Exception:
                logger.exception(
                    "Nightly pipeline: status refresh failed; continuing to next step"
                )
            else:
                logger.info(
                    "Nightly pipeline step %d/%d: status refresh — complete",
                    step,
                    total_steps,
                )
        else:
            logger.info(
                "Nightly pipeline: status refresh — skipped (STATUS_REFRESH_ENABLED=false)"
            )

        if _env_flag("VALIDATION_REFRESH_ENABLED", "false"):
            step += 1
            logger.info(
                "Nightly pipeline step %d/%d: validation refresh — starting",
                step,
                total_steps,
            )
            try:
                run_validation_refresh_job()
            except Exception:
                logger.warning("Nightly pipeline: validation refresh failed")
            else:
                logger.info(
                    "Nightly pipeline step %d/%d: validation refresh — complete",
                    step,
                    total_steps,
                )
        else:
            logger.info(
                "Nightly pipeline: validation refresh — skipped "
                "(set VALIDATION_REFRESH_ENABLED=true to enable)"
            )
    finally:
        logger.info("Nightly pipeline: approval sync catch-up + webhook refresh")
        try:
            run_approval_sync_job()
        except Exception:
            logger.exception("Nightly pipeline: approval sync catch-up failed")
        try:
            run_airtable_webhook_refresh_job()
        except Exception:
            logger.exception("Nightly pipeline: Airtable webhook refresh failed")
        logger.info("Nightly pipeline finished")


def run_review_db_backup_job():
    """Nightly online snapshot of the review panel's SQLite database (people, sessions,
    locks, rule-change proposals, pending pushback). Kept in the review_data volume; copy
    them off the host with deploy/backup_review_db.sh."""
    try:
        from pathlib import Path

        from review import config as review_config
        from review.db import backup

        db = review_config.db_path()
        if not db.exists():
            logger.info("Review DB backup: no database at %s yet; skipping", db)
            return
        dest_dir = Path(os.getenv("REVIEW_DB_BACKUP_DIR") or (db.parent / "backups"))
        dest = backup(dest_dir)
        logger.info("Review DB backup written: %s", dest)
    except Exception:
        logger.exception("Review DB backup failed")


def _add_cron_job(scheduler, job_id, func, cron_expr, tz):
    parts = cron_expr.split()
    if len(parts) != 5:
        raise ValueError(f"Invalid cron (expected 5 fields): {cron_expr}")
    minute, hour, day, month, day_of_week = parts
    scheduler.add_job(
        func,
        CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week,
            timezone=tz,
        ),
        id=job_id,
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )


def main():
    load_dotenv()

    pipeline_cron = os.getenv("NIGHTLY_PIPELINE_CRON") or os.getenv(
        "DISCOVERY_CRON", "0 2 * * *"
    )
    slack_summary_cron = os.getenv("SLACK_SUMMARY_CRON", "30 7 * * *")
    # Default: 1st of each month at 08:00 (after morning digests on that day).
    monthly_digest_cron = os.getenv("MONTHLY_DIGEST_CRON", "0 8 1 * *")
    tz = os.getenv("DISCOVERY_TZ", "America/New_York")
    sync_interval = int(os.getenv("APPROVAL_SYNC_INTERVAL_MIN", "0"))

    discovery_enabled = _env_flag("DISCOVERY_ENABLED", "true")
    status_refresh_enabled = _env_flag("STATUS_REFRESH_ENABLED", "true")
    validation_refresh_enabled = _env_flag("VALIDATION_REFRESH_ENABLED", "false")
    slack_summary_enabled = _env_flag("SLACK_DEFER_DISCOVERY", "true")
    monthly_digest_enabled = _env_flag("MONTHLY_DIGEST_ENABLED", "true")

    scheduler = BlockingScheduler(timezone=tz)

    _add_cron_job(scheduler, "nightly_pipeline", run_nightly_pipeline, pipeline_cron, tz)

    if slack_summary_enabled:
        _add_cron_job(
            scheduler,
            "slack_summary",
            run_slack_summary_job,
            slack_summary_cron,
            tz,
        )

    if monthly_digest_enabled:
        _add_cron_job(
            scheduler,
            "monthly_digest",
            run_monthly_digest_job,
            monthly_digest_cron,
            tz,
        )

    if sync_interval > 0:
        scheduler.add_job(
            run_approval_sync_job,
            IntervalTrigger(minutes=sync_interval),
            id="approval_sync",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

    if _env_flag("REVIEW_DB_BACKUP_ENABLED", "true"):
        _add_cron_job(
            scheduler,
            "review_db_backup",
            run_review_db_backup_job,
            os.getenv("REVIEW_DB_BACKUP_CRON", "15 3 * * *"),
            tz,
        )

    if _env_flag("INDIGENOUS_DB_REFRESH_ENABLED", "false"):
        indigenous_cron = os.getenv("INDIGENOUS_DB_REFRESH_CRON", "0 1 * * 0")
        _add_cron_job(
            scheduler,
            "indigenous_roster_refresh",
            run_indigenous_roster_refresh_job,
            indigenous_cron,
            tz,
        )

    def shutdown(signum, frame):
        logger.info("Shutdown signal received, stopping scheduler")
        scheduler.shutdown(wait=False)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    logger.info(
        "Scheduler started: nightly_pipeline cron=%s tz=%s approval_sync=%s "
        "slack_summary=%s monthly_digest=%s steps: discovery=%s status_refresh=%s "
        "validation_refresh=%s indigenous_roster_refresh=%s",
        pipeline_cron,
        tz,
        f"{sync_interval}m interval" if sync_interval > 0 else "webhook + nightly catch-up",
        f"enabled cron={slack_summary_cron}" if slack_summary_enabled else "disabled",
        f"enabled cron={monthly_digest_cron}" if monthly_digest_enabled else "disabled",
        "enabled" if discovery_enabled else "disabled",
        "enabled" if status_refresh_enabled else "disabled",
        "enabled" if validation_refresh_enabled else "disabled",
        "enabled" if _env_flag("INDIGENOUS_DB_REFRESH_ENABLED", "false") else "disabled",
    )
    scheduler.start()


if __name__ == "__main__":
    main()
