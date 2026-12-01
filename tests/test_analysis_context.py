import pytest

from analysis_context import (
    extract_named_laws,
    format_named_law_context,
    has_expanded_gender_framing,
    is_press_release_url,
    merge_analysis_text,
    needs_named_law_context,
    needs_related_program_context,
    parent_program_urls,
    rank_named_law_entries,
    state_from_bill_url,
)
from analysis_context import _looks_like_listing_page  # noqa: PLC2701 - test-only access


def test_parent_program_urls_mmip_resources():
    url = "https://www.iad.nm.gov/programs/missing-murdered-indigenous-persons/mmip-resources/"
    assert parent_program_urls(url) == [
        "https://www.iad.nm.gov/programs/missing-murdered-indigenous-persons/",
        "https://www.iad.nm.gov/programs/",
    ]


def test_parent_program_urls_shallow_path():
    assert parent_program_urls("https://www.iad.nm.gov/programs/") == []


def test_parent_program_urls_skips_press_release_ancestry():
    # G2 (verified failure case): justice.gov press-release ancestors are listing
    # pages of unrelated headlines, not program context. Never fetch them.
    assert parent_program_urls("https://www.justice.gov/opa/pr/example") == []
    assert parent_program_urls("https://www.justice.gov/usao-nm/pr/some-release") == []


def test_is_press_release_url():
    assert is_press_release_url("https://www.justice.gov/usao-nm/pr/some-release")
    assert is_press_release_url("https://www.justice.gov/news/some-release")
    assert is_press_release_url("https://www.justice.gov/opa/press/some-release")
    assert is_press_release_url("https://www.justice.gov/media/123/dl")
    assert not is_press_release_url("https://www.iad.nm.gov/programs/mmip-resources/")


def test_looks_like_listing_page_detects_headline_feed():
    headlines = "\n".join(f"Headline {i} about an unrelated case" for i in range(20))
    assert _looks_like_listing_page(headlines) is True
    prose = (
        "The Missing and Murdered Indigenous Persons Regional Outreach Program "
        "provides training, technical assistance, and victim services coordination "
        "across participating field offices and tribal partners, consistent with "
        "the Department's ongoing commitments under the MMIP Initiative."
    )
    assert _looks_like_listing_page(prose) is False


def test_needs_related_program_context_resource_list():
    text = "Coalition to Stop Violence Against Native Women. Shelter hotline 505-243-9199."
    assert needs_related_program_context(text) is True


def test_needs_related_program_context_when_hb_named():
    text = "Governor signed House Bill 278 establishing the MMIP Advisory Council Act."
    assert needs_related_program_context(text) is False


def test_needs_related_program_context_generic_task_force_mention_is_not_authority():
    # G3 (verified failure case): a bare "contact the task force" mention used to
    # match the old generic alternatives and wrongly look like an authority cite.
    text = "For more information, contact the task force or visit the advisory council page."
    assert needs_related_program_context(text) is True


def test_merge_analysis_text_labels_related():
    merged = merge_analysis_text("Primary resources list.", "HB 278 created the task force.")
    assert merged.startswith("Primary resources list.")
    assert "Related context" in merged
    assert "prior named law" in merged
    assert "HB 278 created the task force." in merged


def test_extract_named_laws_idas():
    text = (
        "An Act requiring implementation of Ida's Law; appropriating funds to the "
        "Office of Liaison for Missing and Murdered Indigenous Persons."
    )
    assert extract_named_laws(text) == ["Ida's Law"]
    assert needs_named_law_context(text) is True


def test_needs_named_law_context_true_even_without_impl_signal():
    # G4: no verb requirement — a bare mention (no implement/amend/fund verb) still
    # resolves against the registry. Previously this skipped enrichment entirely;
    # now the relationship is just labeled "references" rather than "implements".
    text = "Community members gathered to remember victims under the banner of Ida's Law awareness."
    assert extract_named_laws(text) == ["Ida's Law"]
    assert needs_named_law_context(text) is True


def test_needs_named_law_context_true_for_bare_reference_no_verb():
    # G4 (verified failure case): "Consistent with Savanna's Act" previously never
    # triggered context because "consistent with" isn't an implement/amend/fund verb.
    text = "This bill's approach is consistent with Savanna's Act."
    assert extract_named_laws(text) == ["Savanna's Act"]
    assert needs_named_law_context(text) is True


def test_extract_named_laws_savanna_and_not_invisible():
    text = "This measure amends Savanna's Act protocols and references the Not Invisible Act."
    assert extract_named_laws(text) == ["Savanna's Act", "Not Invisible Act"]
    assert needs_named_law_context(text) is True


def test_state_from_bill_url():
    assert state_from_bill_url("https://legiscan.com/OK/bill/HB4128/2024") == "OK"
    assert state_from_bill_url("https://www.iad.nm.gov/programs/") is None


def test_rank_named_law_entries_prefers_passed_enacted():
    ranked = rank_named_law_entries(
        [
            {
                "name": "Ida's Law attempt (SB230 — failed)",
                "status": "Failed",
                "summary": "Failed attempt.",
            },
            {
                "name": "Ida's Law (SB172 — enacted)",
                "status": "Passed",
                "summary": "Creates Office of Liaison.",
            },
        ]
    )
    assert ranked[0]["name"].startswith("Ida's Law (SB172")


def test_format_named_law_context():
    text = format_named_law_context(
        [
            {
                "name": "Ida's Law (SB172 — enacted)",
                "bill_number": "SB172",
                "state": "OK",
                "status": "Passed",
                "summary": "Creates the Office of Liaison for MMIP.",
            }
        ]
    )
    assert "SB172" in text
    assert "Office of Liaison" in text


def test_mmiwr_framing_is_gender_inclusive():
    assert has_expanded_gender_framing(
        "New Mexico MMIWR State Response Plan"
    )
    assert has_expanded_gender_framing(
        "Missing and Murdered Indigenous Women and Relatives Task Force"
    )
    assert has_expanded_gender_framing(
        "Women & Relatives", "Indigenous Women & Relatives advisory body"
    )
    assert not has_expanded_gender_framing(
        "Missing and Murdered Indigenous Women and Girls study"
    )


@pytest.mark.parametrize(
    "text",
    [
        "Missing and Murdered Indigenous Persons Justice Program",
        "the crisis of missing or murdered indigenous people",
        "Missing/murdered Indigenous People; report",
        "Office of Missing and Murdered Indigenous Relatives",
        "Murdered and Missing Indigenous Relatives Amendments",
        "Missing and Murdered Native American Persons",
        "Missing and Murdered Indigenous Women and People Task Force",
        "Missing and Murdered Indigenous Women, Girls, and Two-Spirit People",
        "the MMIP coordinator",
        "an MMIR office",
        "to commemorate missing or murdered indigenous 32 persons",
    ],
)
def test_framing_expanded_past_women_only_is_gender_inclusive(text):
    assert has_expanded_gender_framing(text)


@pytest.mark.parametrize(
    "text",
    [
        "Missing and Murdered Indigenous Women",
        "Missing and Murdered Indigenous Women and Girls awareness day",
        "missing and murdered indigenous women and children",
        "MMIW and MMIWG",
        "Missing and Murdered Native American Women Task Force",
        "a missing person report for persons with disabilities",
    ],
)
def test_women_only_framing_is_not_upgraded(text):
    assert not has_expanded_gender_framing(text)

