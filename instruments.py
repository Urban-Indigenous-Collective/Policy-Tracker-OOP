"""Human-written, version-controlled registry of named MMIP parent laws/EOs/initiatives.

G4: the analysis pipeline used to recognize only 3 hard-coded named laws, one level
deep, and only when an implement/amend/fund verb sat next to the name ("Consistent
with Savanna's Act" never triggered it). This module replaces that curated list with
``data/instruments.json`` — every instrument in the registry is matched by alias/cite
with no verb requirement, and ``resolve_parents`` follows ``parents`` chains (law -> EO
-> initiative) up to a bounded depth. Verbs are used only to *label* the relationship
(see ``relationship_for_mention``), never to gate whether context is fetched at all.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_REGISTRY_PATH = Path(__file__).parent / "data" / "instruments.json"

_RELATIONSHIP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "implements",
        re.compile(
            r"\bimplement(?:s|ing|ation)?\b|\bas\s+(?:provided|established|created)\s+(?:in|by|under)\b|"
            r"\bpursuant\s+to\b|\bin\s+accordance\s+with\b|\bcarry(?:ing)?\s+out\b",
            re.I,
        ),
    ),
    ("amends", re.compile(r"\bamend(?:s|ing|ment)?\b", re.I)),
    (
        "funds",
        re.compile(
            r"\bappropriat(?:e|es|ed|ing|ion)\b|\bfund(?:s|ing)?\s+(?:for|to)\b", re.I
        ),
    ),
    ("urges", re.compile(r"\burg(?:e|es|ing|ed)\b|\brequest(?:s|ing|ed)?\b", re.I)),
)

# How far past the matched alias to look for a relationship verb, in characters,
# on either side of the match.
_RELATIONSHIP_WINDOW = 80


@dataclass(frozen=True)
class Requirement:
    summary: str = ""
    quote: str = ""
    verify_quote: bool = True
    kind: str = ""
    due: str | None = None


@dataclass(frozen=True)
class Instrument:
    id: str
    name: str
    short_label: str
    aliases: tuple[str, ...]
    jurisdiction: str
    type: str
    cite: str
    status: str
    established: str
    requirements: tuple[Requirement, ...]
    parents: tuple[str, ...]
    source_url: str
    confirmed: bool
    # §1b: law_or_eo | administrative | plan | memorial | amended_statute |
    # companion | cited. Only law_or_eo carries checkable requirements (S2).
    kind: str = "cited"
    # Wording copied from the law itself (membership, consultation, input, duties), so
    # the analysis does not depend on the human-written summary having mentioned it.
    text_excerpts: tuple[str, ...] = ()
    # Names too generic to trust on their own ("task force on missing and murdered
    # indigenous women"): they match only a document from this instrument's own state.
    state_aliases: tuple[str, ...] = ()


def _compile_alias_pattern(alias: str) -> re.Pattern[str] | None:
    alias = (alias or "").strip()
    if not alias:
        return None
    escaped = re.escape(alias)
    # Tolerate curly vs. straight apostrophes and flexible internal whitespace
    # ("Savanna's Act" must match "Savanna’s Act" and extra wrapped-text spaces).
    # re.escape doesn't backslash a plain apostrophe, so match it literally.
    escaped = escaped.replace("'", "['’]").replace(r"\ ", r"\s+")
    try:
        return re.compile(rf"\b{escaped}\b", re.I)
    except re.error:
        return None


class InstrumentRegistry:
    """Loads ``data/instruments.json`` and resolves mentions/parent chains."""

    def __init__(self, path: Path | str | None = None):
        # Docker mounts the discovery_data volume over /app/data, which hides the
        # tracked data/instruments.json; INSTRUMENTS_REGISTRY_PATH points elsewhere.
        override = os.getenv("INSTRUMENTS_REGISTRY_PATH", "").strip()
        self.path = Path(path) if path else Path(override) if override else DEFAULT_REGISTRY_PATH
        self._instruments: dict[str, Instrument] = {}
        # (instrument_id, compiled alias pattern), in file order, for stable matching.
        self._patterns: list[tuple[str, re.Pattern[str]]] = []
        self._state_patterns: list[tuple[str, re.Pattern[str]]] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, list):
            return
        for entry in raw:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            inst = Instrument(
                id=str(entry["id"]),
                name=str(entry.get("name") or ""),
                short_label=str(entry.get("short_label") or entry.get("name") or ""),
                aliases=tuple(str(a) for a in (entry.get("aliases") or []) if str(a).strip()),
                jurisdiction=str(entry.get("jurisdiction") or ""),
                type=str(entry.get("type") or ""),
                cite=str(entry.get("cite") or ""),
                status=str(entry.get("status") or ""),
                established=str(entry.get("established") or ""),
                requirements=tuple(
                    Requirement(
                        summary=str(r.get("summary") or ""),
                        quote=str(r.get("quote") or ""),
                        verify_quote=bool(r.get("verify_quote", True)),
                        kind=str(r.get("kind") or ""),
                        due=r.get("due"),
                    )
                    for r in (entry.get("requirements") or [])
                    if isinstance(r, dict)
                ),
                parents=tuple(str(p) for p in (entry.get("parents") or []) if str(p).strip()),
                source_url=str(entry.get("source_url") or ""),
                confirmed=bool(entry.get("confirmed", False)),
                kind=str(entry.get("kind") or "cited"),
                text_excerpts=tuple(
                    str(x.get("quote") or "").strip()
                    for x in (entry.get("text_excerpts") or [])
                    if isinstance(x, dict) and str(x.get("quote") or "").strip()
                ),
                state_aliases=tuple(str(a) for a in (entry.get("state_aliases") or []) if str(a).strip()),
            )
            self._instruments[inst.id] = inst
            seen_aliases: set[str] = set()
            for alias in (*inst.aliases, inst.name, inst.short_label):
                key = alias.strip().lower()
                if not key or key in seen_aliases:
                    continue
                seen_aliases.add(key)
                pattern = _compile_alias_pattern(alias)
                if pattern is not None:
                    self._patterns.append((inst.id, pattern))
            for alias in inst.state_aliases:
                pattern = _compile_alias_pattern(alias)
                if pattern is not None:
                    self._state_patterns.append((inst.id, pattern))

    def __len__(self) -> int:
        return len(self._instruments)

    def get(self, instrument_id: str) -> Instrument | None:
        return self._instruments.get(instrument_id)

    def all(self) -> list[Instrument]:
        return list(self._instruments.values())

    def find_mentions(self, text: str, *, state: str | None = None) -> list[Instrument]:
        """Registry instruments named in ``text`` by alias or cite, no verb required.

        Stable order (registry file order), deduplicated — an instrument with several
        matching aliases is returned once. ``state_aliases`` count only when ``state``
        (the document's two-letter state) is the instrument's own.
        """
        blob = text or ""
        if not blob.strip():
            return []
        seen: set[str] = set()
        found: list[Instrument] = []
        code = (state or "").strip().upper()
        local = [p for p in self._state_patterns if code and self._instruments[p[0]].jurisdiction.upper() == code]
        for inst_id, pattern in (*self._patterns, *local):
            if inst_id in seen:
                continue
            if pattern.search(blob):
                seen.add(inst_id)
                found.append(self._instruments[inst_id])
        return found

    def resolve_parents(self, instrument: Instrument, *, max_depth: int = 2) -> list[Instrument]:
        """Walk ``parents`` up to ``max_depth`` levels; stable order, no cycles/dupes."""
        out: list[Instrument] = []
        seen = {instrument.id}
        frontier = [instrument]
        for _ in range(max_depth):
            next_frontier: list[Instrument] = []
            for inst in frontier:
                for parent_id in inst.parents:
                    if parent_id in seen:
                        continue
                    parent = self._instruments.get(parent_id)
                    if parent is None:
                        continue
                    seen.add(parent_id)
                    out.append(parent)
                    next_frontier.append(parent)
            frontier = next_frontier
            if not frontier:
                break
        return out

    def resolve_with_parents(
        self, text: str, *, max_depth: int = 2, state: str | None = None
    ) -> list[Instrument]:
        """``find_mentions`` plus each mention's resolved parent chain, deduplicated."""
        mentions = self.find_mentions(text, state=state)
        out: list[Instrument] = list(mentions)
        seen = {inst.id for inst in mentions}
        for inst in mentions:
            for parent in self.resolve_parents(inst, max_depth=max_depth):
                if parent.id not in seen:
                    seen.add(parent.id)
                    out.append(parent)
        return out


def relationship_for_mention(text: str, alias: str) -> str:
    """Label the relationship near an alias mention using a verb window — never gates
    whether context is fetched (that's ``find_mentions``); only describes what was found.
    """
    pattern = _compile_alias_pattern(alias)
    if pattern is None:
        return "references"
    match = pattern.search(text or "")
    if not match:
        return "references"
    window = text[
        max(0, match.start() - _RELATIONSHIP_WINDOW) : match.end() + _RELATIONSHIP_WINDOW
    ]
    for label, verb_pattern in _RELATIONSHIP_PATTERNS:
        if verb_pattern.search(window):
            return label
    return "references"


_default_registry: InstrumentRegistry | None = None


def get_instrument_registry() -> InstrumentRegistry:
    global _default_registry
    if _default_registry is None:
        _default_registry = InstrumentRegistry()
    return _default_registry


def reset_instrument_registry_cache() -> None:
    """Test hook: force the next ``get_instrument_registry()`` to reload from disk."""
    global _default_registry
    _default_registry = None
