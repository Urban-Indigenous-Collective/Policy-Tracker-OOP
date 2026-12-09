import os
import re
import traceback
import time
from typing import Callable, Optional

from bill_analyzer import BillAnalyzer
from document_text_store import get_document_text_store, infer_source_type, is_usable_cached_text
from provenance import build_analysis_provenance
from legiscan_processor import LegiScanProcessor
from gov_processor import GovProcessor
from sponsor_utils import process_sponsors
from processing_log import log as plog, set_phase


class BillProcessor:
    def __init__(self, api_client, llm_provider, document_processor, indigenous_db, progress_callback=None):
        self.api_client = api_client
        self.llm_provider = llm_provider
        self.document_processor = document_processor
        self.indigenous_sponsors = ""
        self.indigenous_db = indigenous_db
        self.analyzer = BillAnalyzer(llm_provider)
        self.progress_callback = progress_callback
        self.legiscan_processor = LegiScanProcessor(indigenous_db, self.api_client)
        self.gov_processor = GovProcessor(document_processor, indigenous_db)
        self.compiled_bill = {}

    def _set_phase_progress(self, phase: str, fraction: float):
        if self.progress_callback:
            self.progress_callback(phase, fraction)

    def _retry_request(self, func, *args, **kwargs):
        max_retries = 7
        delay = 1
        for attempt in range(max_retries):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                error_str = str(e).lower()
                if "rate limit" in error_str or "429" in error_str or "rate_limit_exceeded" in error_str:
                    print(
                        f"Rate limit error in {func.__name__}: {e}. "
                        f"Retrying in {delay}s (attempt {attempt + 1}/{max_retries})..."
                    )
                    time.sleep(delay)
                    delay *= 2
                else:
                    raise e
        raise Exception(f"Max retries exceeded for {func.__name__}")

    def _seen_content_hash(self, url: str) -> str | None:
        db_path = os.getenv("DISCOVERY_DB_PATH", "data/discovery.db")
        try:
            from discovery.seen_store import SeenStore

            row = SeenStore(db_path).get(url)
            if row and row.get("content_hash"):
                return str(row["content_hash"])
        except Exception:
            pass
        return None

    def _apply_cached_doc_text(self, url: str, cached: dict) -> tuple[bool, str]:
        from document_processor import clean_extracted_legislative_text

        bill_id = cached.get("bill_id")
        doc_id = cached.get("doc_id")
        raw = cached.get("decoded_text") or ""
        decoded_text = clean_extracted_legislative_text(raw)
        # Rewrite cache when older rows still carry engrossed page.line markers.
        if decoded_text != raw.strip():
            self._write_doc_text_cache(
                url, decoded_text, bill_id=bill_id, doc_id=doc_id
            )
        related = self._compose_related_context(url, decoded_text)
        self.compiled_bill.update(
            {
                "decoded_text": decoded_text,
                "bill_id": bill_id,
                "doc_id": doc_id,
                "bill_text_url": url,
                "related_context": related,
            }
        )
        self._set_phase_progress("fetch", 0.35)
        plog("Document text retrieved from cache")
        return True, "Document text retrieved from cache"

    def _compose_related_context(
        self,
        url: str,
        primary_text: str,
        *,
        state: str | None = None,
        exclude_bill_number: str | None = None,
    ) -> str:
        """Combine verified companion accounts, .gov parent-page and named prior-law context."""
        from analysis_context import companion_source_context

        chunks: list[str] = []
        companion = companion_source_context(url)
        if companion:
            chunks.append(companion)
        if self.gov_processor.is_gov_url(url):
            program = self._load_related_program_context(url, primary_text)
            if program:
                chunks.append(program)
        named = self._load_named_law_context(
            url,
            primary_text,
            state=state,
            exclude_bill_number=exclude_bill_number,
        )
        if named:
            chunks.append(named)
        return "\n\n".join(chunks)

    def _load_related_program_context(self, url: str, primary_text: str) -> str:
        """Fetch parent program-page text when the primary page lacks authority cites."""
        from analysis_context import (
            _looks_like_listing_page,
            needs_related_program_context,
            parent_program_urls,
        )
        from document_text_store import is_usable_cached_text

        if not needs_related_program_context(primary_text):
            return ""
        chunks: list[str] = []
        store = get_document_text_store()
        for parent_url in parent_program_urls(url):
            text = ""
            if store:
                try:
                    cached = store.get(parent_url)
                    if cached and is_usable_cached_text(cached.get("decoded_text") or ""):
                        text = (cached.get("decoded_text") or "").strip()
                except Exception:
                    text = ""
            if not text and self.gov_processor.is_gov_url(parent_url):
                try:
                    text, err = self.gov_processor.get_gov_document_text(parent_url)
                    if err or not text:
                        continue
                    text = text.strip()
                    self._write_doc_text_cache(parent_url, text)
                except Exception as exc:
                    print(f"Related context fetch failed for {parent_url}: {exc}")
                    continue
            # G2: an ancestor directory that is mostly a headline/link feed is not
            # usable program context — skip it and try the next ancestor instead.
            if text and _looks_like_listing_page(text):
                continue
            if text:
                # Keep context bounded so analysis prompts stay focused.
                chunks.append(text[:8000])
                break
        return "\n\n".join(chunks)

    def _load_named_law_context(
        self,
        url: str,
        primary_text: str,
        *,
        state: str | None = None,
        exclude_bill_number: str | None = None,
        max_entries: int = 2,
    ) -> str:
        """Parent-law context for named prior instruments this bill implements/funds/references.

        G4: resolved against the human-written instrument registry (aliases + cites, no
        implement/amend/fund verb required), including each match's resolved parents up
        to depth 2 (law -> EO -> initiative chains). The registry's own text is the
        primary, authoritative source (G6: never an unreviewed Pending summary).

        G5/G6: supplemented — never substituted — with Live-only tracker rows under the
        same name (Pending is never searched; that was the poisoning loop), matched by
        state OR National/US so a state bill citing a federal law still finds the
        national record (G5's verified failure case: a state-filtered search missed it).
        """
        from analysis_context import (
            extract_named_instruments,
            format_named_law_context,
            needs_named_law_context,
            rank_named_law_entries,
            state_from_bill_url,
        )

        resolved_state = (state or state_from_bill_url(url) or "").strip().upper() or None
        if not needs_named_law_context(primary_text, resolved_state):
            return ""
        instruments = extract_named_instruments(primary_text, resolved_state)[:max_entries]
        if not instruments:
            return ""

        exclude_urls = {u for u in (url, (url or "").rstrip("/")) if u}
        exclude_bills = {exclude_bill_number.strip().upper()} if exclude_bill_number else set()
        # Also exclude bill number parsed from LegiScan path (.../bill/HB4128/2024).
        m = re.search(r"/bill/([A-Za-z]+\d+)/", url or "")
        if m:
            exclude_bills.add(m.group(1).upper())

        registry_rows = [
            {
                "name": inst.name,
                "bill_number": "",
                "state": inst.jurisdiction,
                "status": inst.status,
                "summary": (
                    f"{inst.established} (Cite: {inst.cite})"
                    if inst.cite
                    else inst.established
                ),
                "url": inst.source_url,
                "excerpts": list(inst.text_excerpts),
            }
            for inst in instruments
            if inst.established or inst.cite
        ]

        airtable_rows: list[dict] = []
        try:
            from airtable_client import AirtableClient

            client = getattr(self, "airtable_client", None) or AirtableClient()
        except Exception as exc:
            print(f"Named law context: Airtable unavailable ({exc})")
            client = None

        if client is not None:
            from airtable_fields import BILL_OVERVIEW_FIELD, BILL_OVERVIEW_LINK_FIELD

            seen_ids: set[str] = set()
            for inst in instruments:
                try:
                    rows = client.find_by_named_law(inst.short_label, state=resolved_state)
                except Exception as exc:
                    print(f"Named law Airtable search failed for {inst.short_label!r}: {exc}")
                    continue
                for row in rows:
                    rid = row.get("id") or ""
                    if rid in seen_ids:
                        continue
                    fields = row.get("fields") or {}
                    # G6: never surface a row the Phase 5 auto-release pipeline produced
                    # without human review (field is blank for every row today).
                    if str(fields.get("Analysis Provenance") or "").strip().lower() == "auto-released":
                        continue
                    overview = (
                        fields.get(BILL_OVERVIEW_LINK_FIELD)
                        or fields.get(BILL_OVERVIEW_FIELD)
                        or ""
                    )
                    bill_no = str(fields.get("Bill Number") or "").strip().upper()
                    if overview and overview.rstrip("/") in {u.rstrip("/") for u in exclude_urls}:
                        continue
                    if bill_no and bill_no in exclude_bills:
                        continue
                    seen_ids.add(rid)
                    airtable_rows.append(
                        {
                            "name": fields.get("Name") or "",
                            "bill_number": fields.get("Bill Number") or "",
                            "state": fields.get("State") or "",
                            "status": fields.get("Status") or "",
                            "summary": fields.get("Summary") or "",
                            "url": overview,
                        }
                    )

        entries = registry_rows + rank_named_law_entries(airtable_rows)[:max_entries]
        formatted = format_named_law_context(entries)
        if not formatted:
            return ""
        return (
            "Prior named-law context (registry entries are human-written and "
            "authoritative; any tracker rows below are supplementary — do not treat "
            "any of this as the primary bill text):\n" + formatted
        )

    def _write_doc_text_cache(
        self,
        url: str,
        decoded_text: str,
        *,
        bill_id=None,
        doc_id=None,
    ) -> None:
        store = get_document_text_store()
        if not store:
            return
        try:
            store.put(
                url,
                decoded_text,
                source_type=infer_source_type(url),
                bill_id=bill_id,
                doc_id=doc_id,
            )
        except Exception as exc:
            print(f"Warning: failed to write document text cache: {exc}")

    def get_doc_text(self, url, doc_id=None, bill_id=None, refresh=False):
        try:
            print(f"Getting document text from URL: {url}")
            store = get_document_text_store()
            # The eval sets this to re-fetch pages whose cached copy predates a fetch fix.
            if os.getenv("DOC_TEXT_CACHE_BYPASS", "").lower() in ("1", "true", "yes"):
                refresh = True
            if store and not refresh:
                # get_usable busts short/nbsp bot-wall shells so retries re-fetch.
                cached = store.get_usable(url)
                if cached and cached.get("decoded_text"):
                    seen_hash = self._seen_content_hash(url)
                    if seen_hash and seen_hash != cached.get("content_hash"):
                        print(
                            "Document text cache stale (SeenStore content_hash mismatch); re-fetching"
                        )
                    else:
                        print("Document text loaded from cache")
                        return self._apply_cached_doc_text(url, cached)

            ok, message = self._fetch_fresh_doc_text(url, doc_id=doc_id, bill_id=bill_id)
            if ok or not store or message == "Unsupported URL format":
                return ok, message
            # A forced or stale-hash re-fetch failed (dead link, LegiScan outage, bot wall):
            # keep working from the copy saved when the page was last readable.
            saved = store.get_usable(url)
            if not (saved and saved.get("decoded_text")):
                return ok, message
            print(
                f"Fresh fetch failed ({message}); using the saved copy from "
                f"{saved.get('fetched_at') or 'an earlier fetch'}"
            )
            self.compiled_bill.pop("error", None)
            self.compiled_bill.pop("needs_text", None)
            return self._apply_cached_doc_text(url, saved)

        except Exception as e:
            error_msg = f"Error retrieving document text: {str(e)}"
            self.compiled_bill["error"] = error_msg
            return False, error_msg

    def _fetch_fresh_doc_text(self, url, doc_id=None, bill_id=None):
        """Fetch and cache the document text from its source; (ok, message)."""
        try:
            plog(f"Fetching document text...")
            self._set_phase_progress("fetch", 0.1)
            set_phase("fetch", url[:80])
            if "legiscan.com" in url:
                print("URL identified as LegiScan URL.")
                decoded_text, bill_id, doc_id = self.legiscan_processor.get_legiscan_text(
                    url,
                    doc_id=doc_id,
                    bill_id=bill_id,
                    document_processor=self.document_processor,
                )
                if not bill_id:
                    error_msg = "Invalid or Unavailable LegiScan URL"
                    self.compiled_bill["error"] = error_msg
                    return False, error_msg

                if not is_usable_cached_text(decoded_text or ""):
                    error_msg = "needs_text: LegiScan returned no usable bill text"
                    self.compiled_bill["needs_text"] = True
                    self.compiled_bill["error"] = error_msg
                    return False, error_msg

                related = self._compose_related_context(url, decoded_text)
                self.compiled_bill.update(
                    {
                        "decoded_text": decoded_text,
                        "bill_id": bill_id,
                        "doc_id": doc_id,
                        "bill_text_url": url,
                        "related_context": related,
                    }
                )
                self._set_phase_progress("fetch", 0.35)
                plog("Document text retrieved")
                self._write_doc_text_cache(
                    url, decoded_text, bill_id=bill_id, doc_id=doc_id
                )
                return True, "LegiScan text retrieved successfully"

            if self.gov_processor.is_gov_url(url):
                print("URL identified as .gov URL.")
                decoded_text, error_msg = self.gov_processor.get_gov_document_text(url)
                if error_msg:
                    self.compiled_bill["error"] = error_msg
                    return False, error_msg

                related = self._compose_related_context(url, decoded_text)
                self.compiled_bill.update(
                    {
                        "decoded_text": decoded_text,
                        "bill_id": None,
                        "doc_id": None,
                        "bill_text_url": url,
                        "related_context": related,
                    }
                )
                self._set_phase_progress("fetch", 0.35)
                self._write_doc_text_cache(url, decoded_text)
                return True, ".gov document text retrieved successfully"

            error_msg = "Unsupported URL format"
            self.compiled_bill["error"] = error_msg
            return False, error_msg

        except Exception as e:
            error_msg = f"Error retrieving document text: {str(e)}"
            self.compiled_bill["error"] = error_msg
            return False, error_msg

    def get_bill_details(self, bill_id):
        if not bill_id:
            print("No bill ID found, extracting metadata via structured LLM call")
            bill_link = self.compiled_bill.get("bill_text_url", "")
            bill_text = self.compiled_bill["decoded_text"]

            if ".gov" in bill_link:
                try:
                    self._set_phase_progress("metadata", 0.4)
                    metadata, warnings = self._retry_request(
                        self.analyzer.extract_gov_metadata,
                        bill_text,
                        bill_link,
                        self.compiled_bill.get("related_context") or "",
                    )
                    print(f"Metadata extracted: state={metadata.state}, title={metadata.title}")

                    processed_sponsors, processed_indigenous = process_sponsors(
                        metadata.sponsors_raw, self.indigenous_db
                    )

                    self.compiled_bill["bill"] = {
                        "state": metadata.state,
                        "title": metadata.title,
                        "bill_number": metadata.bill_number,
                        "session": {"session_title": metadata.session_title},
                        "status_date": metadata.last_updated,
                    }
                    self.compiled_bill.update(
                        {
                            "bill_sponsors": processed_sponsors,
                            "indigenous_sponsors": processed_indigenous,
                            "bill_passed_status": "Passed",
                            "progression_status": "Passed",
                            "chamber": metadata.chamber,
                            "chamber_details": metadata.chamber_details,
                            "validation_warnings": "; ".join(warnings) if warnings else "",
                            # G9: kept separate from bill_number (this doc's own
                            # number) — not yet an Airtable column; see Implements
                            # in docs/ANALYSIS_EVAL_PLAN.md S1/G9.
                            "implements": metadata.implements,
                        }
                    )
                    self.indigenous_sponsors = processed_indigenous
                    self._set_phase_progress("metadata", 0.45)
                    return True, "Gov metadata extracted successfully"

                except Exception as e:
                    error_msg = f"Error retrieving metadata via LLM: {str(e)}"
                    self.compiled_bill["error"] = error_msg
                    return False, error_msg

            self.compiled_bill["bill"] = {
                "state": "Not applicable",
                "title": "Unknown Title",
            }
            return True, "No bill ID provided; non-gov URL handled."

        try:
            self._set_phase_progress("metadata", 0.4)
            bill_details = self.api_client.get_bill_details(bill_id)
            bill = bill_details.get("bill", {})

            bill_sponsors = ", ".join(
                [
                    f"{s['role']} {s['name']} ({s['party']}) - District {s['district']}"
                    for s in bill.get("sponsors", [])
                ]
            )
            _, indigenous_sponsors = process_sponsors(bill_sponsors, self.indigenous_db)
            plog(f"Metadata loaded: {bill.get('bill_number', 'unknown')}")

            self.compiled_bill.update(
                {
                    "bill_details": bill_details,
                    "bill": bill,
                    "indigenous_sponsors": indigenous_sponsors,
                    "bill_passed_status": self.legiscan_processor.check_bill_status(bill_details),
                    "chamber": self.legiscan_processor.get_chamber_details(bill),
                    "chamber_details": self.legiscan_processor.get_latest_action(bill),
                    "link": self.legiscan_processor.get_bill_link(bill),
                    "progression_status": self.legiscan_processor.status_codes.get(
                        bill.get("status"), "Unknown Status"
                    ),
                    "bill_sponsors": bill_sponsors,
                }
            )
            self.indigenous_sponsors = indigenous_sponsors
            # bill_text_url was set to the overview URL when the text was fetched; point
            # it at the actual bill text version (the one analyzed, else the latest).
            text_link = self.legiscan_processor.get_latest_text_link(
                bill_details, self.compiled_bill.get("doc_id")
            )
            if text_link:
                self.compiled_bill["bill_text_url"] = text_link
            self._set_phase_progress("metadata", 0.45)
            return True, "Bill details retrieved successfully"
        except Exception as e:
            error_msg = f"Error retrieving bill details: {str(e)}"
            self.compiled_bill["error"] = error_msg
            return False, error_msg

    def _collect_context_sources(self, primary_text: str) -> list[str]:
        """S4: sources actually used for this analysis — the primary document URL,
        any registry instruments directly named in it, and whether related/parent
        context was fetched at all."""
        from instruments import get_instrument_registry

        sources: list[str] = []
        primary_url = self.compiled_bill.get("bill_text_url") or ""
        if primary_url:
            sources.append(f"primary:{primary_url}")
        from analysis_context import state_from_bill_url

        state = state_from_bill_url(primary_url)
        for inst in get_instrument_registry().find_mentions(primary_text, state=state):
            sources.append(f"registry:{inst.id}")
        if (self.compiled_bill.get("related_context") or "").strip():
            sources.append("related_context")
        return sources

    def summarize_bill_text(self, cached_analysis: Optional[dict] = None):
        decoded_text = self.compiled_bill.get("decoded_text")
        if not decoded_text:
            error_msg = "No decoded text available for summarization."
            self.compiled_bill["error"] = error_msg
            return False, error_msg

        # Fail-closed guard (G1): never hand a too-short/bot-wall body to the LLM,
        # regardless of which fetch path produced it. ``get_doc_text`` already
        # catches the LegiScan case earlier; this is the backstop for every path.
        if not is_usable_cached_text(decoded_text):
            error_msg = "needs_text: decoded text too short to analyze"
            self.compiled_bill["needs_text"] = True
            self.compiled_bill["error"] = error_msg
            return False, error_msg

        try:
            if cached_analysis:
                print("Using cached analysis result for duplicate URL")
                self.compiled_bill.update(cached_analysis)
            else:
                def phase_progress(phase, fraction):
                    if phase == "analysis":
                        self._set_phase_progress("analysis", fraction)
                    elif phase == "pros_cons":
                        self._set_phase_progress("pros_cons", fraction)

                fields = self._retry_request(
                    self.analyzer.run_full_analysis,
                    decoded_text,
                    self.indigenous_sponsors,
                    phase_progress,
                    self.compiled_bill.get("related_context") or "",
                )
                self.compiled_bill.update(fields)
                # For LegiScan records the type is known from LegiScan itself; never
                # leave it to the model (it labeled an enacted MN bill "other").
                if self.compiled_bill.get("bill_id"):
                    from legiscan_processor import legiscan_document_type

                    known = legiscan_document_type(self.compiled_bill.get("bill") or {})
                    if known:
                        self.compiled_bill["document_type"] = known
                # S4: per-analysis provenance (commit SHA, prompt hash, model id, the
                # context sources actually used). Not yet an Airtable column.
                self.compiled_bill["analysis_provenance"] = build_analysis_provenance(
                    model_id=getattr(self.llm_provider, "model", "") or "",
                    context_sources=self._collect_context_sources(decoded_text),
                )

            if "error" in self.compiled_bill:
                del self.compiled_bill["error"]

            self._set_phase_progress("complete", 1.0)
            return True, "Bill text summarized successfully"

        except Exception as e:
            error_msg = f"ERROR during summarization: {str(e)}\n{traceback.format_exc()}"
            self.compiled_bill["error"] = error_msg
            print(error_msg)
            return False, error_msg

    def parse_bill_object(self):
        try:
            bill_info = self.compiled_bill
            bill = bill_info.get("bill") or {}

            bill_data = {
                "State": bill.get("state", "") or "Unknown",
                "Name": bill.get("title", "") or "Executive Order",
                "Bill Number": bill.get("bill_number", "") or "",
                "Status": bill_info.get("bill_passed_status", "Pending"),
                "Progression": bill_info.get("progression_status", "N/A"),
                "Chamber": bill_info.get("chamber", "Executive"),
                "Chamber Details": bill_info.get("chamber_details", ""),
                "Bill Overview (Link)": (
                    bill_info.get("link")
                    or bill_info.get("bill_text_url")
                    or ""
                ),
                "Bill Text": bill_info.get("bill_text_url", ""),
                "Optional Link": "",
                "Summary": bill_info.get("chat_summary", ""),
                "UIC Pros": bill_info.get("uic_pros", ""),
                "UIC Cons": bill_info.get("uic_cons", ""),
                "Mechanisms for Evaluation?": bill_info.get("mechanisms_eval", ""),
                "Mechanisms for Evaluation": bill_info.get("mechanisms_expl", ""),
                "Gender Inclusive Language?": bill_info.get("gender_inclusive_eval", ""),
                "Gender Inclusive Language": bill_info.get("gender_inclusive_expl", ""),
                "Prevention Efforts?": bill_info.get("prevention_efforts_eval", ""),
                "Prevention Efforts": bill_info.get("prevention_efforts_expl", ""),
                "Level of Survivor / Relative Input?": bill_info.get(
                    "survivor_relative_input_eval", ""
                ),
                "Level of Survivor / Relative Input": bill_info.get(
                    "survivor_relative_input_expl", ""
                ),
                "Centering of Indigenous Voices?": bill_info.get(
                    "centering_indigenous_voices_eval", ""
                ),
                "Centering of Indigenous Voices": bill_info.get(
                    "centering_indigenous_voices_expl", ""
                ),
                "Indigenous Representation Required?": bill_info.get(
                    "indigenous_representation_eval", ""
                ),
                "Indigenous Representation Required": bill_info.get(
                    "indigenous_representation_expl", ""
                ),
                "Sponsors of the Legislation": self.compiled_bill.get(
                    "bill_sponsors", "Executive Order"
                ),
                "Indigenous Sponsorship": self.compiled_bill.get("indigenous_sponsors", ""),
                "Session": bill.get("session", {}).get("session_title", "N/A")
                if isinstance(bill.get("session"), dict)
                else bill.get("session", "N/A"),
                "Categories": bill_info.get("categories_eval", ""),
                # No fallback to today: an undated document stays undated rather
                # than inheriting the processing date.
                "Last Update": bill.get("status_date") or "",
                "Validation Warnings": bill_info.get("validation_warnings", ""),
                # G9: not an Airtable column yet (coerce_bill_fields drops unknown
                # keys), kept here for Phase 1/2 eval tooling and for the day the
                # "Implements" column is approved and added to BILL_FIELD_NAMES.
                "Implements": bill_info.get("implements", "") or "",
                # S4: same — not an Airtable column until "Analysis Provenance" is
                # approved and added to BILL_FIELD_NAMES.
                "Analysis Provenance": bill_info.get("analysis_provenance") or {},
            }

            self.compiled_bill["bill_data"] = bill_data
            return True, "Bill object parsed successfully"
        except Exception as e:
            error_msg = f"Error parsing bill object: {str(e)}"
            self.compiled_bill["error"] = error_msg
            return False, error_msg

    def process_bill(
        self,
        url,
        doc_id=None,
        cached_analysis: Optional[dict] = None,
        refresh: bool = False,
    ):
        success, message = self.get_doc_text(url, doc_id=doc_id, refresh=refresh)
        if not success:
            return False, message

        bill_id = self.compiled_bill.get("bill_id")
        success, message = self.get_bill_details(bill_id)
        if not success:
            return False, message

        success, message = self.summarize_bill_text(cached_analysis=cached_analysis)
        if not success:
            return False, message

        success, message = self.parse_bill_object()
        if not success:
            return False, message

        print("Processing completed successfully.")
        return True, "Processing completed successfully"

    def get_analysis_cache_payload(self) -> dict:
        keys = [
            "chat_summary",
            "gender_inclusive_eval",
            "gender_inclusive_expl",
            "mechanisms_eval",
            "mechanisms_expl",
            "prevention_efforts_eval",
            "prevention_efforts_expl",
            "centering_indigenous_voices_eval",
            "centering_indigenous_voices_expl",
            "survivor_relative_input_eval",
            "survivor_relative_input_expl",
            "indigenous_representation_eval",
            "indigenous_representation_expl",
            "categories_eval",
            "uic_pros",
            "uic_cons",
            "validation_warnings",
        ]
        return {k: self.compiled_bill.get(k) for k in keys if k in self.compiled_bill}
