"""gov_processor analysis fetch must send a browser User-Agent."""

from unittest.mock import MagicMock, patch

from discovery.fetchers import BROWSER_UA
from gov_processor import GovProcessor


def test_get_gov_document_text_sends_browser_ua():
    doc = MagicMock()
    doc.strip_html_tags.return_value = "hello mmip text"
    processor = GovProcessor(doc, indigenous_db=MagicMock())
    processor.federal_register_api = MagicMock()
    processor.federal_register_api.is_federal_register_url.return_value = False

    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "text/html"}
    response.content = b"<html><body>hello mmip text</body></html>"

    with patch("gov_processor.requests.get", return_value=response) as get:
        text, err = processor.get_gov_document_text(
            "https://www.michigan.gov/ag/initiatives/mmip"
        )

    assert err is None
    assert text == "hello mmip text"
    get.assert_called_once()
    _, kwargs = get.call_args
    assert kwargs["headers"]["User-Agent"] == BROWSER_UA
    assert kwargs.get("timeout") == 60


def test_justice_gov_uses_browser_gated_fetch_not_plain_requests():
    doc = MagicMock()
    processor = GovProcessor(doc, indigenous_db=MagicMock())
    processor.federal_register_api = MagicMock()
    processor.federal_register_api.is_federal_register_url.return_value = False

    body = b"<html><body>U.S. Attorney and FBI Announce Missing and Murdered Indigenous Persons Initiative</body></html>"
    with patch("doj_press_api.fetch_release_text", return_value=None), patch("gov_processor.requests.get") as get, patch(
        "gov_processor.fetch_justice_gov_content",
        return_value=(body, "hash", "text/html"),
    ) as fetch, patch(
        "gov_processor.extract_document_text",
        return_value="U.S. Attorney and FBI Announce Missing and Murdered Indigenous Persons Initiative",
    ):
        text, err = processor.get_gov_document_text(
            "https://www.justice.gov/usao-ak/pr/us-attorney-and-fbi-announce-missing-and-murdered-indigenous-persons-initiative"
        )

    assert err is None
    assert "Missing and Murdered" in text
    fetch.assert_called_once()
    get.assert_not_called()


def test_justice_gov_press_release_reads_doj_api_first():
    doc = MagicMock()
    processor = GovProcessor(doc, indigenous_db=MagicMock())
    processor.federal_register_api = MagicMock()
    processor.federal_register_api.is_federal_register_url.return_value = False
    with patch("doj_press_api.fetch_release_text", return_value="Title\n\nBody from the API") as api, patch(
        "gov_processor.fetch_justice_gov_content"
    ) as fetch:
        text, err = processor.get_gov_document_text(
            "https://www.justice.gov/usao-ak/pr/us-attorney-and-fbi-announce-missing-and-murdered-indigenous-persons-initiative"
        )
    assert err is None and text == "Title\n\nBody from the API"
    api.assert_called_once()
    fetch.assert_not_called()


def _processor_for_fallback():
    doc = MagicMock()
    doc.strip_html_tags.side_effect = lambda raw: raw.decode() if isinstance(raw, bytes) else raw
    processor = GovProcessor(doc, indigenous_db=MagicMock())
    processor.federal_register_api = MagicMock()
    processor.federal_register_api.is_federal_register_url.return_value = False
    return processor


def _response(status, body=b"<html>blocked</html>"):
    response = MagicMock()
    response.status_code = status
    response.headers = {"Content-Type": "text/html"}
    response.content = body
    return response


def test_waf_block_falls_back_to_headless_browser():
    # nysenate.gov (Cloudflare 403) and leg.colorado.gov (Heroku 406) refuse plain HTTP.
    processor = _processor_for_fallback()
    rendered = "<html>NY State Senate Bill 2023-S4266A task force on missing women</html>"
    for status in (403, 406):
        with patch("gov_processor.requests.get", return_value=_response(status)), patch(
            "gov_processor.fetch_html_via_browser", return_value=rendered
        ) as browser:
            text, err = processor.get_gov_document_text("https://www.nysenate.gov/legislation/bills/2023/S4266/amendment/A")
        assert err is None
        assert "S4266A" in text
        browser.assert_called_once()


