import re
from typing import List, Optional, Tuple

from analysis_schema import (
    BillAnalysis,
    EvalAnswer,
    GovMetadata,
    MMIPRelevanceResult,
    ProsConsResult,
    strip_list_numbering,
)
from constants import ALLOWED_CATEGORIES
from quote_repair import find_best_source_span, normalize_for_match, repair_quote_list


PREAMBLE_PATTERNS = [
    re.compile(r"^here is (a |an )?", re.IGNORECASE),
    re.compile(r"^the following ", re.IGNORECASE),
]


_HEADING_KEYWORD = re.compile(
    r"^(objective|goal|strategy|section|article|part|chapter|title|appendix|subcommittee)"
    r"\s+[\w.\-]+\b",
    re.IGNORECASE,
)
_ENUM_PREFIX = re.compile(r"^\(?[0-9a-z]{1,3}(?:[.)]\s*\d*\)?)?[.)]?\s+", re.IGNORECASE)
_SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with"}
_MAX_ADDED_CONTENT_TOKENS = 6


def collapse_whitespace(text: str) -> str:
    """Join PDF-wrapped lines inside one list item; numbered lists use \\n as the separator."""
    return re.sub(r"\s+", " ", text or "").strip()


def is_heading_only(text: str) -> bool:
    """True for section/objective headings captured as if they were quotes."""
    flat = collapse_whitespace(text)
    if not flat or flat[-1] in ".;:!?":
        return False
    words = flat.split()
    if len(words) > 20:
        return False
    if _HEADING_KEYWORD.match(flat):
        return True
    content = [w for w in words if w.lower().strip(",") not in _SMALL_WORDS and w[:1].isalpha()]
    if len(content) < 3:
        return False
    titled = sum(1 for w in content if w[:1].isupper())
    return titled / len(content) >= 0.85


def _stem_tokens(text: str) -> set:
    body = _ENUM_PREFIX.sub("", normalize_for_match(text))
    tokens = set()
    for tok in re.findall(r"[a-z0-9]+", body):
        for suffix in ("ing", "es", "s", "e"):
            if len(tok) > 4 and tok.endswith(suffix):
                tok = tok[: -len(suffix)]
                break
        tokens.add(tok)
    return tokens


def _is_near_duplicate(a: str, b: str) -> bool:
    na, nb = normalize_for_match(a), normalize_for_match(b)
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = _stem_tokens(a), _stem_tokens(b)
    if not ta or not tb:
        return False
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(short & long_) / len(short) < 0.85:
        return False
    # Same core text; it's only a duplicate if the longer item adds little new
    # content (a restated recommendation), not a rationale or elaboration.
    added = {t for t in long_ - short if t not in _SMALL_WORDS and len(t) > 2}
    return len(added) <= _MAX_ADDED_CONTENT_TOKENS


def clean_quote_list(quotes: List[str]) -> Tuple[List[str], List[str]]:
    """Collapse wrapped lines, drop heading-only items and near-duplicates.

    Returns (cleaned, notes). Earlier items win, except an exact-containment
    duplicate keeps the longer text so no quoted content is lost.
    """
    cleaned: List[str] = []
    notes: List[str] = []
    for quote in quotes or []:
        flat = collapse_whitespace(quote)
        if not flat:
            continue
        if is_heading_only(flat):
            notes.append(f"dropped heading {flat[:60]!r}")
            continue
        dup_index = next((i for i, kept in enumerate(cleaned) if _is_near_duplicate(kept, flat)), None)
        if dup_index is not None:
            kept = cleaned[dup_index]
            nk, nf = normalize_for_match(kept), normalize_for_match(flat)
            if nk in nf and len(nf) > len(nk):
                cleaned[dup_index] = flat
            notes.append(f"dropped duplicate {flat[:60]!r}")
            continue
        cleaned.append(flat)
    return cleaned, notes


def strip_preamble(text: str) -> str:
    cleaned = text.strip()
    for pattern in PREAMBLE_PATTERNS:
        cleaned = pattern.sub("", cleaned).strip()
    return cleaned


def normalize_expl_for_eval(eval_value: EvalAnswer, expl: str) -> str:
    if eval_value == EvalAnswer.NO:
        return "No"
    if eval_value == EvalAnswer.SOMEWHAT and not expl.strip():
        return "Somewhat"
    return strip_preamble(expl).strip()


