from analysis_context import (
    extract_named_laws,
    format_named_law_context,
    has_mmiwr_gender_inclusive_framing,
    merge_analysis_text,
    needs_named_law_context,
    needs_related_program_context,
    parent_program_urls,
    rank_named_law_entries,
    state_from_bill_url,
)


def test_parent_program_urls_mmip_resources():
    url = "https://www.iad.nm.gov/programs/missing-murdered-indigenous-persons/mmip-resources/"
    assert parent_program_urls(url) == [
        "https://www.iad.nm.gov/programs/missing-murdered-indigenous-persons/",
        "https://www.iad.nm.gov/programs/",
    ]


def test_parent_program_urls_shallow_path():
    assert parent_program_urls("https://www.iad.nm.gov/programs/") == []
    assert parent_program_urls("https://www.justice.gov/opa/pr/example") == [
        "https://www.justice.gov/opa/pr/",
        "https://www.justice.gov/opa/",
    ]


def test_needs_related_program_context_resource_list():
    text = "Coalition to Stop Violence Against Native Women. Shelter hotline 505-243-9199."
    assert needs_related_program_context(text) is True


def test_needs_related_program_context_when_hb_named():
    text = "Governor signed House Bill 278 establishing the MMIP Advisory Council Act."
    assert needs_related_program_context(text) is False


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


def test_needs_named_law_context_false_without_impl_signal():
    # Bare mention without implement/amend/appropriate language — skip enrichment.
    text = "Community members gathered to remember victims under the banner of Ida's Law awareness."
    assert extract_named_laws(text) == ["Ida's Law"]
    assert needs_named_law_context(text) is False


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
    assert has_mmiwr_gender_inclusive_framing(
        "New Mexico MMIWR State Response Plan"
    )
    assert has_mmiwr_gender_inclusive_framing(
        "Missing and Murdered Indigenous Women and Relatives Task Force"
    )
    assert has_mmiwr_gender_inclusive_framing(
        "Women & Relatives", "Indigenous Women & Relatives advisory body"
    )
    assert not has_mmiwr_gender_inclusive_framing(
        "Missing and Murdered Indigenous Women and Girls study"
    )
