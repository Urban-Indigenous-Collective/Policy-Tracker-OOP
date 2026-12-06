import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Callable, Optional

from analysis_schema import BillAnalysis, EvalAnswer, ProsConsResult
from analysis_validator import (
    analysis_to_compiled_fields,
    find_narrative_conflicts,
    validate_bill_analysis,
    validate_gov_metadata,
    validate_pros_cons,
)
from constants import ALLOWED_CATEGORIES, EVAL_RUBRICS, GENDER_RUBRIC, PROMPT_VERSION_LABEL
from processing_log import log as plog
from titlecase import titlecase

logger = logging.getLogger(__name__)


def _apply_eval_expl_fixes_enabled() -> bool:
    """New analyses auto-apply safe eval<->expl fixes unless explicitly disabled.

    Separate from VALIDATION_REFRESH_APPLY_EVAL_EXPL_FIXES, which governs bulk
    rewrites of existing Pending rows.
    """
    raw = os.getenv("ANALYSIS_APPLY_EVAL_EXPL_FIXES", "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _validate_analysis_with_fixes(data: dict, source_text: str = "", related_text: str = ""):
    return validate_bill_analysis(
        data,
        source_text,
        apply_eval_expl_fixes=_apply_eval_expl_fixes_enabled(),
        related_text=related_text,
    )

ANALYSIS_SYSTEM = (
    "You are a precise legislative analyst for Urban Indigenous Collective. "
    "Return only valid JSON. Be accurate. "
    "For mechanisms_expl and prevention_efforts_expl you MUST copy verbatim substrings "
    "from the legislation or its Related context — do not paraphrase, summarize, or normalize punctuation. "
    "When the primary document is not itself a law, bill, EO, or binding memo "
    "(resource lists, clearinghouses, program pages, press pages, agency implementation "
    "materials), identify any authorizing legislation, executive order, task force, or "
    "response plan named in the primary text or Related context. State clearly "
    "in the summary that this document implements that instrument rather than being the "
    "instrument itself. Prefer the bill/EO number and official task-force name when given. "
    "When the primary bill appropriates for, amends, or implements a named prior law "
    "(e.g. Ida's Law, Savanna's Act) and Related context describes that parent law, "
    "name the parent law and its bill/cite in the summary and explain this bill in light "
    "of what the parent law already established — do not treat the trailer as inventing "
    "that program from scratch. "
    + GENDER_RUBRIC + " " + EVAL_RUBRICS + " "
    "Do not invent authorizing instruments absent from the provided text. "
    "Classify document_type as exactly one of: bill, resolution, executive_order, "
    "proclamation, press_release, resource_page, plan, report, other. "
    "List every authorizing_instruments entry you name in the summary (and any others "
    "named in the primary or Related text) as {name, cite, relationship, found_in, kind}, "
    "where relationship is exactly one of implements, funds, amends, references, urges, "
    "and found_in is primary or related. kind separates a legal parent from context: "
    "law_or_eo ONLY for a statute or executive order this document carries out (give the "
    "pinpoint cite when stated); administrative for an AG/DOJ initiative, directive or "
    "program; plan for a plan or task-force recommendation; memorial for a memorial or "
    "resolution; amended_statute for a statute this bill amends; companion for a related "
    "or earlier bill; cited for anything else merely mentioned. A bill that creates its "
    "own program does not carry out a law — list nothing as law_or_eo for it. Every "
    "name/cite must be copied from the provided text — never invent one."
)

QUOTE_EXTRACT_SYSTEM = (
    "You extract verbatim supporting quotes from legislation. "
    "Return only valid JSON. Each quote must be copied character-for-character from the "
    "provided legislation text — never paraphrase."
)

METADATA_SYSTEM = (
    "You extract structured metadata from government documents. "
    "Return only valid JSON. Use ONLY facts explicitly stated in the document text "
    "or labeled Related program context. "
    "If the date, sponsor, chamber action, or session/administration is not stated "
    "in the text, return an empty string for that field. Do not infer governors, "
    "proclamations, or annual observance dates from the title or URL alone. "
    "bill_number is ONLY this document's own bill/EO/docket number, if it has one — "
    "leave it empty when this page is not itself a bill or EO (a resource page, "
    "clearinghouse, memo, or press release usually has none). "
    "When the primary page implements, funds, or amends a named bill/EO/task force "
    "named in the primary text or Related context, put that instrument's bill or EO "
    "number in the separate implements field (e.g. HB278, EO14053) — never in "
    "bill_number. Dedup and the site display key off bill_number, so writing the "
    "parent's number there makes this page collide with the parent bill's own record."
)

PROS_CONS_SYSTEM = (
    "You summarize pros and cons of legislation for UIC. "
    "Return only valid JSON with numbered-list items as string arrays. No markdown preamble. "
    "Stay consistent with the eval values you are given: when an eval is Yes, do not list "
    "its absence as a con; when an eval is No, do not claim it as a pro. "
    "G7: you are given document_type and authorizing_instruments, plus the source excerpt "
    "and related context. Evaluate the document relative to its role — a resource page, "
    "press release, or plan (document_type != bill/resolution) implements or funds the "
    "instrument(s) in authorizing_instruments; it is not itself a bill, and its pros/cons "
    "must not fault it for lacking something its parent instrument already provides or "
    "that is out of scope for a document of this type. A parent-requirement gap, if "
    "stated as a con, must be phrased as: '<Instrument> requires [quote]. No such "
    "mechanism was identified in this document or the provided context.' — never as a "
    "claim that the agency is non-compliant. "
    "Write the pros and cons as one whole evaluation built from the answers you are given "
    "and, above all, the document's likely efficacy and impact: is it binding or only "
    "symbolic, does it fund or only authorize, is anyone accountable through reports or "
    "deadlines, and how far does it reach. When the document implements, funds or "
    "strengthens a parent law or order (for example Savanna's Act), say so as a pro and "
    "explain how it makes that law more effective. Every eval answered No or Somewhat "
    "gets one line in the cons; 'does not include X' is allowed as a con. Speculation "
    "such as 'may limit' is allowed only when tied to something the document actually "
    "says. An Indigenous sponsor may be a pro. Never write field names such as "
    "gender_inclusive_eval in the text."
)

ANALYSIS_SCHEMA = {
    "summary": (
        "string, max 5 sentences; if not a law/EO itself or if implementing/funding "
        "a named prior law, name the authorizing bill/EO/task force/response plan "
        "or parent named law (with bill cite when Related context provides it)"
    ),
    "gender_inclusive_eval": (
        "Yes | No | Somewhat; Yes when framing is expanded past women-only (Persons, "
        "People, Relatives, Women and Relatives, Two-Spirit/LGBTQ); No when women-only"
    ),
    "gender_inclusive_expl": "string (when Yes, cite the expanded framing used)",
    "mechanisms_eval": "Yes | No",
    "mechanisms_expl": ["verbatim copy-paste substrings from legislation when Yes, else []"],
    "prevention_efforts_eval": "Yes | No",
    "prevention_efforts_expl": ["verbatim copy-paste substrings from legislation when Yes, else []"],
    "centering_indigenous_voices_eval": "Yes | No | Somewhat",
    "centering_indigenous_voices_expl": "string",
    "survivor_relative_input_eval": "Yes | No | Somewhat",
    "survivor_relative_input_expl": "string",
    "indigenous_representation_eval": "Yes | No | Somewhat",
    "indigenous_representation_expl": "string (when Yes, quote the text that creates the seat; when Somewhat, quote it and say why it is not guaranteed)",
    "categories": ALLOWED_CATEGORIES,
    "document_type": [
        "bill",
        "resolution",
        "executive_order",
        "proclamation",
        "press_release",
        "resource_page",
        "plan",
        "report",
        "other",
    ],
    "authorizing_instruments": [
        {
            "name": "instrument name/number copied from the text, e.g. HB278 or EO14053",
            "cite": "statute/EO cite if given, else empty",
            "relationship": "implements | funds | amends | references | urges",
            "found_in": "primary | related",
            "kind": "law_or_eo | administrative | plan | memorial | amended_statute | companion | cited",
        }
    ],
}

METADATA_SCHEMA = {
    "state": "state initials e.g. NY, CT, or National",
    "title": "exact document title from source",
    "bill_number": "this document's OWN number only, e.g. EO14053, DOJ24-570, or empty",
    "implements": "the parent instrument this page implements/funds/amends, e.g. HB278, EO14053, or empty",
    "chamber": "Executive, House, Senate, or department name",
    "chamber_details": "date and action string",
    "session_title": "administration or session label",
    "last_updated": "YYYY-MM-DD",
    "sponsors_raw": "comma-separated sponsor list",
}


def _compute_prompt_hash() -> str:
    """S3: hash every prompt/schema string so an edited prompt busts the LLM result
    cache even when nobody remembers to bump ``PROMPT_VERSION_LABEL``."""
    raw = "\x1e".join(
        [
            ANALYSIS_SYSTEM,
            QUOTE_EXTRACT_SYSTEM,
            METADATA_SYSTEM,
            PROS_CONS_SYSTEM,
            json.dumps(ANALYSIS_SCHEMA, sort_keys=True),
            json.dumps(METADATA_SCHEMA, sort_keys=True),
            json.dumps(ALLOWED_CATEGORIES, sort_keys=True),
        ]
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


# S3: the human label is a prefix, kept for readability in cache file names and logs;
# the hash suffix is what actually busts the cache on any prompt/schema edit.
PROMPT_VERSION = f"{PROMPT_VERSION_LABEL}-{_compute_prompt_hash()}"


class BillAnalyzer:
    def __init__(self, llm_provider, cache_dir=None):
        self.llm = llm_provider
        self.cache_dir = Path(cache_dir or os.getenv("LLM_CACHE_DIR", "cache"))
        self.cache_enabled = os.getenv("LLM_CACHE_ENABLED", "true").lower() in ("1", "true", "yes")
        if self.cache_enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_key(self, kind: str, *parts) -> str:
        str_parts = []
        for part in parts:
            if isinstance(part, (list, dict)):
                str_parts.append(json.dumps(part, sort_keys=True))
            else:
                str_parts.append(str(part))
        raw = "|".join([PROMPT_VERSION, self.llm.model, kind, *str_parts])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _read_cache(self, key: str) -> Optional[dict]:
        if not self.cache_enabled:
            return None
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            logger.info("cache_hit key=%s", key[:12])
            return json.loads(path.read_text())
        return None

    def _write_cache(self, key: str, data: dict):
        if not self.cache_enabled:
            return
        path = self.cache_dir / f"{key}.json"
        path.write_text(json.dumps(data, indent=2))

    def _quote_warning_items(self, warnings: list[str]) -> list[str]:
        return [
            w
            for w in warnings
            if "quote not found" in w or "could not be anchored" in w
        ]

    def _complete_json_with_retry(
        self,
        kind: str,
        cache_parts: tuple[str, ...],
        system: str,
        user: str,
        schema: dict,
        validator,
        source_text: str = "",
    ):
        cache_key = self._cache_key(kind, *cache_parts)
        cached = self._read_cache(cache_key)
        if cached is not None:
            plog("Using cached LLM result")
            validated, warnings = validator(cached, source_text) if source_text else validator(cached)
            if validated is not None:
                return validated, warnings, True

        plog(f"LLM request: {kind}")
        raw = self._complete_json_with_retry_body(
            kind, system, user, schema, validator, source_text
        )
        validated, warnings = validator(raw, source_text) if source_text else validator(raw)

        if validated is not None:
            self._write_cache(cache_key, raw if isinstance(raw, dict) else validated.model_dump())

        return validated, warnings, False

    def _complete_json_with_retry_body(
        self,
        kind: str,
        system: str,
        user: str,
        schema: dict,
        validator,
        source_text: str = "",
    ) -> dict:
        raw = self.llm.complete_json(system, user, schema=schema)
        plog(f"LLM response received: {kind}")
        validated, warnings = validator(raw, source_text) if source_text else validator(raw)

        if validated is None and warnings:
            retry_user = user + "\n\nFix these validation errors:\n" + "\n".join(warnings)
            logger.warning("validation_retry kind=%s errors=%s", kind, warnings)
            raw = self.llm.complete_json(system, retry_user, schema=schema)
            validated, warnings = validator(raw, source_text) if source_text else validator(raw)

        quote_warnings = self._quote_warning_items(warnings)
        if validated is not None and quote_warnings and source_text:
            retry_user = (
                user
                + "\n\nYour supporting quotes were not verbatim copies from the legislation. "
                "Re-read the legislation text and fix ONLY the quote list fields. "
                "Each quote must appear exactly in the text (copy-paste, no paraphrase).\n"
                "Issues:\n"
                + "\n".join(quote_warnings)
            )
            logger.warning("quote_validation_retry kind=%s errors=%s", kind, quote_warnings)
            raw = self.llm.complete_json(system, retry_user, schema=schema)
            validated, warnings = validator(raw, source_text)
            if validated is None:
                return raw

        return raw if isinstance(raw, dict) else (validated.model_dump() if validated else raw)

    def _extract_verbatim_quotes(
        self,
        bill_text: str,
        question: str,
        cache_suffix: str,
    ) -> list[str]:
        user = (
            f"Legislation text:\n{bill_text}\n\n"
            f"Question: {question}\n"
            "If Yes, return JSON {\"quotes\": [\"verbatim substring\", ...]} using only exact "
            "copy-paste from the legislation above. If No supporting language exists, "
            "return {\"quotes\": []}."
        )
        raw = self.llm.complete_json(
            QUOTE_EXTRACT_SYSTEM,
            user,
            schema={"quotes": ["verbatim substring from legislation"]},
        )
        quotes = raw.get("quotes") if isinstance(raw, dict) else []
        if not isinstance(quotes, list):
            return []
        from quote_repair import repair_quote_list

        repaired, _ = repair_quote_list([str(q).strip() for q in quotes if str(q).strip()], bill_text)
        logger.info("verbatim_quote_extract suffix=%s count=%d", cache_suffix, len(repaired))
        return repaired

    def extract_gov_metadata(
        self,
        bill_text: str,
        bill_link: str,
        related_context: str = "",
    ):
        from analysis_context import merge_analysis_text

        combined = merge_analysis_text(bill_text, related_context)
        text_hash = hashlib.sha256(combined.encode()).hexdigest()[:16]
        related_block = ""
        if (related_context or "").strip():
            related_block = (
                "\n\nRelated context:\n"
                f"{related_context.strip()}\n"
            )
        user = (
            f"Document URL: {bill_link}\n\n"
            f"Document text:\n{bill_text}"
            f"{related_block}\n\n"
            "Extract metadata fields from this document. "
            "Use only facts explicitly present in the document text or Related context above."
        )
        metadata, warnings, _ = self._complete_json_with_retry(
            "gov_metadata",
            (bill_link, text_hash),
            METADATA_SYSTEM,
            user,
            METADATA_SCHEMA,
            lambda data, _="": validate_gov_metadata(data),
        )
        if metadata is None:
            raise ValueError(f"Failed to extract metadata: {'; '.join(warnings)}")
        metadata.title = titlecase(metadata.title)
        return metadata, warnings

    def analyze_bill(
        self,
        bill_text: str,
        indigenous_sponsors,
        progress_callback: Optional[Callable] = None,
        related_context: str = "",
    ):
        from analysis_context import merge_analysis_text

        if isinstance(indigenous_sponsors, list):
            indigenous_sponsors = ", ".join(indigenous_sponsors)
        if progress_callback:
            progress_callback("analysis", 0.1)
        plog("Starting structured bill analysis")

        combined = merge_analysis_text(bill_text, related_context)
        related_block = ""
        if (related_context or "").strip():
            related_block = (
                "\n\nRelated context (parent program page and/or prior named law):\n"
                f"{related_context.strip()}\n"
            )
        user = (
            f"Indigenous sponsors (if any): {indigenous_sponsors or 'None identified'}\n\n"
            f"Legislation / primary document text:\n{bill_text}"
            f"{related_block}\n\n"
            "Analyze this document for UIC. "
            "If it is implementation (resources, clearinghouse, memo, program page) rather than "
            "the law itself, name the authorizing bill/EO/task force/response plan from the "
            "primary text or Related context in the summary. "
            "If it appropriates for, amends, or implements a named prior law (e.g. Ida's Law) "
            "and Related context describes that parent law, cite the parent law and bill number "
            "and summarize relative to what the parent law already established. "
            "For eval fields use exactly Yes, No, or Somewhat. "
            f"{GENDER_RUBRIC} {EVAL_RUBRICS} "
            "When eval is No, set gender_inclusive_expl, centering_indigenous_voices_expl and "
            "survivor_relative_input_expl to the literal string No, and when "
            "indigenous_representation_eval is No set indigenous_representation_expl to No. "
            "When eval is Somewhat, the matching expl says in one or two sentences what the "
            "document does include and the exact limit that keeps it from Yes, for example "
            "'Only four of the seven listed member types are required, so the survivor seat "
            "is optional.' or 'The victim advocate seat does not have to be held by a "
            "survivor or relative.' Never write only the word Somewhat. "
            "When mechanisms_eval or prevention_efforts_eval is No, set mechanisms_expl and "
            "prevention_efforts_expl to empty arrays []. "
            "Before you answer No to any question, reread the document and the Related context once "
            "more for the exact wording its rubric names (required members, consultation, reports, "
            "training) and answer Yes or Somewhat if you find it. "
            "When mechanisms_eval or prevention_efforts_eval is Yes, each expl entry must be a "
            "verbatim copy-paste substring from the primary document text above or, when the "
            "answer rests on the parent law, from the Related context — never a summary."
        )

        def _validator(data, source_text=""):
            return _validate_analysis_with_fixes(data, source_text, related_text=related_context)

        analysis, warnings, cache_hit = self._complete_json_with_retry(
            "bill_analysis",
            (hashlib.sha256(combined.encode()).hexdigest()[:16], indigenous_sponsors),
            ANALYSIS_SYSTEM,
            user,
            ANALYSIS_SCHEMA,
            _validator,
            bill_text,
        )
        if analysis is not None:
            from analysis_schema import AuthorizingInstrument, FoundIn
            from instruments import get_instrument_registry, relationship_for_mention

            # S1/G4: merge in any registry instrument directly named (not its parent
            # chain — that stays in Related context, see G4) in the primary text that
            # the LLM didn't already list, so this field doesn't depend solely on the
            # LLM noticing it. Already-listed names are kept as the LLM reported them
            # (it may carry more specific context, e.g. an exact cite).
            existing_names = {
                inst.name.strip().lower() for inst in analysis.authorizing_instruments
            }
            for inst in get_instrument_registry().find_mentions(bill_text):
                alias = inst.aliases[0] if inst.aliases else inst.short_label
                if inst.short_label.strip().lower() in existing_names:
                    continue
                existing_names.add(inst.short_label.strip().lower())
                analysis.authorizing_instruments.append(
                    AuthorizingInstrument(
                        name=inst.short_label,
                        cite=inst.cite,
                        relationship=relationship_for_mention(bill_text, alias),
                        found_in=FoundIn.PRIMARY,
                        # A legal parent only counts when this document carries it
                        # out; a bare mention of a statute is context (§1b).
                        kind=(
                            inst.kind
                            if inst.kind != "law_or_eo"
                            or relationship_for_mention(bill_text, alias)
                            in ("implements", "funds")
                            else "cited"
                        ),
                    )
                )

            # S2: parent-requirement compliance check, now that authorizing_instruments
            # is final for this pass.
            from analysis_validator import compute_parent_requirement_findings

            warnings = list(warnings) + compute_parent_requirement_findings(
                analysis, bill_text, related_context
            )
        if analysis is not None:
            # G8: upgrade gender_inclusive_eval only from the primary document. An
            # expanded-framing headline that only shows up in Related context (e.g. a USAO
            # listing page swept in by G2's ancestry fetch, or a parent task force's
            # name) must not flip an unrelated child record's eval to Yes — it gets a
            # note on the explanation instead, never a flip.
            from analysis_context import has_expanded_gender_framing

            if analysis.gender_inclusive_eval != EvalAnswer.YES and not has_expanded_gender_framing(
                bill_text
            ) and has_expanded_gender_framing(related_context):
                note = (
                    "Framing past women-only appears in related/parent "
                    "context, not in this document's own text; eval not upgraded."
                )
                if note not in analysis.gender_inclusive_expl:
                    base = analysis.gender_inclusive_expl or "No"
                    analysis.gender_inclusive_expl = f"{base} ({note})"
                warnings.append(f"gender_inclusive: {note}")

        if analysis and self._quote_warning_items(warnings):
            if analysis.mechanisms_eval == EvalAnswer.YES and any(
                w.startswith("mechanisms_expl") for w in warnings
            ):
                analysis.mechanisms_expl = self._extract_verbatim_quotes(
                    bill_text,
                    "Does this legislation include accountability mechanisms, reporting requirements, "
                    "oversight, audits, or evaluation processes related to MMIP?",
                    "mechanisms",
                )
            if analysis.prevention_efforts_eval == EvalAnswer.YES and any(
                w.startswith("prevention_efforts_expl") for w in warnings
            ):
                analysis.prevention_efforts_expl = self._extract_verbatim_quotes(
                    bill_text,
                    "Does this legislation include prevention efforts related to MMIP "
                    "(training, education, outreach, intervention programs)?",
                    "prevention",
                )
            analysis, warnings = _validator(analysis.model_dump(), bill_text)
        if (
            analysis is not None
            and analysis.centering_indigenous_voices_eval == EvalAnswer.NO
            and (indigenous_sponsors or "").strip()
            and (indigenous_sponsors or "").strip().lower() != "none identified"
        ):
            analysis.centering_indigenous_voices_eval = EvalAnswer.SOMEWHAT
            analysis.centering_indigenous_voices_expl = (
                f"Sponsored by Indigenous legislator(s) ({indigenous_sponsors.strip()}); the document "
                "does not require consulting or cooperating with Tribes, Tribal members or survivors."
            )
            warnings = list(warnings) + [
                "centering_indigenous_voices: raised to Somewhat for an Indigenous sponsor"
            ]
        if analysis is not None:
            warnings = list(warnings) + [
                f"{key}: Somewhat without a reason"
                for key in ("gender_inclusive", "centering_indigenous_voices", "survivor_relative_input", "indigenous_representation")
                if getattr(analysis, f"{key}_eval") == EvalAnswer.SOMEWHAT
                and getattr(analysis, f"{key}_expl").strip().rstrip(".").lower() in ("", "somewhat")
            ]
        if analysis is not None and analysis.survivor_relative_input_eval != EvalAnswer.YES:
            from analysis_context import needs_attendance_check

            if needs_attendance_check(bill_text, related_context, analysis.document_type.value):
                warnings = list(warnings) + [
                    "verify_attendance: reports a meeting; check another official account for "
                    "whether survivors or relatives attended"
                ]
        if (
            analysis is not None
            and analysis.indigenous_representation_eval is not None
            and analysis.indigenous_representation_eval.value == "No"
        ):
            from analysis_context import seat_wording

            phrase = seat_wording(bill_text, related_context)
            if phrase:
                phrase = phrase.replace(";", ",")[:80]
                warnings = list(warnings) + [
                    f"verify_representation: answered No but the text reads '{phrase}'"
                ]
        if analysis is not None and analysis.indigenous_representation_eval is None:
            warnings = list(warnings) + ["indigenous_representation: not answered; left blank"]
        logger.info(
            "analyze_bill cache_hit=%s warnings=%s",
            cache_hit,
            warnings,
        )
        if analysis is None:
            raise ValueError(f"Failed to analyze bill: {'; '.join(warnings)}")
        if progress_callback:
            progress_callback("analysis", 1.0)
        plog("Bill analysis validated")
        return analysis, warnings

    # G7: bounded so the pros/cons prompt stays focused; enough to judge role/context
    # without re-sending the whole document (already summarized in data_points).
    _PROS_CONS_EXCERPT_CHARS = 4000

    def pros_and_cons(
        self,
        analysis: BillAnalysis,
        indigenous_sponsors,
        progress_callback: Optional[Callable] = None,
        *,
        bill_text: str = "",
        related_context: str = "",
    ):
        if isinstance(indigenous_sponsors, list):
            indigenous_sponsors = ", ".join(indigenous_sponsors)
        if progress_callback:
            progress_callback("pros_cons", 0.1)
        plog("Generating UIC pros and cons")

        data_points = {
            "summary": analysis.summary,
            "gender_inclusive_eval": analysis.gender_inclusive_eval.value,
            "gender_inclusive_expl": analysis.gender_inclusive_expl,
            "mechanisms_eval": analysis.mechanisms_eval.value,
            "mechanisms_expl": analysis.mechanisms_expl,
            "prevention_efforts_eval": analysis.prevention_efforts_eval.value,
            "prevention_efforts_expl": analysis.prevention_efforts_expl,
            "indigenous_sponsors": indigenous_sponsors,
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
            "categories": analysis.categories,
            # G7: document_type + authorizing_instruments so an implementation page
            # isn't critiqued as if it were the law itself.
            "document_type": analysis.document_type.value,
            "authorizing_instruments": [
                inst.model_dump() for inst in analysis.authorizing_instruments
            ],
        }

        excerpt_blocks = ""
        if bill_text:
            excerpt_blocks += (
                "\n\nPrimary document excerpt (source of truth; the data points above "
                "are already validated against it):\n"
                f"{bill_text[: self._PROS_CONS_EXCERPT_CHARS]}"
            )
        if related_context:
            excerpt_blocks += (
                "\n\nRelated context (parent program/law — do not treat as the "
                "primary document):\n"
                f"{related_context[: self._PROS_CONS_EXCERPT_CHARS]}"
            )

        user = (
            "Using these validated analysis data points, list pros and cons.\n"
            f"{json.dumps(data_points, indent=2)}"
            f"{excerpt_blocks}"
        )

        cache_hash = hashlib.sha256(
            (json.dumps(data_points, sort_keys=True) + excerpt_blocks).encode()
        ).hexdigest()[:16]
        pros_cons, warnings, _ = self._complete_json_with_retry(
            "pros_cons",
            (cache_hash,),
            PROS_CONS_SYSTEM,
            user,
            {"uic_pros": ["string"], "uic_cons": ["string"]},
            lambda data, _="": validate_pros_cons(data),
        )
        if pros_cons is None:
            raise ValueError(f"Failed to generate pros/cons: {'; '.join(warnings)}")
        if progress_callback:
            progress_callback("pros_cons", 1.0)
        plog("Pros and cons complete")
        return pros_cons, warnings

    def run_full_analysis(
        self,
        bill_text: str,
        indigenous_sponsors: str,
        progress_callback: Optional[Callable] = None,
        related_context: str = "",
    ) -> dict:
        analysis, analysis_warnings = self.analyze_bill(
            bill_text,
            indigenous_sponsors,
            progress_callback,
            related_context=related_context,
        )
        pros_cons, pros_warnings = self.pros_and_cons(
            analysis,
            indigenous_sponsors,
            progress_callback,
            bill_text=bill_text,
            related_context=related_context,
        )
        all_warnings = (
            analysis_warnings
            + pros_warnings
            + find_narrative_conflicts(analysis, pros_cons)
        )
        return analysis_to_compiled_fields(analysis, pros_cons, all_warnings)