def apply_expanded_framing_fix(analysis: BillAnalysis, *texts: str) -> List[str]:
    """Upgrade gender_inclusive to Yes when the text uses framing past women-only."""
    from analysis_context import expanded_gender_framing

    if analysis.gender_inclusive_eval == EvalAnswer.YES:
        return []
    phrase = expanded_gender_framing(*texts)
    if not phrase:
        return []
    analysis.gender_inclusive_eval = EvalAnswer.YES
    analysis.gender_inclusive_expl = (
        f"Uses '{phrase}' framing, which expands past women-only language and is "
        "treated as gender-inclusive."
    )
    return [f"gender_inclusive: upgraded to Yes for '{phrase}' framing"]


def quote_in_source(quote: str, source_text: str) -> bool:
    quote_norm = normalize_for_match(quote)
    source_norm = normalize_for_match(source_text)
    if not quote_norm:
        return True
    if quote_norm in source_norm:
        return True
    if len(quote_norm) < 20:
        return quote_norm in source_norm
    # Allow partial match for long quotes (leading word window).
    words = quote_norm.split()
    window = " ".join(words[: min(len(words), 12)])
    if window in source_norm or quote_norm[:120] in source_norm:
        return True
    # Final fallback: fuzzy anchor must succeed at repair threshold.
    return find_best_source_span(quote, source_text) is not None


def validate_quotes(quotes: List[str], source_text: str, field_name: str) -> List[str]:
    errors = []
    for i, quote in enumerate(quotes):
        if quote and not quote_in_source(quote, source_text):
            errors.append(f"{field_name}[{i}] quote not found in source text")
    return errors


def validate_categories(categories: List[str]) -> List[str]:
    errors = []
    allowed = {c.lower(): c for c in ALLOWED_CATEGORIES}
    for cat in categories:
        if cat.lower() not in allowed:
            errors.append(f"Invalid category: {cat}")
    return errors


def _repair_eval_quotes(
    analysis: BillAnalysis,
    source_text: str,
) -> List[str]:
    """Anchor quote lists to verbatim source spans; return repair warnings."""
    repair_warnings: List[str] = []

    if analysis.mechanisms_eval == EvalAnswer.YES and analysis.mechanisms_expl:
        repaired, unanchored = repair_quote_list(analysis.mechanisms_expl, source_text)
        analysis.mechanisms_expl = repaired
        repair_warnings.extend(f"mechanisms_expl: {w}" for w in unanchored)

    if analysis.prevention_efforts_eval == EvalAnswer.YES and analysis.prevention_efforts_expl:
        repaired, unanchored = repair_quote_list(analysis.prevention_efforts_expl, source_text)
        analysis.prevention_efforts_expl = repaired
        repair_warnings.extend(f"prevention_efforts_expl: {w}" for w in unanchored)

    return repair_warnings


def _should_warn_eval_expl_mismatch(adj, *, has_source: bool) -> bool:
    """Emit structural eval↔expl warnings only when adjudication finds a real contradiction."""
    if adj is not None:
        from eval_expl_adjudication import AdjudicationAction

        return adj.action != AdjudicationAction.NONE
    return not has_source


def _instrument_is_grounded(name: str, cite: str, *texts: str) -> bool:
    """S1 'do not invent' check: the instrument's name or cite must actually appear
    (normalized, substring) in the primary or related text — not just plausible-sounding."""
    haystacks = [normalize_for_match(t) for t in texts if t]
    for needle in (name, cite):
        candidate = normalize_for_match(needle or "")
        if candidate and any(candidate in haystack for haystack in haystacks):
            return True
    return False


def filter_invented_instruments(
    analysis: BillAnalysis, source_text: str, related_text: str = ""
) -> List[str]:
    """Drop any authorizing_instruments entry not grounded in primary/related text.

    S1: "Do not invent authorizing instruments absent from the provided text" is a
    system-prompt instruction the LLM can still ignore; this is the enforcement.
    """
    warnings: List[str] = []
    if not analysis.authorizing_instruments:
        return warnings
    kept = []
    for inst in analysis.authorizing_instruments:
        if _instrument_is_grounded(inst.name, inst.cite, source_text, related_text):
            kept.append(inst)
        else:
            warnings.append(
                f"authorizing_instruments: dropped invented instrument {inst.name!r} "
                "(not found in primary or related text)"
            )
    analysis.authorizing_instruments = kept
    return warnings


