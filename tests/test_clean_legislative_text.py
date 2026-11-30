"""Regression: MN engrossed page.line markers must not survive into eval quotes."""

from analysis_validator import format_quote_list
from document_processor import clean_extracted_legislative_text
from quote_repair import normalize_for_match, repair_quote_list


MN_HF111_FRAGMENT = """
the commissioner, in\u200b
1.9 consultation with the Minnesota Indian Affairs Council, shall appoint members to the Task\u200b
1.10 Force on Missing and Murdered Indigenous Women.
The task force may\u200b
1.13 also serve as a liaison between the commissioner and agencies and nongovernmental\u200b
1.14 organizations that provide services to victims, victims' families, and victims' communities.
The task force shall report to the chairs and ranking minority members\u200b
4.5 of the legislative committees with jurisdiction over public safety, human services, and state\u200b
4.6 government on the work of the task force,
"""


def test_strips_mn_page_line_markers_and_zwsp():
    cleaned = clean_extracted_legislative_text(MN_HF111_FRAGMENT)
    assert "1.9" not in cleaned
    assert "1.10" not in cleaned
    assert "4.5" not in cleaned
    assert "\u200b" not in cleaned
    assert "consultation with the Minnesota Indian Affairs Council" in cleaned
    assert "Task Force on Missing and Murdered Indigenous Women" in cleaned


def test_joins_wrapped_lines_into_clauses():
    cleaned = clean_extracted_legislative_text(MN_HF111_FRAGMENT)
    assert "shall appoint members to the Task Force on Missing and Murdered Indigenous Women." in cleaned
    assert "nongovernmental organizations that provide services" in cleaned


def test_preserves_mid_sentence_decimals_and_statute_cites():
    raw = (
        "The commissioner shall allocate 2.5 million dollars under "
        "Minnesota Statutes, section 299A.85, subdivision 2.\n"
    )
    cleaned = clean_extracted_legislative_text(raw)
    assert "2.5 million" in cleaned
    assert "299A.85" in cleaned


def test_format_quote_list_scrubs_markers_from_items():
    items = [
        "1.9 consultation with the Minnesota Indian Affairs Council, shall appoint members to the Task",
        "1.10 Force on Missing and Murdered Indigenous Women",
    ]
    rendered = format_quote_list(items)
    assert "1.9" not in rendered
    assert "1.10" not in rendered
    assert "consultation with the Minnesota Indian Affairs Council" in rendered


def test_repair_quote_list_returns_clean_spans():
    source = clean_extracted_legislative_text(MN_HF111_FRAGMENT)
    dirty_quotes = [
        "1.9 consultation with the Minnesota Indian Affairs Council, shall appoint members to the Task",
        "1.13 also serve as a liaison between the commissioner and agencies",
    ]
    repaired, warnings = repair_quote_list(dirty_quotes, source)
    assert not warnings
    assert repaired
    for q in repaired:
        assert not q.lstrip().startswith(("1.9", "1.13", "4.5"))
        assert "1.9" not in q


def test_normalize_for_match_ignores_leading_page_line_marker():
    assert "consultation" in normalize_for_match("1.9 consultation with the council")
    assert normalize_for_match("1.9 consultation") == normalize_for_match("consultation")
