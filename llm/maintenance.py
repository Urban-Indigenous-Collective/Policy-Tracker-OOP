"""Planned LLM maintenance marker (e.g. the overnight eval swapping Qwen out for Gemma).

While the marker is active, a failed health probe is reported as planned downtime
instead of an outage: no "LLM is down" Slack alert or email. The marker lives next to
discovery.db on the shared data volume, so the host-side eval script can write it and
the scheduler/web containers see it. It expires at ``until`` on its own, so a job that
dies without cleaning up cannot silence real alerts for long.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MARKER_NAME = "llm_maintenance.json"


def marker_path() -> Path:
    return Path(os.getenv("DISCOVERY_DB_PATH", "data/discovery.db")).parent / MARKER_NAME


def _parse(ts: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def active_maintenance(now: datetime | None = None, path: Path | None = None) -> dict[str, Any] | None:
    """The marker's contents while it is unexpired, else None (missing, malformed, or past ``until``)."""
    path = path or marker_path()
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    until = _parse(data.get("until", ""))
    if until is None or (now or datetime.now(timezone.utc)) > until:
        return None
    return {"reason": str(data.get("reason") or "planned maintenance"), "until": until.isoformat(),
            "started_at": str(data.get("started_at") or "")}


def start_maintenance(reason: str, until: datetime, path: Path | None = None) -> None:
    path = path or marker_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "reason": reason,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "until": until.astimezone(timezone.utc).isoformat(),
    }))


def end_maintenance(path: Path | None = None) -> None:
    (path or marker_path()).unlink(missing_ok=True)


def describe(maintenance: dict[str, Any]) -> str:
    """'Qwen swapped out for the overnight eval (planned), back by 10:30 AM ET'."""
    until = _parse(maintenance.get("until", ""))
    when = ""
    if until is not None:
        try:
            from zoneinfo import ZoneInfo

            when = until.astimezone(ZoneInfo(os.getenv("SCHEDULER_TZ", "America/New_York"))).strftime("%-I:%M %p %Z")
        except Exception:  # noqa: BLE001 - formatting only
            when = until.isoformat()
    text = f"LLM offline for planned maintenance: {maintenance.get('reason') or 'planned maintenance'}"
    return f"{text}, expected back by {when}" if when else text