def compute_parent_requirement_findings(
    analysis: BillAnalysis,
    source_text: str,
    related_text: str = "",
    *,
    sources_searched: Optional[List[str]] = None,
) -> List[str]:
    """S2: for each grounded authorizing instrument with a *confirmed* registry
    requirement quote, record whether evidence of meeting it was found in the child
    document or related context.

    Deterministic substring/fuzzy matching only — this is a Phase 0 scaffold, not the
    LLM-driven compliance judgment Phase 3's independent re-derivation is meant to add.
    A registry requirement whose ``quote`` is empty or still flagged ``verify_quote``
    is skipped entirely: inventing a verbatim parent-law quote the registry itself
    hasn't confirmed would violate the "do not invent" rule this whole mechanism
    exists to enforce. Returns warnings; writes to ``analysis.parent_requirement_findings``.
    """
    from analysis_schema import ParentRequirementFinding
    from instruments import get_instrument_registry

    warnings: List[str] = []
    if not analysis.authorizing_instruments:
        return warnings

    registry = get_instrument_registry()
    by_label = {inst.short_label.strip().lower(): inst for inst in registry.all()}
    searched = list(sources_searched or ["primary document text", "related context"])
    combined_child_text = f"{source_text}\n{related_text}"

    findings: List[ParentRequirementFinding] = []
    seen: set[tuple[str, str]] = set()
    for inst_ref in analysis.authorizing_instruments:
        # §1b: only a legal parent (statute or EO) has requirements that can be
        # "not identified"; initiatives, plans, memorials etc. are context.
        if inst_ref.kind.value != "law_or_eo":
            continue
        registry_inst = by_label.get(inst_ref.name.strip().lower())
        if registry_inst is None or registry_inst.kind != "law_or_eo":
            continue
        for requirement in registry_inst.requirements:
            quote = (requirement.quote or "").strip()
            if not quote or requirement.verify_quote:
                continue
            key = (registry_inst.id, quote)
            if key in seen:
                continue
            seen.add(key)
            if quote_in_source(quote, combined_child_text):
                findings.append(
                    ParentRequirementFinding(
                        instrument=registry_inst.short_label,
                        requirement_quote=quote,
                        status="met",
                        evidence_quote=quote,
                        sources_searched=searched,
                    )
                )
            else:
                findings.append(
                    ParentRequirementFinding(
                        instrument=registry_inst.short_label,
                        requirement_quote=quote,
                        status="not_identified",
                        evidence_quote="",
                        sources_searched=searched,
                    )
                )
                warnings.append(
                    f"parent_requirement: {registry_inst.short_label} requirement not "
                    "identified in this document or the provided context"
                )
    analysis.parent_requirement_findings = findings
    return warnings


def validate_bill_analysis(
    data: dict,
    source_text: str,
    *,
    apply_eval_expl_fixes: bool = False,
    record_name: str = "",
    record_url: str = "",
    related_text: str = "",
) -> Tuple[BillAnalysis, List[str]]:
    warnings: List[str] = []
    try:
        analysis = BillAnalysis.model_validate(data)
    except Exception as exc:
        return None, [f"Schema validation failed: {exc}"]

    has_source = bool(source_text)
    # A quote may come from the document or from the parent law the Related context
    # describes (UIC: judge a child bill together with the parent it furthers).
    evidence_text = f"{source_text}\n{related_text}" if (related_text or "").strip() else source_text
    mech_adj = None
    prev_adj = None

    analysis.mechanisms_expl, _ = clean_quote_list(analysis.mechanisms_expl)
    analysis.prevention_efforts_expl, _ = clean_quote_list(analysis.prevention_efforts_expl)

    if has_source:
        warnings.extend(_repair_eval_quotes(analysis, evidence_text))

        from eval_expl_adjudication import adjudicate_eval_expl, apply_safe_fixes

        adj = adjudicate_eval_expl(
            analysis,
            evidence_text,
            name=record_name,
            url=record_url,
        )
        mech_adj = adj.mech
        prev_adj = adj.prev
        if apply_eval_expl_fixes and adj.has_contradiction:
            fixes = apply_safe_fixes(analysis, adj)
            warnings.extend(f"eval_expl_fix: {f}" for f in fixes)
            if any("flipped eval to Yes" in f for f in fixes):
                # Newly-Yes fields skipped quote anchoring above; anchor them now.
                warnings.extend(_repair_eval_quotes(analysis, evidence_text))

    if analysis.mechanisms_eval == EvalAnswer.YES:
        warnings.extend(validate_quotes(analysis.mechanisms_expl, evidence_text, "mechanisms_expl"))
    elif analysis.mechanisms_expl and _should_warn_eval_expl_mismatch(mech_adj, has_source=has_source):
        warnings.append("mechanisms_expl provided but mechanisms_eval is not Yes")

    if analysis.prevention_efforts_eval == EvalAnswer.YES:
        warnings.extend(
            validate_quotes(analysis.prevention_efforts_expl, evidence_text, "prevention_efforts_expl")
        )
    elif analysis.prevention_efforts_expl and _should_warn_eval_expl_mismatch(
        prev_adj, has_source=has_source
    ):
        warnings.append("prevention_efforts_expl provided but prevention_efforts_eval is not Yes")

    warnings.extend(validate_categories(analysis.categories))
    warnings.extend(apply_expanded_framing_fix(analysis, source_text))
    warnings.extend(filter_invented_instruments(analysis, source_text, related_text))

    analysis.gender_inclusive_expl = normalize_expl_for_eval(
        analysis.gender_inclusive_eval, analysis.gender_inclusive_expl
    )
    analysis.centering_indigenous_voices_expl = normalize_expl_for_eval(
        analysis.centering_indigenous_voices_eval, analysis.centering_indigenous_voices_expl
    )
    analysis.survivor_relative_input_expl = normalize_expl_for_eval(
        analysis.survivor_relative_input_eval, analysis.survivor_relative_input_expl
    )
    if analysis.indigenous_representation_eval is not None:
        analysis.indigenous_representation_expl = normalize_expl_for_eval(
            analysis.indigenous_representation_eval, analysis.indigenous_representation_expl
        )
    analysis.summary = strip_preamble(analysis.summary)

    return analysis, warnings


