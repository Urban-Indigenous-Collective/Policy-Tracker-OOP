import logging
import os
import random
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}


def state_display_name(state: str) -> str:
    """Map 2-letter codes to full names; leave National and other labels unchanged."""
    raw = (state or "").strip()
    code = raw.upper()
    if len(code) == 2 and code in STATE_NAMES:
        return STATE_NAMES[code]
    return raw

TEMPLATES = [
    "New policy drop from {state_full}!",
    "Hey — looks like {state_full} just introduced something.",
    "{state_full} has a new one for us.",
    "Heads up: {state_full} dropped a new MMIP policy.",
]


def _discovery_slack_always() -> bool:
    return os.getenv("DISCOVERY_SLACK_ALWAYS", "true").lower() in ("1", "true", "yes")


def _format_discovery_source_summary(
    sources_attempted: dict[str, Any] | None,
    sources_crawled: dict[str, Any] | None = None,
) -> str:
    """Human-readable per-channel candidate counts and configured source totals."""
    attempted = sources_attempted or {}
    crawled = sources_crawled or {}
    bits: list[str] = []
    for key in sorted(attempted):
        count = attempted[key]
        source_total = crawled.get(key)
        if source_total is not None:
            bits.append(f"{key}={count} candidates ({source_total} sources crawled)")
        else:
            bits.append(f"{key}={count}")
    return ", ".join(bits)


