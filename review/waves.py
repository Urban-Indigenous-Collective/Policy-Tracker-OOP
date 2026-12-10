"""Flagged fields, grouped into waves by question.

A flagged field is one answer the release vote couldn't settle: the Pending row's
"Needs check" text lists it ("• Indigenous Representation Required? proposed Yes (...)")
with each version's quote underneath. Each becomes one review item:

    item_id   "<record id>:<field key>"
    wave      the field key (one question per wave)
    draft     the answer on the row now (the vote's proposal)
    quotes    the focus quotes, located in the saved document text where possible

``REVIEW_WAVE_SOURCE=fixture`` serves the four bills from the design files instead (dev and
tests). Answers are never written back to the Pending row from here.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

from eval_pipeline import EVAL_FIELDS
from review import config
from review.rules import WAVE_ORDER

logger = logging.getLogger(__name__)

LABEL_TO_FIELD = {label: key for key, label in EVAL_FIELDS.items()}
_FLAG_RE = re.compile(r"^•\s+(?P<label>.+?\?)\s+proposed\s+(?P<answer>\S+)")
_QUOTE_RE = re.compile(r'^\s{2,}(?P<who>[^:]{1,40}):\s+"(?P<quote>.*)"\s*$')
_CACHE_TTL_SECONDS = 300

_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "items": None}


# --- parsing --------------------------------------------------------------------------


def parse_needs_check(text: str) -> dict[str, dict[str, Any]]:
    """{field key: {"proposed": answer, "quotes": [quote, ...]}} for the shaky answers."""
    out: dict[str, dict[str, Any]] = {}
    current: str | None = None
    for raw in (text or "").splitlines():
        m = _FLAG_RE.match(raw.strip())
        if m:
            current = LABEL_TO_FIELD.get(m.group("label").strip())
            if current:
                out[current] = {"proposed": m.group("answer").strip(), "quotes": []}
            continue
        if raw.strip().startswith("•") or raw.startswith("Removed automatically"):
            current = None
            continue
        q = _QUOTE_RE.match(raw)
        if q and current:
            pieces = [q.group("quote")]
            if q.group("who").strip() == "per-question pass":
                pieces = [p for p in q.group("quote").split('; ') if p]
            for piece in pieces:
                piece = piece.strip().strip('"').strip()
                if len(piece) >= 12 and piece not in out[current]["quotes"]:
                    out[current]["quotes"].append(piece)
    return out


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Character span of ``quote`` in ``text``, ignoring whitespace and case differences."""
    if not quote or not text:
        return None
    words = [re.escape(w) for w in _norm_space(quote).split(" ") if w]
    if not words:
        return None
    pattern = r"\s+".join(words)
    m = re.search(pattern, text, re.I)
    if m:
        return m.start(), m.end()
    # A truncated quote (the vote keeps 300 characters): try its first 12 words.
    if len(words) > 12:
        m = re.search(r"\s+".join(words[:12]), text, re.I)
        if m:
            return m.start(), m.end()
    return None


def _clip_left(s: str, n: int) -> str:
    s = s[-n:] if len(s) > n else s
    if len(s) == n:
        cut = s.find(" ")
        s = "…" + s[cut + 1:] if cut >= 0 else "…" + s
    return s


def _clip_right(s: str, n: int) -> str:
    s = s[:n] if len(s) > n else s
    if len(s) == n:
        cut = s.rfind(" ")
        s = (s[:cut] if cut > 0 else s) + "…"
    return s


def focus_quote(quote: str, text: str, context: int = 90) -> dict[str, Any]:
    """{pre, mark, post, found}: the quote as the highlighted mark, with a little of the
    sentence around it when the quote is found in the document."""
    span = locate(quote, text)
    if not span:
        return {"pre": "", "mark": _norm_space(quote), "post": "", "found": False}
    start, end = span
    left = text[max(0, start - context * 2): start]
    left = re.split(r"(?<=[.;:])\s+|\n{2,}", left)[-1]
    right = text[end: end + context * 2]
    right = re.split(r"(?<=[.;])\s+|\n{2,}", right)[0]
    return {
        "pre": _clip_left(_norm_space(left) + (" " if left[-1:].isspace() else ""), context),
        "mark": _norm_space(text[start:end]),
        "post": _clip_right(("" if not right[:1].isspace() else " ") + _norm_space(right), context),
        "found": True,
        "span": [start, end],
    }


