"""Tests for sponsor_utils indigenous annotation."""

from __future__ import annotations

from sponsor_utils import process_sponsors


class _FakeIndigenousDb:
    def __init__(self, entries: dict[str, dict]):
        self._entries = entries

    def get_indigenous_sponsor_entry(self, name: str):
        for key, entry in self._entries.items():
            if key.lower() in name.lower():
                return entry
        return None


def test_keeps_legiscan_district_over_wikipedia_career():
    db = _FakeIndigenousDb(
        {
            "Bryce Edgmon": {
                "name": "Bryce Edgmon",
                "ethnicity": "Yup'ik",
                "offices_held": "State representative 2007–present,speaker of the state house2017–2021",
            },
            "Lyman Hoffman": {
                "name": "Lyman Hoffman",
                "ethnicity": "Yup’ik",
                "offices_held": "State representative 1987–1991 and 1993–1995, state senator 1991–1993 and 1995–present",
            },
        }
    )
    _, indigenous = process_sponsors(
        "Rep Bryce Edgmon (I) - District HD-37, Sen Lyman Hoffman (D) - District SD-Y",
        db,
    )
    assert "District HD-37" in indigenous
    assert "District SD-Y" in indigenous
    assert "speaker of the state house" not in indigenous
    assert "1995–present" not in indigenous


def test_uses_mmip_coordinator_title_when_no_legiscan_role():
    db = _FakeIndigenousDb(
        {
            "Cedar Wilkie Gillette": {
                "name": "Cedar Wilkie Gillette",
                "ethnicity": "Mandan, Hidatsa, Arikara Nation",
                "offices_held": "MMIP Coordinator (District of Oregon)",
            },
        }
    )
    _, indigenous = process_sponsors("Cedar Wilkie Gillette", db)
    assert "MMIP Coordinator (District of Oregon)" in indigenous


def test_same_name_in_another_state_is_not_tagged_indigenous():
    # US Sen. Dan Sullivan (Alaska) shares a name with an Oklahoma legislator in the roster.
    db = _FakeIndigenousDb(
        {"Dan Sullivan": {"name": "Dan Sullivan", "state": "Oklahoma", "ethnicity": "Choctaw Nation"}}
    )
    processed, indigenous = process_sponsors("Sen Dan Sullivan (R) - District SD-AK", db)
    assert indigenous == ""
    assert "Choctaw" not in processed


def test_same_state_or_unknown_state_keeps_the_indigenous_tag():
    db = _FakeIndigenousDb(
        {
            "Dan Sullivan": {"name": "Dan Sullivan", "state": "Oklahoma", "ethnicity": "Choctaw Nation"},
            "Tom Cole": {"name": "Tom Cole", "state": "Oklahoma", "ethnicity": "Chickasaw Nation"},
            "Aaron Dana": {"name": "Aaron Dana", "state": "N/A", "ethnicity": "Passamaquoddy"},
        }
    )
    _, same = process_sponsors("Rep Dan Sullivan (R) - District HD-OK-12", db)
    _, congress = process_sponsors("Rep Tom Cole (R) - District HD-OK-4", db)
    _, no_state = process_sponsors("Rep Aaron Dana - District HD-TRIBE", db)
    _, numeric = process_sponsors("Rep Dan Sullivan (R) - District HD-045", db)
    assert "Choctaw" in same
    assert "Chickasaw" in congress
    assert "Passamaquoddy" in no_state
    assert "Choctaw" in numeric


def test_rubrics_carry_the_blind_review_rulings():
    from constants import CENTERING_RUBRIC, PREVENTION_RUBRIC, SURVIVOR_RUBRIC

    assert "judge the resolving clauses" in CENTERING_RUBRIC
    assert "cosponsor counts like a sponsor" in CENTERING_RUBRIC
    assert "Directly impacted individuals required as members count as Yes" in SURVIVOR_RUBRIC
    assert "one optional choice among several" in SURVIVOR_RUBRIC
    assert "alert system, a hotline" in PREVENTION_RUBRIC


def test_narrow_rulings_stay_narrow():
    # Each blind-review exception was over-applied when it was stated broadly (2026-12-06 test).
    from constants import CENTERING_RUBRIC, PREVENTION_RUBRIC, SURVIVOR_RUBRIC

    assert "Indian affairs commission or council is still Yes" in CENTERING_RUBRIC
    assert "only responds to such a body's recommendations is Somewhat" in SURVIVOR_RUBRIC
    # 2026-12-08 (Colorado HB25-1036): requiring collaboration with a body that seats
    # survivors or family members is Yes, even when the seats come from its governing law.
    assert "whose required members include survivors or family members" in SURVIVOR_RUBRIC
    assert "That exception covers only the tool itself" in PREVENTION_RUBRIC
    # 2026-12-07 rulings: law enforcement training counts only with a shown preventive aim,
    # and direct work with families is Somewhat, not Yes.
    assert "Training for law enforcement" in PREVENTION_RUBRIC
    assert "counts only when the text shows that preventive aim" in PREVENTION_RUBRIC
    assert "is response, not prevention" in PREVENTION_RUBRIC
    assert "working directly with families or survivors" in SURVIVOR_RUBRIC
    assert "do not shape the work" in SURVIVOR_RUBRIC