class SlackNotifier:
    """Post discovery and approval notifications via Slack incoming webhook."""

    def __init__(
        self,
        webhook_url: str | None = None,
        quiet_runs: bool | None = None,
        backfill_summary: bool = False,
    ):
        self.webhook_url = webhook_url or os.getenv("SLACK_WEBHOOK_URL", "")
        quiet = quiet_runs if quiet_runs is not None else os.getenv("SLACK_QUIET_RUNS", "true")
        self.quiet_runs = str(quiet).lower() in ("1", "true", "yes")
        # Backfill / deferred digests should always post summaries.
        if backfill_summary:
            self.quiet_runs = False

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    def _state_full(self, state: str) -> str:
        return state_display_name(state) or "Unknown"

    def _post(self, payload: dict[str, Any]) -> bool:
        if not self.enabled:
            logger.debug("Slack disabled, skipping notification")
            return False
        try:
            response = requests.post(self.webhook_url, json=payload, timeout=15)
            response.raise_for_status()
            return True
        except Exception as exc:
            body = ""
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                body = (exc.response.text or "")[:500]
            logger.exception("Slack post failed: %s %s", exc, body)
            return False

    @staticmethod
    def _chunk_lines(lines: list[str], max_chars: int = 2800) -> list[list[str]]:
        """Split mrkdwn lines so each chunk stays under Slack's section text limit."""
        chunks: list[list[str]] = []
        current: list[str] = []
        size = 0
        for line in lines:
            line_len = len(line) + (1 if current else 0)
            if current and size + line_len > max_chars:
                chunks.append(current)
                current = [line]
                size = len(line)
            else:
                current.append(line)
                size += line_len
        if current:
            chunks.append(current)
        return chunks

    def _build_discovery_blocks(
        self,
        state: str,
        title: str,
        summary: str,
        categories: str,
        confidence: float,
        source_url: str,
        pending_url: str = "",
        portal_url: str = "",
        vote_note: str = "",
    ) -> list[dict]:
        state_full = self._state_full(state)
        headline = random.choice(TEMPLATES).format(state=state, state_full=state_full)
        context = [
            {"type": "mrkdwn", "text": f"*State:* {state_full}"},
            {"type": "mrkdwn", "text": f"*Categories:* {categories or 'N/A'}"},
            {"type": "mrkdwn", "text": f"*Confidence:* {confidence:.0%}"},
        ]
        if vote_note:
            context.append({"type": "mrkdwn", "text": vote_note})
        buttons: list[dict[str, Any]] = []
        # Main button: the record's review wave in the portal; Airtable second (UIC, 2026-12-09).
        if portal_url:
            buttons.append({"type": "button", "style": "primary", "text": {"type": "plain_text", "text": "Review in portal"}, "url": portal_url})
        if pending_url:
            buttons.append({"type": "button", "text": {"type": "plain_text", "text": "Open in Airtable"}, "url": pending_url})
        if source_url:
            buttons.append({"type": "button", "text": {"type": "plain_text", "text": "View Source"}, "url": source_url})
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": headline, "emoji": True}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*\n{summary[:300]}"}},
            {"type": "context", "elements": context},
        ]
        if buttons:
            blocks.append({"type": "actions", "elements": buttons})
        return blocks

    def notify_discovery(
        self,
        state: str,
        title: str,
        summary: str,
        categories: str,
        confidence: float,
        source_url: str,
        pending_url: str = "",
        portal_url: str = "",
        vote_note: str = "",
        **_ignored: Any,
    ) -> bool:
        blocks = self._build_discovery_blocks(
            state, title, summary, categories, confidence, source_url, pending_url, portal_url, vote_note
        )
        return self._post({"blocks": blocks, "text": f"New MMIP policy from {state}: {title}"})

    def notify_discovery_batch(self, items: list[dict[str, Any]]) -> bool:
        if not items:
            if self.quiet_runs and not _discovery_slack_always():
                return False
            return self._post({"text": "Nightly MMIP discovery run complete — no new policies found."})

        if len(items) <= 5:
            ok = True
            for item in items:
                ok = self.notify_discovery(**item) and ok
            return ok

        states = sorted({self._state_full(i.get("state", "")) for i in items})
        summary_text = f"*{len(items)} new MMIP policies* ready for review from: {', '.join(states)}"
        lines = []
        for item in items[:25]:
            links = [f"<{item[k]}|{label}>" for k, label in (("portal_url", "Review in portal"), ("pending_url", "Airtable")) if item.get(k)]
            note = f" — {item['vote_note']}" if item.get("vote_note") else ""
            lines.append(
                f"• *{self._state_full(item.get('state', ''))}*: {item.get('title', 'Untitled')}"
                + (f"  ({' · '.join(links)})" if links else "")
                + note
            )
        if len(items) > 25:
            lines.append(f"_…and {len(items) - 25} more_")

        blocks: list[dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": "New MMIP policy batch", "emoji": True}},
            {"type": "section", "text": {"type": "mrkdwn", "text": summary_text}},
        ]
        blocks += [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(chunk)}} for chunk in self._chunk_lines(lines)]
        from discovery.vote_links import portal_base

        if portal_base():
            blocks.append({"type": "actions", "elements": [{"type": "button", "style": "primary", "text": {"type": "plain_text", "text": "Open the review portal"}, "url": portal_base()}]})
        return self._post({"blocks": blocks, "text": f"{len(items)} new MMIP policies ready for review"})

    def notify_legiscan_quota_digest(self, report: dict[str, Any]) -> bool:
        """Post a human-readable note when LegiScan quota blocks bill monitoring."""
        quota = report.get("legiscan_quota") or {}
        if not quota.get("limited"):
            return False

        resume = quota.get("resume_date_display") or "the 1st of next month"
        paused: list[str] = []
        if quota.get("discovery_limited"):
            paused.append("LegiScan bill search (new state/federal legislation)")
        if quota.get("status_refresh_limited"):
            paused.append("LegiScan status updates for tracked bills")
        if not paused:
            paused.append("LegiScan bill search and status updates")

        active = quota.get("active_sources") or []
        active_lines = "\n".join(f"• {line}" for line in active)

        discovery_bits = []
        if int(report.get("discovered", 0)) or report.get("sources_attempted"):
            sources = report.get("sources_attempted") or {}
            if sources:
                src_text = _format_discovery_source_summary(
                    sources,
                    report.get("sources_crawled"),
                )
                discovery_bits.append(f"Discovery by channel: {src_text}")
            discovery_bits.append(
                f"Candidates found: {int(report.get('discovered', 0))} "
                f"({int(report.get('analyzed', 0))} analyzed)"
            )

        status_refresh = report.get("status_refresh") or {}
        status_bits = []
        if quota.get("status_refresh_limited"):
            status_bits.append("Legislative status refresh paused for this run.")
        elif status_refresh:
            status_bits.append(
                "Status refresh: "
                f"checked={status_refresh.get('checked', 0)}, "
                f"updated={status_refresh.get('updated', 0)}"
            )

        detail_lines = "\n".join(discovery_bits + status_bits)
        detail_section = f"\n\n{detail_lines}" if detail_lines else ""

        text = (
            f"LegiScan API monthly limit reached. "
            f"Legislation updates resume on {resume}.\n\n"
            f"Paused until then:\n"
            + "\n".join(f"• {item}" for item in paused)
            + f"\n\nStill running:\n{active_lines}"
            + detail_section
        )

        blocks: list[dict[str, Any]] = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "LegiScan API limit reached",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Legislation updates resume on {resume}.*\n"
                        "The public LegiScan API quota resets at midnight on the 1st of each month."
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*Paused until then:*\n" + "\n".join(f"• {item}" for item in paused),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*Still running:*\n" + active_lines,
                },
            },
        ]
        if detail_lines:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": detail_lines},
                }
            )
        return self._post(
            {
                "blocks": blocks,
                "text": text,
            }
        )

    def notify_llm_health(
        self,
        *,
        ok: bool,
        base_url: str = "",
        model: str = "",
        error: str = "",
        llm_errors: int = 0,
        checked_at: str = "",
    ) -> bool:
        """Dedicated morning banner when the LLM is down or failing in-run."""
        if ok and llm_errors <= 0:
            return False
        lines = [
            ":rotating_light: *MMIP LLM is down or failing* — new candidate analysis is blocked.",
        ]
        if base_url or model:
            lines.append(f"Endpoint: `{base_url or '?'}` model=`{model or '?'}`")
        if error:
            lines.append(f"Probe error: {error}")
        if llm_errors > 0:
            lines.append(f"In-run LLM failures: {llm_errors}")
        if checked_at:
            lines.append(f"Checked: {checked_at}")
        lines.append(
            "A quiet night (0 analyzed / all skipped) does *not* mean the model is healthy."
        )
        return self._post({"text": "\n".join(lines)})

    def notify_run_complete(
        self,
        analyzed: int = 0,
        rejected: int = 0,
        skipped: int = 0,
        errors: int = 0,
        *,
        discovered: int | None = None,
        llm_errors: int = 0,
        llm_ok: bool | None = None,
        by_state: dict[str, Any] | None = None,
        run_started_at: str = "",
        run_finished_at: str = "",
        sources_attempted: dict[str, Any] | None = None,
        sources_crawled: dict[str, Any] | None = None,
        always_notify: bool | None = None,
        llm_note: str = "",
    ) -> bool:
        if always_notify is None:
            always_notify = _discovery_slack_always()
        llm_unhealthy = llm_ok is False or llm_errors > 0
        if (
            self.quiet_runs
            and not always_notify
            and analyzed == 0
            and errors == 0
            and not llm_unhealthy
        ):
            return False

        parts = [
            f"MMIP discovery run complete: {analyzed} analyzed, "
            f"{rejected} rejected, {skipped} skipped, {errors} errors"
        ]
        if discovered is not None:
            parts[0] = (
                f"MMIP discovery run complete: {discovered} discovered, {analyzed} analyzed, "
                f"{rejected} rejected, {skipped} skipped, {errors} errors"
            )
        if llm_note:
            parts.append(llm_note)
        elif llm_ok is False:
            parts.append("LLM health: DOWN (probe failed before/during nightly)")
        elif llm_ok is True:
            parts.append("LLM health: ok")
        if llm_errors > 0:
            parts.append(f"LLM in-run failures: {llm_errors}")
        if run_started_at:
            parts.append(f"Started: {run_started_at}")
        if run_finished_at:
            parts.append(f"Finished: {run_finished_at}")
        if sources_attempted:
            parts.append(
                "Sources: "
                + _format_discovery_source_summary(sources_attempted, sources_crawled)
            )
        if by_state:
            parts.append(f"States touched: {len(by_state)}")
        return self._post({"text": "\n".join(parts)})

    def notify_status_refresh_complete(
        self,
        checked: int = 0,
        updated: int = 0,
        unchanged: int = 0,
        skipped_non_legiscan: int = 0,
        resolve_failed: int = 0,
        getbill_failed: int = 0,
        identity_mismatch: int = 0,
        errors: int = 0,
        always_notify: bool | None = None,
    ) -> bool:
        """Heartbeat summary after the LegiScan status refresh pass."""
        if always_notify is None:
            always_notify = _discovery_slack_always()
        if (
            self.quiet_runs
            and not always_notify
            and updated == 0
            and identity_mismatch == 0
            and errors == 0
            and resolve_failed == 0
            and getbill_failed == 0
        ):
            return False
        text = (
            "MMIP status refresh complete: "
            f"checked={checked}, updated={updated}, unchanged={unchanged}, "
            f"skipped_non_legiscan={skipped_non_legiscan}, "
            f"resolve_failed={resolve_failed}, getbill_failed={getbill_failed}, "
            f"identity_mismatch={identity_mismatch}, errors={errors}"
        )
        return self._post({"text": text})

    def notify_release_report(self, summary: dict[str, Any]) -> bool:
        """Overnight eval: post the release report headline so it doesn't have to be found."""
        lines = [
            f"*MMIP release report {summary.get('run_date', '')}* (code `{summary.get('sha', '')}`)",
            f"{summary.get('release', 0)} release candidates, {summary.get('needs_check', 0)} need a check "
            f"({summary.get('flags_open', 0)} flagged items), {summary.get('held', 0)} held. "
            "Nothing published until you approve the batch.",
        ]
        acc = summary.get("test_accuracy") or {}
        if acc:
            lines.append(
                "Gold test accuracy (draft vs reviewers): "
                + ", ".join(f"{t} {v * 100:.0f}%" if v is not None else f"{t} n/a" for t, v in sorted(acc.items()))
            )
        for doc_type, t in (summary.get("thresholds") or {}).items():
            if t.get("release_enabled"):
                lines.append(f"• {doc_type}: threshold {t['threshold']:.2f}")
            else:
                lines.append(f"• {doc_type}: not releasing ({t.get('why') or 'no validated threshold'})")
        reasons = summary.get("top_hold_reasons") or []
        if reasons:
            lines.append("Top hold reasons: " + "; ".join(f"{r} ({n})" for r, n in reasons))
        lines.append(f"Model disagreements logged: {summary.get('disagreements', 0)}")
        candidates = summary.get("candidates") or []
        if candidates:
            lines.append("*Release candidates:*")
            for c in candidates[:40]:
                lines.append(f"• {c['score']:.2f} {c['state']} — {c['title'][:110]}")
            if len(candidates) > 40:
                lines.append(f"…and {len(candidates) - 40} more in the CSV")
        lines.append(f"Report: `{summary.get('report_md', '')}`")
        lines.append(f"CSV: `{summary.get('report_csv', '')}`")
        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(chunk)}}
            for chunk in self._chunk_lines(lines)
        ]
        return self._post({"text": lines[1], "blocks": blocks})

    def notify_approval(self, title: str, state: str, direction: str) -> bool:
        state_full = self._state_full(state)
        if direction == "to_live":
            text = f"Approved and published: *{title}* ({state_full}) is now live."
        else:
            text = f"Sent back to pending: *{title}* ({state_full}) needs another look."
        return self._post({"text": text})

    def notify_status_changes(self, items: list[dict[str, Any]]) -> bool:
        """Post legislative status updates for existing Pending/Live bills."""
        if not items:
            return False

        if len(items) == 1:
            return self._post(self._build_status_change_payload(items[0]))

        lines = []
        for item in items:
            state_full = self._state_full(item.get("state", ""))
            change_bits = ", ".join(
                f"{c['field']}: {c['old']} → {c['new']}" for c in (item.get("changes") or [])
            )
            lines.append(
                f"• *{state_full}* ({item.get('table', 'Pending')}): "
                f"{item.get('title', 'Untitled')} — {change_bits}"
            )

        ok = True
        chunks = self._chunk_lines(lines)
        for index, chunk in enumerate(chunks):
            suffix = f" ({index + 1}/{len(chunks)})" if len(chunks) > 1 else ""
            blocks: list[dict[str, Any]] = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": f"{len(items)} bill status updates{suffix}",
                        "emoji": True,
                    },
                },
                {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(chunk)}},
            ]
            ok = self._post(
                {
                    "blocks": blocks,
                    "text": f"{len(items)} bill status updates ready for review{suffix}",
                }
            ) and ok
        return ok

    def _build_status_change_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        state_full = self._state_full(item.get("state", ""))
        title = item.get("title", "Untitled")
        table_label = item.get("table", "Pending")
        source_url = item.get("source_url", "")
        change_lines = [
            f"• *{c['field']}:* {c['old']} → {c['new']}" for c in (item.get("changes") or [])
        ]
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "Bill status update",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{title}*\n{state_full} · {table_label}\n" + "\n".join(change_lines),
                },
            },
        ]
        if source_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "View on LegiScan"},
                            "url": source_url,
                        }
                    ],
                }
            )
        return {"blocks": blocks, "text": f"Status update: {title} ({state_full})"}

    def notify_identity_mismatches(self, items: list[dict[str, Any]]) -> bool:
        """Post bill identity mismatches that need human review."""
        if not items:
            return False

        if len(items) == 1:
            return self._post(self._build_identity_mismatch_payload(items[0]))

        lines = []
        for item in items:
            state_full = self._state_full(item.get("state", ""))
            action_note = (
                "moved to Pending"
                if item.get("action") == "sent_to_pending"
                else "flagged on Pending"
            )
            lines.append(
                f"• *{state_full}*: {item.get('title', 'Untitled')} — "
                f"Airtable `{item.get('airtable_bill_number', '?')}` vs "
                f"LegiScan `{item.get('legiscan_bill_number', '?')}` ({action_note})"
            )

        ok = True
        chunks = self._chunk_lines(lines)
        for index, chunk in enumerate(chunks):
            suffix = f" ({index + 1}/{len(chunks)})" if len(chunks) > 1 else ""
            blocks: list[dict[str, Any]] = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": f"{len(items)} identity mismatches needing review{suffix}",
                        "emoji": True,
                    },
                },
                {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(chunk)}},
            ]
            ok = self._post(
                {
                    "blocks": blocks,
                    "text": f"{len(items)} identity mismatches needing review{suffix}",
                }
            ) and ok
        return ok

    def _build_identity_mismatch_payload(self, item: dict[str, Any]) -> dict[str, Any]:
        state_full = self._state_full(item.get("state", ""))
        title = item.get("title", "Untitled")
        table_label = item.get("table", "Pending")
        source_url = item.get("source_url", "")
        airtable_bill = item.get("airtable_bill_number", "?")
        legiscan_bill = item.get("legiscan_bill_number", "?")
        action_note = (
            "Moved back to Pending for review."
            if item.get("action") == "sent_to_pending"
            else "Flagged on Pending for review."
        )
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "Identity mismatch needing review",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*{title}*\n{state_full} · {table_label}\n"
                        f"• *Airtable bill:* `{airtable_bill}`\n"
                        f"• *LegiScan bill:* `{legiscan_bill}`\n"
                        f"• URL resolved to the wrong bill. {action_note}"
                    ),
                },
            },
        ]
        if source_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "View on LegiScan"},
                            "url": source_url,
                        }
                    ],
                }
            )
        return {"blocks": blocks, "text": f"Identity mismatch: {title} ({state_full})"}

    def notify_info(self, message: str) -> bool:
        """A plain status line (no alert formatting)."""
        return self._post({"text": message})

    def notify_error(self, message: str) -> bool:
        return self._post({"text": f":warning: MMIP pipeline error: {message}"})