def doc_blocks(text: str, quotes: list[dict[str, Any]], limit: int = 400_000, sweeps: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Split the document into paragraphs; a paragraph holding a focus quote is marked with
    its quote number and the highlight's offsets inside the paragraph. Lines that may matter
    (G6, ``sweeps``: {n, span}) are marked the same way in ``sweeps`` as {n, start, end}."""
    text = (text or "")[:limit]
    blocks: list[dict[str, Any]] = []
    pos = 0
    for part in re.split(r"(\n\s*\n)", text):
        if not part.strip() or re.fullmatch(r"\n\s*\n", part):
            pos += len(part)
            continue
        start, end = pos, pos + len(part)
        block: dict[str, Any] = {"text": part.strip("\n")}
        lead = len(part) - len(part.lstrip("\n"))
        for i, q in enumerate(quotes):
            span = q.get("span")
            if span and start <= span[0] < end and "quote" not in block:
                a = span[0] - start - lead
                b = min(span[1], end) - start - lead
                block.update({"quote": i + 1, "markStart": max(0, a), "markEnd": max(a, b)})
        marks = []
        for sw in sweeps or []:
            s0, s1 = sw["span"]
            if start <= s0 < end:
                a = max(0, s0 - start - lead)
                marks.append({"n": sw["n"], "start": a, "end": max(a, min(s1, end) - start - lead)})
        if marks:
            block["sweeps"] = marks
        blocks.append(block)
        pos = end
    return blocks


# --- sources --------------------------------------------------------------------------


def _place(fields: dict[str, Any]) -> str:
    state = str(fields.get("State") or "").strip()
    session = str(fields.get("Session") or "").strip()
    year = re.search(r"(19|20)\d\d(\s*[–-]\s*(19|20)?\d\d)?", session)
    number = str(fields.get("Bill Number") or "")
    kind = "RESOLUTION" if re.search(r"\b(H|S|A)?(J|C)?R\b|RES", number.upper()) else "BILL"
    bits = [state.upper()] if state else []
    if year:
        bits.append(year.group(0).replace(" ", ""))
    bits.append(kind)
    return " · ".join(bits)


def _saved_text(urls: list[str]) -> str:
    try:
        from document_text_store import get_document_text_store

        store = get_document_text_store()
    except Exception:  # noqa: BLE001 - text is a nice-to-have
        return ""
    if store is None:
        return ""
    for url in urls:
        if not url:
            continue
        try:
            found = store.get_usable(url)
        except Exception:  # noqa: BLE001
            found = None
        if found and found.get("decoded_text"):
            return found["decoded_text"]
    return ""


def items_from_record(record: dict[str, Any], text: str | None = None) -> list[dict[str, Any]]:
    fields = record.get("fields") or {}
    flags = parse_needs_check(str(fields.get("Needs check") or ""))
    if not flags:
        return []
    # Pending names these "Name" and "Bill Overview (Link)"; "Title" and "Bill Overview" are the
    # older names, kept as fallbacks.
    overview = str(fields.get("Bill Overview (Link)") or fields.get("Bill Overview") or "")
    link = str(fields.get("Bill Text") or overview)
    if text is None:
        text = _saved_text([str(fields.get("Bill Text") or ""), overview])
    out = []
    for field, flag in flags.items():
        quotes = [focus_quote(q, text) for q in flag["quotes"][:4]]
        draft = str(fields.get(EVAL_FIELDS[field]) or flag["proposed"] or "").strip()
        out.append(
            {
                "itemId": f"{record['id']}:{field}",
                "recordId": record["id"],
                "wave": field,
                "billId": str(fields.get("Bill Number") or record["id"]).strip(),
                "place": _place(fields),
                "title": str(fields.get("Name") or fields.get("Title") or "").strip(),
                "draft": draft,
                "link": link,
                "docMeta": str(fields.get("Status") or "").strip(),
                "quotes": quotes,
                "text": text,
                "related": None,
            }
        )
    return out


def _airtable_items() -> list[dict[str, Any]]:
    from airtable_client import AirtableClient

    client = AirtableClient()
    records = client.pending_table.all(formula="{Flags open} > 0")
    items: list[dict[str, Any]] = []
    for rec in records:
        try:
            items.extend(items_from_record(rec))
        except Exception:  # noqa: BLE001 - one bad row shouldn't hide the rest
            logger.exception("review: couldn't read flags on %s", rec.get("id"))
    items.sort(key=lambda it: (it["place"], it["billId"]))
    return items


SET_ASIDE = ("waiting", "deciding", "approved")


def set_aside_records() -> set[str]:
    """Records flagged as not belonging and not yet put back: out of every wave (G1)."""
    from review.db import connect

    with connect() as conn:
        marks = ",".join("?" * len(SET_ASIDE))
        return {r[0] for r in conn.execute(f"SELECT record_id FROM flags WHERE status IN ({marks})", SET_ASIDE)}


def all_items(*, refresh: bool = False, include_set_aside: bool = False) -> list[dict[str, Any]]:
    """Every open flagged field, ordered by wave, then state and bill. Documents flagged as not
    belonging are left out unless ``include_set_aside``."""
    items = _all_items(refresh=refresh)
    if include_set_aside:
        return items
    aside = set_aside_records()
    return [it for it in items if it["recordId"] not in aside] if aside else items


def _all_items(*, refresh: bool = False) -> list[dict[str, Any]]:
    source = config.wave_source()
    with _cache_lock:
        fresh = time.time() - _cache["at"] < _CACHE_TTL_SECONDS
        if _cache["items"] is not None and fresh and not refresh and _cache.get("source") == source:
            return _cache["items"]
    if source == "fixture":
        from review.fixtures import fixture_items

        items = fixture_items()
    else:
        try:
            items = _airtable_items()
        except Exception:  # noqa: BLE001
            logger.exception("review: couldn't load flagged fields from Airtable")
            with _cache_lock:
                if _cache["items"] is not None:
                    return _cache["items"]
            items = []
    order = {w: i for i, w in enumerate(WAVE_ORDER)}
    items.sort(key=lambda it: order.get(it["wave"], 99))  # stable: keeps each source's bill order
    with _cache_lock:
        _cache.update(at=time.time(), items=items, source=source)
    return items


def clear_cache() -> None:
    with _cache_lock:
        _cache.update(at=0.0, items=None)


def item_by_id(item_id: str, *, include_set_aside: bool = False) -> dict[str, Any] | None:
    for it in all_items(include_set_aside=include_set_aside):
        if it["itemId"] == item_id:
            return it
    return None


def waves_with_items(items: list[dict[str, Any]] | None = None) -> list[str]:
    present = {it["wave"] for it in (items if items is not None else all_items())}
    return [w for w in WAVE_ORDER if w in present]
