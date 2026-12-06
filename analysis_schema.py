import ast
import re
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class EvalAnswer(str, Enum):
    YES = "Yes"
    NO = "No"
    SOMEWHAT = "Somewhat"


class DocumentType(str, Enum):
    """S1: what kind of document this is — lets the pipeline (and pros/cons, G7)
    judge a resource page or press release as an implementation of something else,
    rather than as if it were the law itself."""

    BILL = "bill"
    RESOLUTION = "resolution"
    EXECUTIVE_ORDER = "executive_order"
    PROCLAMATION = "proclamation"
    PRESS_RELEASE = "press_release"
    RESOURCE_PAGE = "resource_page"
    PLAN = "plan"
    REPORT = "report"
    OTHER = "other"


class InstrumentRelationship(str, Enum):
    IMPLEMENTS = "implements"
    FUNDS = "funds"
    AMENDS = "amends"
    REFERENCES = "references"
    URGES = "urges"


class FoundIn(str, Enum):
    PRIMARY = "primary"
    RELATED = "related"


class InstrumentKind(str, Enum):
    """§1b: only ``law_or_eo`` is a legal mandate whose requirements can be checked
    (S2). Everything else is lineage context, never a compliance target."""

    LAW_OR_EO = "law_or_eo"
    ADMINISTRATIVE = "administrative"
    PLAN = "plan"
    MEMORIAL = "memorial"
    AMENDED_STATUTE = "amended_statute"
    COMPANION = "companion"
    PROPOSED_BILL = "proposed_bill"
    CITED = "cited"


class AuthorizingInstrument(BaseModel):
    """S1: a named parent law/EO/task force this document cites, funds, implements,
    amends, or urges — never invented (see the ``name_or_cite_must_appear`` validator
    on ``BillAnalysis``, which drops any instrument not actually present in the
    primary or related text)."""

    name: str
    cite: str = ""
    relationship: InstrumentRelationship = InstrumentRelationship.REFERENCES
    found_in: FoundIn = FoundIn.PRIMARY
    kind: InstrumentKind = InstrumentKind.CITED

    @field_validator("kind", mode="before")
    @classmethod
    def normalize_kind(cls, value):
        text = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
        if text in ("law", "eo", "statute", "executive_order", "law_or_executive_order"):
            text = "law_or_eo"
        try:
            return InstrumentKind(text)
        except ValueError:
            return InstrumentKind.CITED

    @field_validator("relationship", mode="before")
    @classmethod
    def normalize_relationship(cls, value):
        text = str(value or "").strip().lower()
        try:
            return InstrumentRelationship(text)
        except ValueError:
            return InstrumentRelationship.REFERENCES

    @field_validator("found_in", mode="before")
    @classmethod
    def normalize_found_in(cls, value):
        text = str(value or "").strip().lower()
        try:
            return FoundIn(text)
        except ValueError:
            return FoundIn.PRIMARY


class RequirementStatus(str, Enum):
    """S2: a child document's compliance with one of its parent instrument's
    requirements — never 'the agency is not complying' (rubric §1.3), only whether
    evidence was identified in the searched sources."""

    MET = "met"
    NOT_IDENTIFIED = "not_identified"
    NOT_YET_DUE = "not_yet_due"


class ParentRequirementFinding(BaseModel):
    """S2: one parent-law requirement check. ``requirement_quote`` must be verbatim
    from the registry's stored parent text; ``evidence_quote`` (if any) must be
    verbatim from the child document or a related implementation document — never
    paraphrased, never fabricated."""

    instrument: str
    requirement_quote: str
    status: RequirementStatus = RequirementStatus.NOT_IDENTIFIED
    evidence_quote: str = ""
    sources_searched: List[str] = Field(default_factory=list)

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, value):
        text = str(value or "").strip().lower()
        try:
            return RequirementStatus(text)
        except ValueError:
            return RequirementStatus.NOT_IDENTIFIED


