"""Archived-copy and original-file links for records whose source page is gone or blocked."""

import json

from public_api import source_archive
from public_api.serialize import record_to_bill_dto
from public_api.source_archive import (
    SOURCE_ARCHIVE_PATH,
    archive_links,
    normalize_source_url,
    parse_entries,
)

PAGE = "https://www.doj.state.wi.us/missing-and-murdered-indigenous-women-task-force"
PAGE_COPY = f"https://web.archive.org/web/20210301000000/{PAGE}"
PDF = "https://example.gov/files/Executive-Order.pdf"
PDF_COPY = f"https://web.archive.org/web/20220101000000/{PDF}"
PDF_RAW = f"https://web.archive.org/web/20220101000000id_/{PDF}"


def _write(tmp_path, entries):
    path = tmp_path / "source_archive.json"
    path.write_text(json.dumps(entries))
    source_archive._load.cache_clear()
    return path


def test_normalize_ignores_scheme_www_slash_fragment_and_host_case():
    assert normalize_source_url("https://WWW.Example.gov/a/b/#x") == normalize_source_url(
        "http://example.gov/a/b"
    )
    # Path case matters: some agencies' uploads are case-sensitive.
    assert normalize_source_url("https://x.gov/A.pdf") != normalize_source_url("https://x.gov/a.pdf")


def test_page_gets_archived_copy_but_no_original_file(tmp_path):
    path = _write(
        tmp_path,
        [{"url": PAGE, "archived_url": PAGE_COPY, "original_file_url": f"https://web.archive.org/web/20210301000000id_/{PAGE}"}],
    )
    assert archive_links(PAGE + "/", path=path) == {"archivedUrl": PAGE_COPY, "originalFileUrl": ""}


def test_pdf_gets_both_links(tmp_path):
    path = _write(tmp_path, [{"url": PDF, "archived_url": PDF_COPY, "original_file_url": PDF_RAW}])
    assert archive_links(PDF, path=path) == {"archivedUrl": PDF_COPY, "originalFileUrl": PDF_RAW}


def test_unlisted_source_gets_nothing(tmp_path):
    path = _write(tmp_path, [{"url": PDF, "archived_url": PDF_COPY}])
    assert archive_links("https://example.gov/other", path=path) == {"archivedUrl": "", "originalFileUrl": ""}
    assert archive_links("", path=path) == {"archivedUrl": "", "originalFileUrl": ""}


def test_links_that_do_not_match_their_source_are_dropped():
    entries = [
        # archive link for a different page
        {"url": PAGE, "archived_url": f"https://web.archive.org/web/20210301000000/{PDF}"},
        # not a Wayback capture
        {"url": "https://a.gov/x", "archived_url": "https://mirror.example.com/a.gov/x"},
        # the banner form must not be the raw id_ form
        {"url": "https://a.gov/y", "archived_url": "https://web.archive.org/web/20210301000000id_/https://a.gov/y"},
        # raw file from a different capture than the archived copy
        {"url": PDF, "archived_url": PDF_COPY, "original_file_url": f"https://web.archive.org/web/20190101000000id_/{PDF}"},
    ]
    table = parse_entries(entries)
    assert normalize_source_url(PAGE) not in table
    assert normalize_source_url("https://a.gov/x") not in table
    assert normalize_source_url("https://a.gov/y") not in table
    assert table[normalize_source_url(PDF)] == {"archivedUrl": PDF_COPY, "originalFileUrl": ""}


def test_missing_or_broken_file_means_no_links(tmp_path):
    source_archive._load.cache_clear()
    assert archive_links(PAGE, path=tmp_path / "absent.json")["archivedUrl"] == ""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert archive_links(PAGE, path=bad)["archivedUrl"] == ""


def test_dto_carries_archive_links(monkeypatch):
    monkeypatch.setattr(
        "public_api.serialize.archive_links",
        lambda url: {"archivedUrl": PAGE_COPY, "originalFileUrl": ""} if url == PAGE else {"archivedUrl": "", "originalFileUrl": ""},
    )
    dto = record_to_bill_dto({"id": "recABC123", "fields": {"Bill Overview (Link)": PAGE}})
    assert dto["archivedUrl"] == PAGE_COPY and dto["originalFileUrl"] == ""
    other = record_to_bill_dto({"id": "recABC124", "fields": {"Bill Overview (Link)": "https://legiscan.com/x"}})
    assert other["archivedUrl"] == "" and other["originalFileUrl"] == ""


def test_shipped_file_entries_all_pass_the_checks():
    """Every entry in the checked-in list must survive parse_entries, so none is silently hidden."""
    entries = json.loads(SOURCE_ARCHIVE_PATH.read_text())
    table = parse_entries(entries)
    assert len(table) == len(entries)
    for entry in entries:
        assert entry.get("verified"), entry["url"]
        links = table[normalize_source_url(entry["url"])]
        assert links["originalFileUrl"] == (entry.get("original_file_url") or "")
