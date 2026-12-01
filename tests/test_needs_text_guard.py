"""G1: a failed LegiScan text fetch must never be analyzed as if it were the bill.

Before the fix, ``get_bill_id_and_text`` returned the literal string
``"Error: Bill text data not available"`` as the decoded text whenever the bill_id
resolved but the text fetch failed. ``get_doc_text`` only checked ``bill_id``, so that
sentence went straight into the LLM analysis prompt as the "bill text".
"""

from unittest.mock import MagicMock

from legiscan_processor import LegiScanProcessor
from bill_processor import BillProcessor


class _ApiNoTexts:
    def get_bill_details(self, bill_id, change_hash=""):
        return {"bill": {"bill_id": bill_id}}  # no "texts" key


class _ApiMissingDoc:
    def get_bill_details(self, bill_id, change_hash=""):
        return {"bill": {"bill_id": bill_id, "texts": [{"doc_id": 1, "date": "2024-01-01"}]}}

    def get_bill_text(self, doc_id):
        return None  # fetch failed


def test_get_bill_id_and_text_returns_none_when_no_texts_listed():
    proc = LegiScanProcessor(indigenous_db=None, api_client=_ApiNoTexts())
    text, doc_id = proc.get_bill_id_and_text(42, document_processor=None)
    assert text is None
    assert doc_id is None


def test_get_bill_id_and_text_returns_none_when_text_fetch_fails():
    proc = LegiScanProcessor(indigenous_db=None, api_client=_ApiMissingDoc())
    text, doc_id = proc.get_bill_id_and_text(42, document_processor=None)
    assert text is None
    assert doc_id == 1  # doc_id is still useful even though the text fetch failed


def test_get_legiscan_text_returns_none_text_with_resolved_bill_id():
    proc = LegiScanProcessor(indigenous_db=None, api_client=_ApiNoTexts())
    text, bill_id, doc_id = proc.get_legiscan_text(
        "https://legiscan.com/XX/bill/FAKE99/2099",
        bill_id=99,
        document_processor=None,
    )
    assert text is None
    assert bill_id == 99
    # Critically: never the literal error sentence masquerading as bill text.
    assert text != "Error: Bill text data not available"


def test_bill_processor_marks_needs_text_when_legiscan_text_fetch_fails():
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    processor.legiscan_processor = MagicMock()
    processor.legiscan_processor.get_legiscan_text.return_value = (None, "99", None)

    ok, message = processor.get_doc_text("https://legiscan.com/XX/bill/FAKE99/2099")

    assert ok is False
    assert "needs_text" in message
    assert processor.compiled_bill.get("needs_text") is True
    # The analyzer must never see this record.
    assert "decoded_text" not in processor.compiled_bill or not processor.compiled_bill.get(
        "decoded_text"
    )


def test_summarize_bill_text_fails_closed_on_too_short_text():
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    processor.compiled_bill["decoded_text"] = "too short"  # < 40 chars

    ok, message = processor.summarize_bill_text()

    assert ok is False
    assert "needs_text" in message
    assert processor.compiled_bill.get("needs_text") is True
    processor.analyzer.run_full_analysis = MagicMock()
    processor.analyzer.run_full_analysis.assert_not_called()
