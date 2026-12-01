"""Related context for thin .gov pages and named prior-law / implementation bills.

Resource directories often omit authorizing cites (parent program URL fetch).
LegiScan trailer/appropriation bills often name a prior law (Ida's Law, Savanna's
Act) without restating what that law established — Airtable summaries fill that gap.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse, urlunparse

# Signals that the primary page already states its policy lineage.
_AUTHORITY_RE = re.compile(
    r"\b("
    r"house bill|senate bill|h\.?b\.?\s*\d+|s\.?b\.?\s*\d+|"
    r"executive order|e\.?o\.?\s*\d+|"
    r"public law|p\.?l\.?\s*\d+|"
    r"task force|taskforce|advisory council|response plan|"
    r"28\s*c\.?f\.?r|u\.?s\.?c\.?"
    r")\b",
    re.I,
)

# Curated MMIP named laws — grounded phrases only (do not invent statutes).
_CURATED_NAMED_LAWS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Ida's Law", re.compile(r"\bIda['']?s\s+Law\b", re.I)),
    ("Savanna's Act", re.compile(r"\bSavanna['']?s\s+Act\b", re.I)),
    ("Not Invisible Act", re.compile(r"\bNot\s+Invisible\s+Act\b", re.I)),
)

_IMPL_OR_TRAILER_RE = re.compile(
    r"\b("
    r"implement(?:s|ing|ation)?|"
    r"amend(?:s|ing|ment)?|"
    r"appropriat(?:e|es|ed|ing|ion)|"
    r"pursuant\s+to|"
    r"as\s+(?:provided|established|created)\s+(?:in|by|under)|"
    r"in\s+accordance\s+with|"
    r"carry(?:ing)?\s+out|"
    r"fund(?:s|ing)?\s+(?:for|to)\b"
    r")\b",
    re.I,
)

_LEGISCAN_STATE_RE = re.compile(
    r"legiscan\.com/([A-Z]{2})/bill/",
    re.I,
)

# UIC rubric: MMIWR / "Women and Relatives" is gender-inclusive (not women-only).
_MMIWR_GENDER_INCLUSIVE_RE = re.compile(
    r"(?i)\b(?:MMIWR|"
    r"Missing\s+and\s+Murdered\s+Indigenous\s+Women\s*(?:&|and)\s*Relatives|"
    r"Indigenous\s+Women\s*(?:&|and)\s*Relatives)\b"
)


def parent_program_urls(url: str, *, max_ancestors: int = 2) -> list[str]:
    """Return ancestor directory URLs for a nested .gov program page.

    ``.../mmip-resources/`` → ``.../missing-murdered-indigenous-persons/``
    Stops before the site root (path with fewer than two segments).
    """
    parsed = urlparse((url or "").strip())
    if not parsed.scheme or not parsed.netloc:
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


def extract_named_laws(text: str) -> list[str]:
    """Return curated named-law labels found in text (stable order, deduped)."""
    blob = text or ""
    found: list[str] = []
    for label, pattern in _CURATED_NAMED_LAWS:
        if pattern.search(blob) and label not in found:
            found.append(label)
    return found


def needs_named_law_context(primary_text: str) -> bool:
    """True when text names a curated prior law in an implement/amend/fund trailer sense."""
    text = (primary_text or "").strip()
    if not text or not extract_named_laws(text):
        return False
    return bool(_IMPL_OR_TRAILER_RE.search(text))


def state_from_bill_url(url: str) -> str | None:
    """Extract two-letter state from a LegiScan bill overview URL, if present."""
    m = _LEGISCAN_STATE_RE.search(url or "")
    return m.group(1).upper() if m else None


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


def has_mmiwr_gender_inclusive_framing(*texts: str) -> bool:
    """True when text uses MMIWR / Women and Relatives framing (UIC: gender-inclusive)."""
    blob = "\n".join(t for t in texts if t)
    return bool(_MMIWR_GENDER_INCLUSIVE_RE.search(blob))
