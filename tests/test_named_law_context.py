"""Named prior-law lineage enrichment for LegiScan trailer / appropriation bills."""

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


def test_load_named_law_context_pulls_enacted_idas_summary():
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
            {
                "id": "recEnacted",
                "fields": {
                    "Name": "Ida's Law (SB172 — enacted)",
                    "Bill Number": "SB172",
                    "State": "OK",
                    "Status": "Passed",
                    "Summary": (
                        "Creates the Office of Liaison for Missing and Murdered "
                        "Indigenous Persons under OSBI."
                    ),
                    "Bill Overview (Link)": "https://legiscan.com/OK/bill/SB172/2021",
                },
            },
        ]
    )
    url = "https://legiscan.com/OK/bill/HB4128/2024"
    ctx = processor._load_named_law_context(url, HB4128_TEXT)
    assert "SB172" in ctx
    assert "Office of Liaison" in ctx
    assert "Prior named-law tracker records" in ctx
    # Prefer enacted/passed first; max_entries=2 may include both.
    assert ctx.index("SB172") < ctx.index("SB230") or "SB230" not in ctx
    processor.airtable_client.find_by_named_law.assert_called()
    call_kw = processor.airtable_client.find_by_named_law.call_args
    assert call_kw.args[0] == "Ida's Law"
    assert call_kw.kwargs.get("state") == "OK"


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
            {
                "id": "recEnacted",
                "fields": {
                    "Name": "Ida's Law (SB172 — enacted)",
                    "Bill Number": "SB172",
                    "State": "OK",
                    "Status": "Passed",
                    "Summary": "Parent law creating the Office of Liaison.",
                    "Bill Overview (Link)": "https://legiscan.com/OK/bill/SB172/2021",
                },
            },
        ]
    )
    ctx = processor._load_named_law_context(
        "https://legiscan.com/OK/bill/HB4128/2024",
        HB4128_TEXT,
    )
    assert "Parent law creating" in ctx
    assert "current bill" not in ctx


def test_compose_related_context_includes_named_law_for_legiscan():
    processor = _processor_with_airtable(
        [
            {
                "id": "recEnacted",
                "fields": {
                    "Name": "Ida's Law (SB172 — enacted)",
                    "Bill Number": "SB172",
                    "State": "OK",
                    "Status": "Passed",
                    "Summary": "Creates Office of Liaison.",
                    "Bill Overview (Link)": "https://legiscan.com/OK/bill/SB172/2021",
                },
            }
        ]
    )
    processor.gov_processor = MagicMock()
    processor.gov_processor.is_gov_url.return_value = False
    ctx = processor._compose_related_context(
        "https://legiscan.com/OK/bill/HB4128/2024",
        HB4128_TEXT,
    )
    assert "Creates Office of Liaison" in ctx


def test_load_named_law_context_empty_without_signal():
    processor = _processor_with_airtable([])
    text = "Memorial event referencing Ida's Law awareness in the community."
    assert processor._load_named_law_context(
        "https://legiscan.com/OK/bill/HB4128/2024", text
    ) == ""
    processor.airtable_client.find_by_named_law.assert_not_called()