def validate_gov_metadata(data: dict) -> Tuple[GovMetadata, List[str]]:
    try:
        return GovMetadata.model_validate(data), []
    except Exception as exc:
        return None, [f"Metadata schema validation failed: {exc}"]


def validate_mmip_relevance(data: dict) -> Tuple[MMIPRelevanceResult, List[str]]:
    try:
        result = MMIPRelevanceResult.model_validate(data)
        result.rationale = strip_preamble(result.rationale)
        result.primary_subject = strip_preamble(result.primary_subject)
        return result, []
    except Exception as exc:
        return None, [f"MMIP relevance schema validation failed: {exc}"]


def validate_pros_cons(data: dict) -> Tuple[ProsConsResult, List[str]]:
    try:
        result = ProsConsResult.model_validate(data)
        result.uic_pros = [strip_preamble(item) for item in result.uic_pros]
        result.uic_cons = [strip_preamble(item) for item in result.uic_cons]
        leaked = [
            item for item in result.uic_pros + result.uic_cons if re.search(r"\b[a-z_]+_(?:eval|expl)\b", item)
        ]
        return result, ([f"pros/cons mention an internal field name: {leaked[0][:80]!r}"] if leaked else [])
    except Exception as exc:
        return None, [f"Pros/cons schema validation failed: {exc}"]


# --- Narrative vs. eval consistency -------------------------------------------
# Pros/cons and the summary are generated separately from the Yes/No evals and can
# contradict them (e.g. a con saying "not gender-inclusive" while the eval is Yes).
# These checks only warn: they can't tell which side is wrong, so a reviewer decides.

_NEGATION = re.compile(
    r"\b(not|no|lacks?|lacking|lack of|without|absence of|fails? to|does not|doesn't|"
    r"overlook\w*|insufficient|limited)\b",
    re.IGNORECASE,
)
_NEGATION_WINDOW = 60

_CLAIM_PATTERNS = {
    "gender_inclusive": (
        "Gender Inclusive Language?",
        "gender-inclusive",
        re.compile(r"\bgender[- ]inclusive\b", re.IGNORECASE),
    ),
    "centering_indigenous_voices": (
        "Centering of Indigenous Voices?",
        "centering Indigenous voices",
        re.compile(
            r"\bcent(?:er|re)(?:s|ing|ed)?\b[^.]{0,40}\b(?:indigenous|native|tribal)\b[^.]{0,20}\bvoices?\b"
            r"|\b(?:indigenous|native)[- ]led\b",
            re.IGNORECASE,
        ),
    ),
    "survivor_relative_input": (
        "Level of Survivor / Relative Input?",
        "survivor/relative input",
        re.compile(
            r"\b(?:survivors?|famil(?:y|ies)|relatives)\b[^.]{0,30}\b(?:input|perspectives?|lived experience|testimon\w*)\b"
            r"|\b(?:input|consult\w*|guided by|listen\w* to|testimon\w* from)\b[^.]{0,30}\b(?:survivors?|famil(?:y|ies)|relatives)\b"
            r"|\binclud\w*\s+(?:[\w,]+\s+){0,5}?(?:survivors?|famil(?:y|ies)|relatives)\b[^.]{0,40}\b(?:in|on)\s+(?:the\s+)?"
            r"(?:task force|committee|council|working group|board|subcommittees?)\b",
            re.IGNORECASE,
        ),
    ),
}


