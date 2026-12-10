"""Lines that may matter (G6): sentences in the full text with the wave's words.

The chat review missed decisive lines until someone swept the text for each question's words
(a crime-prevention line, "to aid in the prevention", Tribal-consultation lines). The bill
screen shows the voters' focus quotes; this adds the other sentences that use the question's
words, so a reviewer doesn't have to search for them.

The words are the nightly vote's own per-question patterns (``release_vote.PERQ_HINT``: the
lines each voter is pointed at), so reviewers see at least what the models were shown, plus a
few sweep-only extras kept here. PERQ_HINT is shared, not copied, and not edited from here:
changing it changes the vote and needs an eval first. Extras are written as stems
("collaborat" matches "collaborate", "collaboration").

Each line can carry a tag the voters treat with suspicion: ``recital`` (a WHEREAS clause) or
``deleted`` (inside amendment markup ``[- … -]``, so not in force).
"""

from __future__ import annotations

import re
from typing import Any

# Sweep-only extras, as regex fragments (stems end in \w*). Proximity rules and the noisy single
# words (member, seat, council, review, victim) are left to PERQ_HINT's Indigenous-term rules.
EXTRAS: dict[str, list[str]] = {
    "prevention_efforts": [r"deter\w*", r"risk\w*", r"protective"],
    "indigenous_representation": [r"designee\w*", r"tribal government\w*", r"tribal council\w*"],
    "survivor_relative_input": [r"next of kin", r"loved ones?", r"advocate\w*", r"family\b"],
    "mechanisms": [r"assess\w*", r"measur\w*", r"publish\w*", r"recommendation\w*", r"\bdata\b"],
    "centering_indigenous_voices": [r"liaison\w*", r"coordinator\w*", r"memorand\w* of understanding", r"\bMOUs?\b", r"listening sessions?", r"government[- ]to[- ]government"],
    "gender_inclusive": [r"\bwomen\b", r"\bgirls\b", r"\bmmip\b"],
}
# For the card's "words" line: what a reviewer would search for.
WORDS: dict[str, list[str]] = {
    "prevention_efforts": ["prevent", "training", "education", "outreach", "awareness", "reduce", "intervention", "end violence", "deter", "risk"],
    "indigenous_representation": ["member, seat, appoint or representative near Tribal, Indigenous, Native, Indian, Pueblo or nation", "designee"],
    "survivor_relative_input": ["survivor", "directly impacted", "family", "relatives of", "lived experience", "public input", "public hearing", "advocate"],
    "mechanisms": ["report", "audit", "oversight", "evaluate", "collect data", "track", "assess", "measure", "publish", "recommendation"],
    "centering_indigenous_voices": ["consult, coordinate, collaborate, partner or work with near Tribal, Indigenous, Native or urban", "liaison", "MOU", "listening session"],
    "gender_inclusive": ["Two-Spirit", "LGBTQ", "transgender", "relatives", "persons", "people", "women and girls", "MMIW"],
}
_ABBR = {"sec", "secs", "no", "nos", "stat", "pub", "ch", "art", "e.g", "i.e", "u.s", "u.s.c", "vol", "inc", "co", "corp", "jr", "sr", "dr", "mr", "ms", "st", "subsec", "para", "cl", "div", "tit", "seq", "etc", "v", "vs"}
_END = re.compile(r"[;:](?=\s|$)|\n|\.(?=\s+[A-Z\"'“‘(\[]|\s*$)")
_DELETED = re.compile(r"\[-.*?-\]", re.S)


def pattern(wave: str) -> re.Pattern[str] | None:
    from release_vote import PERQ_HINT

    parts = [p for p in (PERQ_HINT.get(wave), *EXTRAS.get(wave, [])) if p]
    return re.compile("|".join(f"(?:{p})" for p in parts), re.IGNORECASE) if parts else None


def sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence or clause. Ends on ; or : or a line break, and on a period
    only when it ends a sentence: not in "25 U.S.C. 5304", "Sec. 3", "Pub. L. 116-166", "e.g."
    or after a single capital letter."""
    out, start = [], 0
    for m in _END.finditer(text):
        i = m.start()
        if m.group(0) == ".":
            token = re.search(r"([\w.]+)$", text[start:i])
            word = (token.group(1) if token else "").lower().rstrip(".")
            if word in _ABBR or re.fullmatch(r"[a-z]", word) or word.endswith(("u.s", "e.g", "i.e")):
                continue
        end = m.end()
        out.append((start, end))
        start = end
    if start < len(text):
        out.append((start, len(text)))
    return out


def _clip(s: str, n: int, *, left: bool) -> str:
    s = re.sub(r"\s+", " ", s)
    if len(s) <= n:
        return s
    return "…" + s[-n:].lstrip() if left else s[:n].rstrip() + "…"


def sweep(text: str, wave: str, quote_spans: list[list[int]], *, limit: int = 400_000) -> dict[str, Any]:
    """{words, lines, total}: every sentence with one of the wave's words, in document order,
    leaving out sentences that overlap a focus quote (and repeats of them). Each line has the
    first match as its mark, an optional tag, and ``span`` so the document can anchor it."""
    words = WORDS.get(wave) or []
    text = (text or "")[:limit]
    pat = pattern(wave)
    if not pat or not text:
        return {"words": words, "lines": [], "total": 0}
    deleted = [m.span() for m in _DELETED.finditer(text)]
    lines: list[dict[str, Any]] = []
    seen: set[str] = set()
    for s0, s1 in sentences(text):
        raw = text[s0:s1]
        start = s0 + (len(raw) - len(raw.lstrip()))
        sentence = raw.strip()
        if len(sentence) < 20:
            continue
        key = re.sub(r"\W+", " ", sentence.lower()).strip()
        if key in seen:
            continue  # the same sentence repeated (headers, recitals), or a repeat of a quote
        seen.add(key)
        if any(qs < s1 and start < qe for qs, qe in quote_spans):
            continue  # the voters already quoted it
        hits = list(pat.finditer(sentence))
        if not hits:
            continue
        # Mark the first hit still in force; the line is "deleted" only when every hit sits
        # inside [- -] markup ("shall [-prevent and-] reduce violence" stays in force).
        live = [h for h in hits if not any(x <= start + h.start() < y for x, y in deleted)]
        hit = (live or hits)[0]
        a, e = hit.start(), hit.end()
        while e < len(sentence) and (sentence[e].isalnum() or sentence[e] == "-"):
            e += 1  # finish the word ("prevent" in "prevention")
        tag = "deleted" if not live else ("recital" if re.match(r"whereas\b", sentence, re.I) else "")
        lines.append(
            {
                "n": len(lines) + 1,
                "pre": _clip(sentence[:a], 110, left=True),
                "mark": _clip(sentence[a:e], 120, left=False),
                "post": _clip(sentence[e:], 160, left=False),
                "tag": tag,
                "span": [start, start + len(sentence)],
            }
        )
    return {"words": words, "lines": lines[:60], "total": len(lines)}
