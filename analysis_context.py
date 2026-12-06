"""Related context for thin .gov pages and named prior-law / implementation bills.

Resource directories often omit authorizing cites (parent program URL fetch).
LegiScan trailer/appropriation bills often name a prior law (Ida's Law, Savanna's
Act) without restating what that law established — Airtable summaries fill that gap.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

# Signals that the primary page already states its policy lineage. G3: deliberately
# narrow to *specific* cites only — "task force|advisory council|response plan" used to
# match generic phrases like "contact the task force", which made resource pages look
# like they already had authority and skipped the parent-page fetch entirely.
_AUTHORITY_RE = re.compile(
    r"\b("
    r"house bill|senate bill|h\.?b\.?\s*\d+|s\.?b\.?\s*\d+|"
    r"executive order|e\.?o\.?\s*\d+|"
    r"public law|p\.?l\.?\s*\d+|"
    r"\d+\s*c\.?f\.?r\.?|"
    r"\d+\s*u\.?s\.?c\.?"
    r")\b",
    re.I,
)

# G2: press-release listing pages (justice.gov/usao-xx/pr/, /news/, /press/, /media/)
# whose "parent" directory is just a feed of unrelated headlines, not program context.
_PRESS_RELEASE_PATH_RE = re.compile(r"/(?:pr|press|news|media)(?:/|$)", re.I)


def is_press_release_url(url: str) -> bool:
    """True when the URL path looks like a press-release listing, not a program page."""
    parsed = urlparse((url or "").strip())
    return bool(_PRESS_RELEASE_PATH_RE.search(parsed.path or ""))


def _looks_like_listing_page(text: str) -> bool:
    """True when fetched "parent" text is mostly a feed of short headline links.

    G2: an ancestor directory page (or a press listing that slipped past
    ``is_press_release_url``) often extracts as a long run of short headline lines
    with no prose — that is not usable program context and must be dropped rather
    than fed to the LLM as the authorizing program description.
    """
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) < 8:
        return False
    short = sum(1 for ln in lines if len(ln) < 120)
    return (short / len(lines)) > 0.8

_LEGISCAN_STATE_RE = re.compile(
    r"legiscan\.com/([A-Z]{2})/bill/",
    re.I,
)

# UIC rubric: any framing expanded past women-only is gender-inclusive — Persons /
# People (MMIP), Relatives (MMIR), Women and Relatives (MMIWR), Two-Spirit.
_MM = r"(?:Missing(?:\s*,)?(?:\s*(?:and|&|or|/)\s*|\s+)Murdered|Murdered\s*(?:and|&|or|/)\s*Missing)"
_INDIGENOUS = (
    r"(?:Indigenous|Native\s+American|Native\s+Hawaiian|Native|Alaska\s+Native|"
    r"American\s+Indian(?:\s*(?:,|and|or|&)\s*Alaska(?:n)?\s+Native)?)"
)
_EXPANDED = (
    r"(?:Persons?|Peoples?|Individuals?|Relatives|"
    r"Women\s*(?:,\s*(?:Girls\s*,?\s*)?)?(?:&|and)?\s*(?:Relatives|People|Persons))"
)
_EXPANDED_GENDER_FRAMING_RE = re.compile(
    rf"(?i)\b(?:MMIP|MMIR|MMIWR|MMIWP|MMIWG2S\+?|MMIWGT2S\+?|"
    rf"{_MM}\s+{_INDIGENOUS}\s+{_EXPANDED}|"
    rf"{_MM}\s+{_INDIGENOUS}\s+Women[^.;\n]{{0,40}}Two[\s-]Spirit|"
    rf"Indigenous\s+Women\s*(?:&|and)\s*Relatives)(?![A-Za-z])"
)


def parent_program_urls(url: str, *, max_ancestors: int = 2) -> list[str]:
    """Return ancestor directory URLs for a nested .gov program page.

    ``.../mmip-resources/`` → ``.../missing-murdered-indigenous-persons/``
    Stops before the site root (path with fewer than two segments).
    """
    parsed = urlparse((url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        return []
    if is_press_release_url(url):
        # G2: ancestors of a press release are headline listing pages
        # ("/usao-xx/pr/", "/usao-xx/"), never program context.
        return []
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return []
    out: list[str] = []
    for depth in range(1, min(max_ancestors, len(parts) - 1) + 1):
        ancestor = parts[:-depth]
        if len(ancestor) < 1:
            break
        path = "/" + "/".join(ancestor) + "/"
        out.append(urlunparse((parsed.scheme, parsed.netloc, path, "", "", "")))
    return out


def needs_related_program_context(primary_text: str) -> bool:
    """True when the primary page looks like implementation without authority cites."""
    text = (primary_text or "").strip()
    if not text:
        return True
    return not bool(_AUTHORITY_RE.search(text))


def extract_named_instruments(text: str, state: str | None = None) -> list:
    """Registry instruments (``instruments.Instrument``) named in ``text``, plus their
    resolved parents up to depth 2 (G4: law -> EO -> initiative chains), by alias/cite —
    no implement/amend/fund verb required to be named here."""
    from instruments import get_instrument_registry

    blob = (text or "").strip()
    if not blob:
        return []
    return get_instrument_registry().resolve_with_parents(blob, state=state)


def extract_named_laws(text: str, state: str | None = None) -> list[str]:
    """Registry instrument short labels found in text (stable order, deduped).

    G4: previously backed by a 3-law hard-coded list; now backed by the full
    ``data/instruments.json`` registry. Direct mentions only (no parent expansion) —
    use ``extract_named_instruments`` for the parent chain.
    """
    from instruments import get_instrument_registry

    blob = (text or "").strip()
    if not blob:
        return []
    return [inst.short_label for inst in get_instrument_registry().find_mentions(blob, state=state)]


def needs_named_law_context(primary_text: str, state: str | None = None) -> bool:
    """True whenever a registry instrument is named in the text.

    G4: no verb requirement — "Consistent with Savanna's Act" (a bare reference, no
    implement/amend/fund verb) now triggers context lookup too; the relationship is
    only *labeled* based on nearby verbs (see ``instruments.relationship_for_mention``),
    never used to gate whether context gets fetched at all.
    """
    text = (primary_text or "").strip()
    if not text:
        return False
    return bool(extract_named_laws(text, state))


def state_from_bill_url(url: str) -> str | None:
    """Extract two-letter state from a LegiScan bill overview URL, if present."""
    m = _LEGISCAN_STATE_RE.search(url or "")
    return m.group(1).upper() if m else None


MAX_PARENT_EXCERPT_CHARS = 4500


def format_named_law_context(entries: list[dict[str, Any]]) -> str:
    """Format Airtable (or similar) parent-law rows for the analysis prompt."""
    blocks: list[str] = []
    for entry in entries:
        name = str(entry.get("name") or "").strip()
        bill_number = str(entry.get("bill_number") or "").strip()
        state = str(entry.get("state") or "").strip()
        status = str(entry.get("status") or "").strip()
        summary = str(entry.get("summary") or "").strip()
        if not summary and not name:
            continue
        header_parts = [p for p in (name, bill_number, state, status) if p]
        header = " | ".join(header_parts) if header_parts else "Related prior law"
        body = summary[:4000] if summary else "(no summary on file)"
        excerpts = " [...] ".join(entry.get("excerpts") or [])[:MAX_PARENT_EXCERPT_CHARS]
        if excerpts:
            body += f"\nWording of this law (verbatim excerpts): {excerpts}"
        blocks.append(f"{header}\n{body}")
    return "\n\n".join(blocks)


def rank_named_law_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer enacted/passed parent laws over failed companions."""

    def _score(entry: dict[str, Any]) -> tuple[int, int, str]:
        status = str(entry.get("status") or "").strip().lower()
        name = str(entry.get("name") or "").lower()
        summary = str(entry.get("summary") or "")
        passed = 0 if status == "passed" else 1
        enacted_hint = 0 if ("enacted" in name or "creating" in summary.lower()[:200]) else 1
        return (passed, enacted_hint, name)

    return sorted(entries, key=_score)


