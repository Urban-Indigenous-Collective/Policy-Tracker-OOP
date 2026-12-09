"""Link each new Pending policy in the morning Slack digest to its review wave (UIC, 2026-12-09).

The nightly vote (deploy/nightly_vote.sh) writes ``nightly_vote_results.json`` next to the
deferred Slack report: for each new arrival, how many answers it flagged and which waves
(questions) they fall in. The digest's main button then opens the review portal on that
record's first wave; "Open in Airtable" is the secondary button.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

logger = logging.getLogger(__name__)


def vote_results_path() -> Path:
    from discovery.slack_report import report_path

    return report_path().parent / "nightly_vote_results.json"


def portal_base() -> str:
    origin = (os.getenv("REVIEW_PUBLIC_ORIGIN") or os.getenv("PUBLIC_SITE_URL") or os.getenv("NEXT_PUBLIC_SITE_URL") or "").rstrip("/")
    return f"{origin}/review" if origin else ""


def portal_url(record_id: str = "", waves: list[str] | None = None) -> str:
    """/review?wave=<field key>&record=<Pending record id>; plain /review without a wave.
    (The portal lands on the next flagged wave for parameters it doesn't read yet.)"""
    base = portal_base()
    if not base:
        return ""
    if waves and record_id:
        return f"{base}?{urlencode({'wave': waves[0], 'record': record_id})}"
    return base


def load_vote_results(path: Path | None = None) -> dict[str, Any]:
    path = path or vote_results_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read nightly vote results: %s", exc)
        return {}
    # A file from an earlier night (the vote job didn't run since) says nothing about today.
    from datetime import datetime, timedelta, timezone

    try:
        at = datetime.fromisoformat(str(data.get("finished_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return {}
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return data if datetime.now(timezone.utc) - at < timedelta(hours=20) else {}


def attach_votes(items: list[dict[str, Any]], results: dict[str, Any]) -> list[dict[str, Any]]:
    """Each Slack item gets ``portal_url`` and ``vote_note``. Without results for an item (the
    vote didn't run, or skipped it), the note says so and only Airtable is linked."""
    by_id = {r.get("record_id"): r for r in (results.get("records") or []) if r.get("record_id")}
    skipped_run = str(results.get("skipped") or "")
    out = []
    for item in items:
        item = dict(item)
        rid = str(item.get("record_id") or "")
        r = by_id.get(rid)
        if r and r.get("written") and r.get("flags_open"):
            item["portal_url"] = portal_url(rid, r.get("waves") or [])
            n = int(r["flags_open"])
            item["vote_note"] = (
                f"Nothing flagged: all versions agreed. All {n} items are up for a full review in the portal."
                if r.get("full_review")
                else f"{n} item{'s' if n != 1 else ''} flagged for review"
            )
        elif r and r.get("skipped") == "nothing flagged":
            item["portal_url"] = ""
            item["vote_note"] = (
                "All three versions agreed on every answer: it waits for auto-release once agreed answers "
                "prove 95%+ right. Open it in Airtable to check it yourself."
            )
        else:
            item["portal_url"] = ""
            why = (r or {}).get("skipped") or skipped_run or ("the vote didn't run" if not results else "not in tonight's vote")
            item["vote_note"] = f"Not in the review portal yet ({why}); open it in Airtable."
        out.append(item)
    return out


def wave_summary(results: dict[str, Any]) -> str:
    """One Slack line on the rolling review wave, plus any document that needs a person."""
    wave = results.get("wave") or {}
    if not wave:
        return ""
    lines = [
        f"*Review wave:* {wave.get('open_before', 0) + wave.get('added', 0)} documents open in the portal "
        f"({wave.get('added', 0)} added tonight, {wave.get('added_new', 0)} of them new; "
        f"{wave.get('full_review', 0)} up for a full review). "
        f"{wave.get('waiting_after', 0)} still waiting; {wave.get('agreed_waiting', 0)} all-agreed waiting for auto-release."
    ]
    base = portal_base()
    if base:
        lines[0] += f" <{base}|Open the portal>"
    approved = wave.get("approved") or []
    if approved:
        lines.append(f"*Approved tonight from the portal ({len(approved)}), publishing with the next approval sync:*")
        for a in approved[:15]:
            changed = a.get("changed_answers") or {}
            extra = f" — reviewer changed {len(changed)} answer{'s' if len(changed) != 1 else ''}" if changed else ""
            if a.get("removed_sentences"):
                extra += f"; {len(a['removed_sentences'])} contradicted summary sentence(s) removed"
            lines.append(f"• {a.get('state', '')} {a.get('title', '') or a.get('record_id')}{extra}")
    for h in (wave.get("held") or [])[:10]:
        lines.append(f"• Finished in the portal but held: {h.get('title', '') or h.get('record_id')} ({h.get('why', '')})")
    for d in (wave.get("parked") or [])[:10]:
        lines.append(f"• Parked after 3 failed nights, needs a person: {d.get('state', '')} {d.get('title', '') or d.get('record_id')}")
    for d in (wave.get("not_written") or [])[:10]:
        lines.append(f"• Not added tonight: {d.get('title', '') or d.get('record_id')} ({d.get('why', '')})")
    return "\n".join(lines)
