"""Spot word-for-word copies of a press release already in the tracker (UIC, 2026-12-09).

U.S. Attorney district offices repost national DOJ releases under their own URLs. Some add
real local content (a district's own events, Tribes, cases) and should stay as their own
record; others are the same text with a new dateline. A candidate counts as a copy only when
an existing record with the same title has saved text that already contains nearly all of
the candidate's sentences.
"""

from __future__ import annotations

import re

COPY_SHARE = 0.9  # share of the candidate's sentences already in the existing text


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?”\"])\s+", re.sub(r"\s+", " ", text or ""))
    return [re.sub(r"[^a-z0-9]+", " ", p.lower()).strip() for p in parts if len(p.strip()) > 40]


def shared_share(candidate_text: str, existing_text: str) -> float:
    """Share of the candidate's sentences (after its opening/dateline one) found in the
    existing text."""
    cand = _sentences(candidate_text)[1:]
    if len(cand) < 5:
        return 0.0
    have = set(_sentences(existing_text))
    return sum(1 for s in cand if s in have) / len(cand)


def is_copy(candidate_text: str, existing_texts: list[str]) -> bool:
    return any(shared_share(candidate_text, t) >= COPY_SHARE for t in existing_texts if t)
