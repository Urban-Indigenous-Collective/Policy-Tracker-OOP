"""LegiScan "Bill Text" must link to a text version, not the bill overview page."""

from bill_processor import BillProcessor
from legiscan_processor import LegiScanProcessor, latest_text_entry

OVERVIEW = "https://legiscan.com/AK/bill/HR10/2019"
TEXT_V1 = "https://legiscan.com/AK/text/HR10/id/111"
TEXT_V2 = "https://legiscan.com/AK/text/HR10/id/222"


def _details(texts):
    return {
        "bill": {
            "bill_id": 1,
            "state": "AK",
            "bill_number": "HR10",
            "title": "Reauthorize Violence Against Women Act",
            "url": OVERVIEW,
            "status": 4,
            "history": [],
            "sponsors": [],
            "texts": texts,
        }
    }


TWO_VERSIONS = [
    {"doc_id": 111, "date": "2019-03-01", "url": TEXT_V1, "state_link": "https://example.gov/v1.pdf"},
    {"doc_id": 222, "date": "2019-06-13", "url": TEXT_V2, "state_link": "https://example.gov/v2.pdf"},
]


def _processor():
    return LegiScanProcessor(indigenous_db=None, api_client=None)


def test_latest_text_entry_prefers_newest_date_over_position():
    texts = [TWO_VERSIONS[1], TWO_VERSIONS[0]]  # newest listed first
    assert latest_text_entry(texts)["doc_id"] == 222


def test_latest_text_entry_without_dates_uses_last_position():
    texts = [{"doc_id": 1}, {"doc_id": 2}]
    assert latest_text_entry(texts)["doc_id"] == 2
    assert latest_text_entry([]) is None


def test_text_link_is_latest_version_not_overview():
    link = _processor().get_latest_text_link(_details(TWO_VERSIONS))
    assert link == TEXT_V2
    assert link != OVERVIEW


def test_text_link_prefers_the_analyzed_version():
    link = _processor().get_latest_text_link(_details(TWO_VERSIONS), doc_id="111")
    assert link == TEXT_V1


def test_text_link_falls_back_to_state_link_then_empty():
    only_state = [{"doc_id": 5, "date": "2020-01-01", "state_link": "https://example.gov/x.pdf"}]
    assert _processor().get_latest_text_link(_details(only_state)) == "https://example.gov/x.pdf"
    assert _processor().get_latest_text_link(_details([])) == ""
    assert _processor().get_latest_text_link("Invalid Bill ID") == ""


class _FakeApi:
    def __init__(self, details):
        self.details = details

    def get_bill_details(self, bill_id, change_hash=""):
        return self.details


def test_bill_text_field_differs_from_overview_after_get_bill_details():
    proc = BillProcessor(
        api_client=_FakeApi(_details(TWO_VERSIONS)),
        llm_provider=None,
        document_processor=None,
        indigenous_db=None,
    )
    # State after get_doc_text for a LegiScan URL: bill_text_url is the overview URL given.
    proc.compiled_bill.update({"bill_text_url": OVERVIEW, "doc_id": "222", "decoded_text": "x"})
    ok, _ = proc.get_bill_details(1)
    assert ok
    assert proc.compiled_bill["bill_text_url"] == TEXT_V2

    ok, _ = proc.parse_bill_object()
    assert ok
    fields = proc.compiled_bill["bill_data"]
    assert fields["Bill Overview (Link)"] == OVERVIEW
    assert fields["Bill Text"] == TEXT_V2
    assert fields["Bill Text"] != fields["Bill Overview (Link)"]


def test_bill_text_keeps_overview_when_getbill_lists_no_texts():
    proc = BillProcessor(
        api_client=_FakeApi(_details([])),
        llm_provider=None,
        document_processor=None,
        indigenous_db=None,
    )
    proc.compiled_bill.update({"bill_text_url": OVERVIEW, "doc_id": None, "decoded_text": "x"})
    ok, _ = proc.get_bill_details(1)
    assert ok
    assert proc.compiled_bill["bill_text_url"] == OVERVIEW
