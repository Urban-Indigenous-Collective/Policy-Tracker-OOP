"""Lines that may matter (G6): sentences in the full text with the wave's keywords.

The chat review missed decisive lines until someone swept the text for each question's words
(a crime-prevention line, "to aid in the prevention", Tribal-consultation lines). The bill
screen shows the voters' focus quotes; this adds the other sentences that use the question's
words, so a reviewer doesn't have to search for them.

One keyword list per question lives here and is served with the bill. Starting lists from the
spec, to refine with Austin. A keyword matches the word and its common endings ("prevent"
matches "prevention", "preventing"; "tribe" matches "tribes", "Tribal" via its own entry).
"""

from __future__ import annotations

import re
from typing import Any

KEYWORDS: dict[str, list[str]] = {
    "prevention_efforts": ["prevent", "prevention", "reduce", "deter", "education", "training", "awareness", "outreach", "risk", "protective"],
    "indigenous_representation": ["consult", "consultation", "tribal government", "tribe", "tribal", "nation", "seat", "member", "appoint", "designee", "council"],
    "survivor_relative_input": ["survivor", "family", "families", "relative", "next of kin", "victim", "advocate", "loved one"],
    "mechanisms": ["report", "data", "evaluate", "assess", "measure", "track", "audit", "review", "publish", "recommendation"],
    "centering_indigenous_voices": ["consult", "tribe", "tribal", "liaison", "coordinator", "partnership", "collaborate", "MOU", "agreement", "listening session"],
    "gender_inclusive": ["women", "girls", "men", "persons", "people", "relatives", "two-spirit", "LGBTQ"],
}
CAP = 8
_ENDINGS = r"(?:s|es|ed|d|ing|ion|ions|ation|ations|ment|ments|or|ors|ly)?"
_SENTENCE = re.compile(r"[^.;:\n]+(?:[.;:]|\n|$)")


def _pattern(words: list[str]) -> re.Pattern[str]:
    alts = sorted((re.escape(w).replace(r"\ ", r"\s+") for w in words), key=len, reverse=True)
    return re.compile(rf"\b(?:{'|'.join(alts)}){_ENDINGS}\b", re.IGNORECASE)


def _clip(s: str, n: int, *, left: bool) -> str:
    s = re.sub(r"\s+", " ", s)
    if len(s) <= n:
        return s
    return "…" + s[-n:].lstrip() if left else s[:n].rstrip() + "…"


def sweep(text: str, wave: str, quote_spans: list[list[int]], *, limit: int = 400_000) -> dict[str, Any]:
    """{words, lines, total}: every sentence with one of the wave's words, in document order,
    leaving out sentences that overlap a focus quote. Each line has the first keyword as its
    mark and ``span`` (the sentence's offsets) so the document can anchor it as s1, s2…"""
    words = KEYWORDS.get(wave) or []
    text = (text or "")[:limit]
    if not words or not text:
        return {"words": words, "lines": [], "total": 0}
    pat = _pattern(words)
    lines: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in _SENTENCE.finditer(text):
        start, end = m.start(), m.end()
        sentence = m.group(0)
        lead = len(sentence) - len(sentence.lstrip())
        start += lead
        sentence = sentence.strip()
        if len(sentence) < 20:
            continue
        key = re.sub(r"\W+", " ", sentence.lower()).strip()
        if key in seen:
            continue  # the same sentence repeated (headers, recitals), or a repeat of a quote
        seen.add(key)
        if any(qs < end and start < qe for qs, qe in quote_spans):
            continue  # the voters already quoted it
        hit = pat.search(sentence)
        if not hit:
            continue
        lines.append(
            {
                "n": len(lines) + 1,
                "pre": _clip(sentence[: hit.start()], 110, left=True),
                "mark": hit.group(0),
                "post": _clip(sentence[hit.end():], 160, left=False),
                "span": [start, start + len(sentence)],
            }
        )
    return {"words": words, "lines": lines[:60], "total": len(lines)}
