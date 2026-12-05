"""A report of a meeting is checked against verified accounts of who attended."""

from __future__ import annotations

from analysis_context import companion_source_context, needs_attendance_check

ROUNDTABLE = (
    "https://www.justice.gov/archives/opa/pr/readout-departments-justice-and-interior-"
    "roundtable-media-coverage-missing-or-murdered"
)


def test_verified_account_names_the_survivors():
    block = companion_source_context(ROUNDTABLE + "/")
    assert "members of the media, and survivors" in block
    assert "https://www.doi.gov/pressreleases/" in block


def test_other_documents_get_nothing_added():
    assert companion_source_context("https://legiscan.com/AK/bill/SB151/2023") == ""


def test_meeting_without_a_verified_account_is_flagged():
    text = "Officials convened a roundtable discussion with Tribal leaders."
    assert needs_attendance_check(text, "", "press_release")
    assert not needs_attendance_check(text, companion_source_context(ROUNDTABLE), "press_release")
    assert not needs_attendance_check(text, "", "bill")
    assert not needs_attendance_check("The department shall report annually.", "", "press_release")
