"""S4: per-analysis provenance — what produced this record and from what sources.

Not yet written to Airtable (the ``Analysis Provenance`` column needs schema
approval — see docs/ANALYSIS_EVAL_PLAN.md §5). Available internally today for the
automated-baseline JSONL capture and for Phase 1/2 eval tooling; ``coerce_bill_fields``
silently drops it from any Airtable write until the column exists and is added to
``BILL_FIELD_NAMES``.
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache

# Values this project uses today. "auto-released" and "human-reviewed" are for
# Phase 5/6 — nothing in this codebase sets them yet.
PROVENANCE_MACHINE_DRAFT = "machine-draft"
PROVENANCE_AUTO_RELEASED = "auto-released"
PROVENANCE_HUMAN_REVIEWED = "human-reviewed"


@lru_cache(maxsize=1)
def git_commit_sha() -> str:
    """Best-effort short commit SHA of the running checkout; never raises."""
    override = os.getenv("GIT_COMMIT_SHA", "").strip()
    if override:
        return override
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=os.path.dirname(os.path.abspath(__file__)),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def build_analysis_provenance(
    *,
    model_id: str = "",
    context_sources: list[str] | None = None,
    status: str = PROVENANCE_MACHINE_DRAFT,
) -> dict:
    """Assemble the provenance record for one analysis run.

    ``prompt_version`` is read lazily from ``bill_analyzer`` to avoid import-order
    issues (``bill_analyzer.PROMPT_VERSION`` is computed from its own prompt/schema
    constants at module load time — see S3).
    """
    from bill_analyzer import PROMPT_VERSION

    return {
        "commit_sha": git_commit_sha(),
        "prompt_version": PROMPT_VERSION,
        "model_id": model_id,
        "context_sources": list(context_sources or []),
        "status": status,
    }
