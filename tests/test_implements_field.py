"""G9: ``Bill Number`` must hold only this document's own number, never the parent
instrument it implements — that collision is what made the NM SJM2 bill
(recioL037qKfpufOG) and the NM DOJ page implementing it (recAt9YNGiWt8rJpg) look like
duplicates under state+bill-number dedup (GOLD_SET.md entry 24).
"""

from unittest.mock import MagicMock

from analysis_schema import GovMetadata
from bill_processor import BillProcessor


def test_gov_metadata_schema_separates_bill_number_and_implements():
    metadata = GovMetadata.model_validate(
        {
            "state": "NM",
            "title": "NM MMIP Resources",
            "bill_number": "",
            "implements": "HB278",
        }
    )
    assert metadata.bill_number == ""
    assert metadata.implements == "HB278"


def test_get_bill_details_keeps_own_number_empty_when_only_implementing():
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    processor.compiled_bill.update(
        {
            "bill_text_url": "https://www.iad.nm.gov/programs/mmip-resources/",
            "decoded_text": "NM MMIP Resources directory implementing HB278.",
        }
    )
    metadata = GovMetadata.model_validate(
        {
            "state": "NM",
            "title": "NM MMIP Resources",
            "bill_number": "",
            "implements": "HB278",
        }
    )
    processor.analyzer.extract_gov_metadata = MagicMock(return_value=(metadata, []))

    ok, _ = processor.get_bill_details(None)

    assert ok
    assert processor.compiled_bill["bill"]["bill_number"] == ""
    assert processor.compiled_bill["implements"] == "HB278"

    ok, _ = processor.parse_bill_object()
    assert ok
    fields = processor.compiled_bill["bill_data"]
    assert fields["Bill Number"] == ""
    assert fields["Implements"] == "HB278"


def test_implements_is_dropped_from_airtable_write_until_schema_approved():
    from airtable_coercion import coerce_bill_fields

    out = coerce_bill_fields({"State": "NM", "Bill Number": "", "Implements": "HB278"})
    # "Implements" isn't an approved Airtable column yet (see docs/ANALYSIS_EVAL_PLAN.md
    # S1/G9) — coerce_bill_fields must silently drop it, not write an unknown field.
    assert "Implements" not in out