def _sentences(text: str) -> List[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text or "") if part.strip()]


def _claim_polarity(sentence: str, pattern: re.Pattern) -> Optional[bool]:
    """True = claims present, False = claims absent, None = no claim."""
    match = pattern.search(sentence)
    if not match:
        return None
    window = sentence[max(0, match.start() - _NEGATION_WINDOW) : match.end()]
    return not _NEGATION.search(window)


def find_narrative_conflicts(analysis: BillAnalysis, pros_cons: ProsConsResult) -> List[str]:
    sources = [("Summary", s) for s in _sentences(analysis.summary)]
    sources += [(f"UIC Pros #{i + 1}", t) for i, t in enumerate(pros_cons.uic_pros)]
    sources += [(f"UIC Cons #{i + 1}", t) for i, t in enumerate(pros_cons.uic_cons)]

    warnings: List[str] = []
    for attr, (field_label, claim_label, pattern) in _CLAIM_PATTERNS.items():
        eval_value = getattr(analysis, f"{attr}_eval")
        if eval_value == EvalAnswer.SOMEWHAT:
            continue
        for where, text in sources:
            polarity = _claim_polarity(text, pattern)
            if polarity is None:
                continue
            if polarity and eval_value == EvalAnswer.NO:
                warnings.append(
                    f"narrative_conflict: {where} claims {claim_label}, but {field_label} is No"
                )
            elif not polarity and eval_value == EvalAnswer.YES:
                warnings.append(
                    f"narrative_conflict: {where} says not {claim_label}, but {field_label} is Yes"
                )
    return warnings


def format_numbered_list(items: List[str]) -> str:
    if not items:
        return ""
    from document_processor import clean_extracted_legislative_text

    cleaned = [
        strip_list_numbering(collapse_whitespace(clean_extracted_legislative_text(item)))
        for item in items
    ]
    cleaned = [item for item in cleaned if item]
    return "\n".join(f"{i + 1}. {item}" for i, item in enumerate(cleaned))


def format_quote_list(items: List[str]) -> str:
    if not items:
        return "No"
    return format_numbered_list(items)


def analysis_to_compiled_fields(analysis: BillAnalysis, pros_cons: ProsConsResult, warnings: List[str]) -> dict:
    return {
        "chat_summary": analysis.summary,
        "gender_inclusive_eval": analysis.gender_inclusive_eval.value,
        "gender_inclusive_expl": analysis.gender_inclusive_expl,
        "mechanisms_eval": analysis.mechanisms_eval.value,
        "mechanisms_expl": format_quote_list(analysis.mechanisms_expl),
        "prevention_efforts_eval": analysis.prevention_efforts_eval.value,
        "prevention_efforts_expl": format_quote_list(analysis.prevention_efforts_expl),
        "centering_indigenous_voices_eval": analysis.centering_indigenous_voices_eval.value,
        "centering_indigenous_voices_expl": analysis.centering_indigenous_voices_expl,
        "survivor_relative_input_eval": analysis.survivor_relative_input_eval.value,
        "survivor_relative_input_expl": analysis.survivor_relative_input_expl,
        "indigenous_representation_eval": (
            analysis.indigenous_representation_eval.value
            if analysis.indigenous_representation_eval
            else ""
        ),
        "indigenous_representation_expl": analysis.indigenous_representation_expl,
        "categories_eval": ", ".join(analysis.categories),
        "uic_pros": format_numbered_list(pros_cons.uic_pros),
        "uic_cons": format_numbered_list(pros_cons.uic_cons),
        "validation_warnings": "; ".join(warnings) if warnings else "",
        # Not Airtable columns (parse_bill_object never maps them); read by the
        # eval/release tooling.
        "document_type": analysis.document_type.value,
        "authorizing_instruments": [i.model_dump(mode="json") for i in analysis.authorizing_instruments],
        "parent_requirement_findings": [
            f.model_dump(mode="json") for f in analysis.parent_requirement_findings
        ],
    }