def merge_analysis_text(primary_text: str, related_context: str | None) -> str:
    """Primary document first; related context is labeled for the LLM."""
    primary = (primary_text or "").strip()
    related = (related_context or "").strip()
    if not related:
        return primary
    return (
        f"{primary}\n\n"
        "--- Related context (parent program page and/or prior named law from "
        "tracker records; use only to identify authorizing legislation, EO, "
        "task force, response plan, or parent named law this document implements, "
        "amends, or funds — do not treat related context as the primary document) ---\n"
        f"{related}"
    )


def expanded_gender_framing(*texts: str) -> str:
    """The first expanded (past women-only) framing phrase in ``texts``, or ''."""
    blob = "\n".join(t for t in texts if t)
    # Bill PDFs print line numbers mid-phrase: "murdered indigenous 32 persons".
    blob = re.sub(r"(?<=\s)\d{1,3}(?=\s)", " ", blob)
    match = _EXPANDED_GENDER_FRAMING_RE.search(blob)
    return " ".join(match.group(0).split()) if match else ""


def has_expanded_gender_framing(*texts: str) -> bool:
    """True when text has moved past women-only framing (UIC: gender-inclusive)."""
    return bool(expanded_gender_framing(*texts))


COMPANION_SOURCES_PATH = Path(__file__).resolve().parent / "companion_sources.json"
COMPANION_HEADING = (
    "Verified official accounts of this same event (checked by UIC; read them together "
    "with the document):"
)