def test_missing_page_does_not_try_browser():
    processor = _processor_for_fallback()
    with patch("gov_processor.requests.get", return_value=_response(404)), patch(
        "gov_processor.archived_copy_url", return_value=None
    ), patch("gov_processor.fetch_html_via_browser") as browser:
        text, err = processor.get_gov_document_text("https://leg.colorado.gov/bills/nope")
    assert text is None and "HTTP 404" in err
    browser.assert_not_called()


ALASKA = "https://gov.alaska.gov/proclamations/missing-and-murdered-indigenous-persons-awareness-day/"


def _availability(snapshot):
    r = MagicMock()
    r.json.return_value = {"archived_snapshots": {"closest": snapshot} if snapshot else {}}
    return r


def test_dead_page_uses_internet_archive_copy():
    processor = _processor_for_fallback()
    snapshot = {"available": True, "status": "200", "timestamp": "20220814000000"}
    archived_page = _response(200, b"<html>Missing and Murdered Indigenous Persons Awareness Day</html>")
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        if url == ALASKA:
            return _response(404)
        if "wayback/available" in url:
            assert kwargs["params"] == {"url": ALASKA}
            return _availability(snapshot)
        return archived_page

    with patch("gov_processor.requests.get", side_effect=fake_get), patch(
        "gov_processor.fetch_html_via_browser"
    ) as browser:
        text, err = processor.get_gov_document_text(ALASKA)

    assert err is None and "Awareness Day" in text
    assert calls[-1] == f"https://web.archive.org/web/20220814000000id_/{ALASKA}"
    browser.assert_not_called()


def test_dead_page_with_no_archive_copy_is_still_an_error():
    processor = _processor_for_fallback()

    def fake_get(url, **kwargs):
        return _availability(None) if "wayback/available" in url else _response(404)

    with patch("gov_processor.requests.get", side_effect=fake_get):
        text, err = processor.get_gov_document_text(ALASKA)
    assert text is None and "HTTP 404" in err


def test_failed_archive_fetch_keeps_the_original_404():
    processor = _processor_for_fallback()
    snapshot = {"available": True, "status": "200", "timestamp": "20220814000000"}

    def fake_get(url, **kwargs):
        if "wayback/available" in url:
            return _availability(snapshot)
        if "web.archive.org" in url:
            return _response(503)
        return _response(404)

    with patch("gov_processor.requests.get", side_effect=fake_get), patch(
        "gov_processor.fetch_html_via_browser"
    ) as browser:
        text, err = processor.get_gov_document_text(ALASKA)
    assert text is None and "HTTP 404" in err
    browser.assert_not_called()


def test_dead_pdf_does_not_check_archive():
    processor = _processor_for_fallback()
    with patch("gov_processor.requests.get", return_value=_response(404)), patch(
        "gov_processor.archived_copy_url"
    ) as archive:
        text, err = processor.get_gov_document_text("https://example.gov/plan.pdf")
    assert text is None
    archive.assert_not_called()


def test_blocked_pdf_does_not_try_browser():
    processor = _processor_for_fallback()
    with patch("gov_processor.requests.get", return_value=_response(403)), patch(
        "gov_processor.fetch_html_via_browser"
    ) as browser:
        text, err = processor.get_gov_document_text("https://example.gov/plan.pdf")
    assert text is None
    browser.assert_not_called()


def test_browser_also_blocked_is_an_error():
    processor = _processor_for_fallback()
    wall = "<html><title>Access Denied</title>errors.edgesuite.net</html>"
    with patch("gov_processor.requests.get", return_value=_response(403)), patch(
        "gov_processor.fetch_html_via_browser", return_value=wall
    ):
        text, err = processor.get_gov_document_text("https://www.nysenate.gov/x")
    assert text is None and "headless browser was blocked too" in err


def test_bot_wall_with_200_falls_back_to_browser():
    processor = _processor_for_fallback()
    wall = b"<html><head><meta http-equiv='refresh' content='0;url=?bm-verify=abc'></head></html>"
    with patch("gov_processor.requests.get", return_value=_response(200, wall)), patch(
        "gov_processor.fetch_html_via_browser", return_value="<html>real page text about MMIP</html>"
    ) as browser:
        text, err = processor.get_gov_document_text("https://www.michigan.gov/ag/mmip")
    assert err is None and "real page text" in text
    browser.assert_called_once()
