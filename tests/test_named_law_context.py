"""Named prior-instrument lineage enrichment for LegiScan trailer / appropriation bills.

G4: resolution is backed by the human-written ``data/instruments.json`` registry
(aliases + cites, no implement/amend/fund verb required), including parent chains
(law -> EO -> initiative) up to depth 2. The registry's own text is the primary,
authoritative source. G5: an Airtable fallback search for companion state bills under
the same name also matches National/US rows. G6: that fallback only ever queries the
(human-reviewed) Live table, never Pending.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from bill_processor import BillProcessor


HB4128_TEXT = """
STATE OF OKLAHOMA
HOUSE BILL 4128
An Act relating to appropriations; providing appropriation to the Oklahoma State
Bureau of Investigation; requiring implementation of Ida's Law;
providing an effective date; and declaring an emergency.

SECTION 1. There is hereby appropriated to the Oklahoma State Bureau of Investigation
from the General Revenue Fund for the fiscal year ending June 30, 2025, the sum of
Four Hundred Thousand Dollars ($400,000.00) to pay for expenditures in order for the
Office of Liaison for Missing and Murdered Indigenous Persons to implement Ida's Law.
"""


def _processor_with_airtable(rows: list[dict]) -> BillProcessor:
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    client = MagicMock()
    client.find_by_named_law.return_value = rows
    processor.airtable_client = client
    return processor


def test_load_named_law_context_uses_registry_text_for_idas_law():
    # No Airtable companion rows at all — the registry entry alone must still
    # produce the SB172 / Office of Liaison context (G4/G6: registry is authoritative).
    processor = _processor_with_airtable([])
    url = "https://legiscan.com/OK/bill/HB4128/2024"
    ctx = processor._load_named_law_context(url, HB4128_TEXT)
    assert "SB172" in ctx
    assert "Office of Liaison" in ctx
    assert "Prior named-law context" in ctx
    processor.airtable_client.find_by_named_law.assert_called()
    call_kw = processor.airtable_client.find_by_named_law.call_args
    assert call_kw.args[0] == "Ida's Law"
    assert call_kw.kwargs.get("state") == "OK"


def test_load_named_law_context_includes_airtable_companion_after_registry():
    processor = _processor_with_airtable(
        [
            {
                "id": "recFailed",
                "fields": {
                    "Name": "Ida's Law attempt (SB230 — failed)",
                    "Bill Number": "SB230",
                    "State": "OK",
                    "Status": "Failed",
                    "Summary": "Failed companion attempt.",
                    "Bill Overview (Link)": "https://legiscan.com/OK/bill/SB230/2022",
                },
            },
        ]
    )
    url = "https://legiscan.com/OK/bill/HB4128/2024"
    ctx = processor._load_named_law_context(url, HB4128_TEXT)
    # Registry text (SB172, from the human-written entry) comes before any
    # Airtable-sourced companion row.
    assert ctx.index("SB172") < ctx.index("SB230")


def test_load_named_law_context_excludes_current_bill_number():
    processor = _processor_with_airtable(
        [
            {
                "id": "recSelf",
                "fields": {
                    "Name": "Ida's Law implementation appropriation (HB4128)",
                    "Bill Number": "HB4128",
                    "State": "OK",
                    "Status": "Failed",
                    "Summary": "This is the current bill — should be excluded.",
                    "Bill Overview (Link)": "https://legiscan.com/OK/bill/HB4128/2024",
                },
            },
        ]
    )
    ctx = processor._load_named_law_context(
        "https://legiscan.com/OK/bill/HB4128/2024",
        HB4128_TEXT,
    )
    assert "current bill" not in ctx


def test_compose_related_context_includes_named_law_for_legiscan():
    processor = _processor_with_airtable([])
    processor.gov_processor = MagicMock()
    processor.gov_processor.is_gov_url.return_value = False
    ctx = processor._compose_related_context(
        "https://legiscan.com/OK/bill/HB4128/2024",
        HB4128_TEXT,
    )
    assert "Office of Liaison" in ctx


def test_load_named_law_context_fetches_registry_text_for_bare_mention():
    # G4 (verified failure case): a bare reference with no implement/amend/fund verb
    # must still resolve — no verb requirement to recognize the instrument.
    processor = _processor_with_airtable([])
    text = "This measure is consistent with Savanna's Act and its goals."
    ctx = processor._load_named_law_context(
        "https://legiscan.com/NM/bill/HB1/2024", text
    )
    assert "Savanna's Act" in ctx or "5701" in ctx or "guidelines" in ctx.lower()


def test_load_named_law_context_empty_when_no_registry_instrument_named():
    processor = _processor_with_airtable([])
    text = "Memorial event honoring community members lost to violence."
    assert (
        processor._load_named_law_context(
            "https://legiscan.com/OK/bill/HB4128/2024", text
        )
        == ""
    )
    processor.airtable_client.find_by_named_law.assert_not_called()


def test_find_by_named_law_never_queries_pending_table():
    # G6: the poisoning loop — an unreviewed Pending AI draft's own summary must
    # never be read back in as if it were the parent law's authoritative text.
    from airtable_client import AirtableClient

    client = AirtableClient.__new__(AirtableClient)
    client.live_table = MagicMock()
    client.pending_table = MagicMock()
    client.live_table.all.return_value = []

    client.find_by_named_law("Ida's Law", state="OK")

    client.live_table.all.assert_called_once()
    client.pending_table.all.assert_not_called()


def test_find_by_named_law_state_filter_includes_national_and_us():
    # G5 (verified failure case): a state-filtered search must not miss the national
    # record for a law a state bill cites.
    from airtable_client import AirtableClient

    client = AirtableClient.__new__(AirtableClient)
    client.live_table = MagicMock()
    client.pending_table = MagicMock()
    client.live_table.all.return_value = []

    client.find_by_named_law("Savanna's Act", state="NM")

    formula = client.live_table.all.call_args.kwargs.get("formula") or client.live_table.all.call_args.args[0]
    assert "NM" in formula
    assert "NATIONAL" in formula
    assert "US" in formula