def companion_source_context(url: str, path: Path | str | None = None) -> str:
    """Other official accounts a person has verified, e.g. who attended a meeting."""
    key = (url or "").split("#")[0].rstrip("/")
    try:
        entries = json.loads(Path(path or COMPANION_SOURCES_PATH).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    for entry in entries:
        if str(entry.get("document_url") or "").rstrip("/") != key:
            continue
        lines = [
            f"- {s.get('title')} ({s.get('url')}): \"{s.get('quote')}\""
            for s in entry.get("sources") or []
            if s.get("quote")
        ]
        return "\n".join([COMPANION_HEADING, *lines]) if lines else ""
    return ""


_SEAT_WORDING_RE = re.compile(
    r"representative of (?:the )?communities"
    r"|closely connected to (?:a |an |the )?(?:tribe|tribal|indigenous)"
    r"|representatives? (?:of|from|for) (?:a |an |the |each |each of the )?(?:[\w'’-]+,? ){0,6}?"
    r"(?:tribes?\b|tribal (?:government|nation|council|organization)s?|pueblos?\b|indian (?:tribe|nation|organization|health)"
    r"|urban indian|indigenous(?:-led)? (?:organization|communit(?:y|ies)|people))"
    r"|represents the (?:[\w'’-]+ ){0,8}?(?:tribe|nation)\b"
    r"|enrolled members? of (?:a |an |the )?(?:[\w'’-]+ ){0,6}?(?:tribe|nation|band)\b"
    r"|who (?:are|is) (?:an? )?members? of (?:a |an |the )?(?:[\w'’-]+ ){0,6}?(?:tribe|nation|band)\b"
    r"|tribal elders",
    re.I,
)


def seat_wording(text: str, related_context: str = "") -> str:
    """The first phrase that reads like an Indigenous seat or role, else "".

    A prompt for a person, not an answer: it holds a record the model answered No.
    """
    # Bill text carries page and line numbers in the middle of sentences.
    blob = re.sub(r"\s+(?:\d{1,2}\s+)*", " ", f"{text or ''}\n{related_context or ''}")
    match = _SEAT_WORDING_RE.search(blob)
    return match.group(0) if match else ""


_CONVENING_RE = re.compile(r"\b(round[- ]?table|listening session|summit|convened|convening)\b", re.I)


def needs_attendance_check(text: str, related_context: str, document_type: str) -> bool:
    """A report of a meeting, with no verified account of who attended."""
    if document_type in ("bill", "resolution", "executive_order"):
        return False
    return bool(_CONVENING_RE.search(text or "")) and COMPANION_HEADING not in (related_context or "")
