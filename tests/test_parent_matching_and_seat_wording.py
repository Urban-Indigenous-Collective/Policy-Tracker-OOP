"""Earlier laws a bill names only by its own wording, the grant and alert rules, and the
hold on seat wording answered No (UIC review, 2026-12-05)."""

from __future__ import annotations

from analysis_context import extract_named_instruments, seat_wording
from constants import REPRESENTATION_RUBRIC
from instruments import InstrumentRegistry

BILLS = {
    "MN": ("extending the deadline for the task force on missing and murdered indigenous women", "mn-2019-mmiw-task-force"),
    "CO": ("CONCERNING THE DUTIES OF THE OFFICE OF LIAISON FOR MISSING AND MURDERED INDIGENOUS RELATIVES", "co-sb22-150-ommir"),
    "NM": ("to continue and further the work of the missing and murdered indigenous peoples task force", "nm-sjm2-2024"),
}


def _ids(text, state=None):
    return [i.id for i in extract_named_instruments(text, state)]


def test_in_state_wording_finds_the_earlier_law():
    for state, (text, expected) in BILLS.items():
        assert expected in _ids(text, state)


def test_in_state_wording_is_ignored_elsewhere():
    for state, (text, expected) in BILLS.items():
        assert expected not in _ids(text, "WI")
        assert expected not in _ids(text)


def test_membership_wording_is_attached():
    reg = InstrumentRegistry()
    assert "11 federally recognized tribal governments" in " ".join(reg.get("mn-2019-mmiw-task-force").text_excerpts)
    assert "Jicarilla Apache Nation" in " ".join(reg.get("nm-sjm2-2024").text_excerpts)
    assert "UTE MOUNTAIN UTE TRIBE" in " ".join(reg.get("co-sb22-150-ommir").text_excerpts)


def test_grant_and_alert_rules_are_in_the_rubric():
    assert "every eligible grant recipient is, or must partner with, a Tribe" in REPRESENTATION_RUBRIC
    assert "guaranteed way to use it, even if they may choose not to" in REPRESENTATION_RUBRIC


def test_seat_wording_is_spotted_across_line_numbers():
    assert seat_wording("Members shall be representative of the 6 communities experiencing this crisis")
    assert seat_wording("", "a director who is a person closely connected to a Tribe or Indigenous community")
    assert seat_wording("four or more representatives for tribal governments")


def test_consultation_alone_is_not_seat_wording():
    assert not seat_wording("The office shall consult with Indian tribes and urban Indian organizations.")
    assert not seat_wording("Missing and murdered Indigenous people awareness month.")
    assert not seat_wording("Hanna Harris, a member of the Northern Cheyenne Tribe, was reported missing.")