class BillAnalysis(BaseModel):
    summary: str = Field(..., max_length=4000)
    gender_inclusive_eval: EvalAnswer
    gender_inclusive_expl: str = ""
    mechanisms_eval: EvalAnswer
    mechanisms_expl: List[str] = Field(default_factory=list)
    prevention_efforts_eval: EvalAnswer
    prevention_efforts_expl: List[str] = Field(default_factory=list)
    centering_indigenous_voices_eval: EvalAnswer
    centering_indigenous_voices_expl: str = ""
    survivor_relative_input_eval: EvalAnswer
    survivor_relative_input_expl: str = ""
    # None = not assessed (older analyses, or the model skipped it). Never read as No.
    indigenous_representation_eval: Optional[EvalAnswer] = None
    indigenous_representation_expl: str = ""
    categories: List[str] = Field(default_factory=list)
    document_type: DocumentType = DocumentType.OTHER
    authorizing_instruments: List[AuthorizingInstrument] = Field(default_factory=list)
    # S2: computed deterministically in analysis_validator, not LLM-populated —
    # see compute_parent_requirement_findings.
    parent_requirement_findings: List[ParentRequirementFinding] = Field(default_factory=list)

    @field_validator("document_type", mode="before")
    @classmethod
    def normalize_document_type(cls, value):
        # The schema shows the choices as a list, so the model often answers ["bill"].
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        text = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
        try:
            return DocumentType(text)
        except ValueError:
            return DocumentType.OTHER

    @field_validator("authorizing_instruments", mode="before")
    @classmethod
    def normalize_authorizing_instruments(cls, value):
        if value is None:
            return []
        if isinstance(value, dict):
            # §1b split shape from the LLM: {"law_or_eo": [...], "other": [...]}
            merged = []
            for key, items in value.items():
                for item in items if isinstance(items, list) else []:
                    if isinstance(item, str):
                        item = {"name": item}
                    if isinstance(item, dict):
                        item = dict(item)
                        item.setdefault("kind", "law_or_eo" if key == "law_or_eo" else "cited")
                        merged.append(item)
            value = merged
        if not isinstance(value, list):
            return []
        out = []
        for item in value:
            if isinstance(item, dict) and str(item.get("name") or "").strip():
                out.append(item)
            elif isinstance(item, str) and item.strip():
                out.append({"name": item.strip()})
        return out

    @field_validator(
        "gender_inclusive_eval",
        "mechanisms_eval",
        "prevention_efforts_eval",
        "centering_indigenous_voices_eval",
        "survivor_relative_input_eval",
        mode="before",
    )
    @classmethod
    def normalize_eval(cls, value):
        if value is None:
            return EvalAnswer.NO
        text = str(value).strip().rstrip(".")
        lowered = text.lower()
        if lowered == "yes":
            return EvalAnswer.YES
        if lowered == "somewhat":
            return EvalAnswer.SOMEWHAT
        return EvalAnswer.NO

    @field_validator("indigenous_representation_eval", mode="before")
    @classmethod
    def normalize_representation(cls, value):
        text = str(value or "").strip().rstrip(".").lower()
        if not text:
            return None
        if text == "somewhat":
            return EvalAnswer.SOMEWHAT
        return EvalAnswer.YES if text == "yes" else EvalAnswer.NO

    @field_validator("mechanisms_expl", "prevention_efforts_expl", mode="before")
    @classmethod
    def normalize_quote_lists(cls, value):
        if value is None or value == "" or value == "No":
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        text = str(value).strip()
        if not text or text.lower() == "no":
            return []
        parts = re.split(r"\n\s*\d+[\.\)]\s*", text)
        items = [p.strip() for p in parts if p.strip()]
        return items if len(items) > 1 else [text]

    @field_validator("categories", mode="before")
    @classmethod
    def normalize_categories(cls, value):
        if value is None:
            return []
        if isinstance(value, list):
            raw = value
        else:
            text = str(value).strip()
            raw = None
            if text.startswith("[") and text.endswith("]"):
                # Python list repr, e.g. "['Day of Recognition', 'US Law Enforcement']"
                try:
                    parsed = ast.literal_eval(text)
                except (ValueError, SyntaxError):
                    parsed = None
                if isinstance(parsed, (list, tuple)):
                    raw = [str(part).strip() for part in parsed]
            if raw is None:
                raw = [part.strip() for part in text.split(",")]
        return [part for part in raw if part]


_LEADING_NUMERAL = re.compile(r"^\s*(?:\d+[.)]\s+)+")


def strip_list_numbering(item: str) -> str:
    """Remove leading list numerals (e.g. ``1. 1. text`` -> ``text``).

    Numbering is added at render time by ``format_numbered_list``; items that
    already carry a numeral would otherwise render as ``1. 1. text``.
    """
    return _LEADING_NUMERAL.sub("", str(item or "")).strip()


class ProsConsResult(BaseModel):
    uic_pros: List[str] = Field(default_factory=list)
    uic_cons: List[str] = Field(default_factory=list)

    @field_validator("uic_pros", "uic_cons", mode="before")
    @classmethod
    def normalize_lists(cls, value):
        if value is None:
            return []
        if isinstance(value, list):
            cleaned = [strip_list_numbering(item) for item in value]
            return [item for item in cleaned if item]
        text = str(value).strip()
        parts = re.split(r"\n\s*\d+[\.\)]\s*", text)
        items = [strip_list_numbering(p) for p in parts]
        items = [p for p in items if p]
        return items if len(items) > 1 else ([strip_list_numbering(text)] if text else [])


class MMIPRelevanceResult(BaseModel):
    is_mmip: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = ""
    primary_subject: str = ""

    @field_validator("confidence", mode="before")
    @classmethod
    def normalize_confidence(cls, value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @field_validator("is_mmip", mode="before")
    @classmethod
    def normalize_is_mmip(cls, value):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        return text in ("true", "yes", "1")


class GovMetadata(BaseModel):
    state: str
    title: str
    bill_number: str = ""
    # G9: the instrument THIS document implements/funds/amends (e.g. "HB278",
    # "EO14053"), kept separate from ``bill_number`` — the document's own number,
    # if it has one. Dedup keys on (state, bill_number); conflating the two made an
    # implementation page collide with the bill it implements (NM SJM2 vs. the NM DOJ
    # page implementing it — see GOLD_SET.md entry 24).
    implements: str = ""
    chamber: str = "Executive"
    chamber_details: str = ""
    session_title: str = ""
    last_updated: str = ""
    sponsors_raw: str = ""

    @field_validator("state", mode="before")
    @classmethod
    def normalize_state(cls, value):
        text = str(value or "").strip()
        if text.lower() == "national":
            return "National"
        return text.upper() if len(text) <= 3 else text
