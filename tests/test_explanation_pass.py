"""Explanation pass: house-style checks (UIC, 2026-12-09)."""

import explanation_pass as xp

HB3345 = (
    "3. Assist families, tribal agencies and nongovernmental entities in using the National "
    "Missing and Unidentified Persons System (NamUs) and other resources; 4. Provide guidance to "
    "victims' families with navigating state and federal district court cases; 7. Consult with "
    "community organizations that serve indigenous populations to promote community relations"
)


def _example(q, a):
    return next(e["text"] for e in xp.EXAMPLES if e["question"] == q and e["answer"] == a)


def test_approved_example_passes_against_its_source():
    text = _example("survivor_relative_input", "Somewhat")
    assert xp.check("Somewhat", text, HB3345) == []


def test_every_example_has_the_closing_form():
    for e in xp.EXAMPLES:
        problems = [p for p in xp.check(e["answer"], e["text"], e["text"]) if "quote" not in p]
        assert problems == [], (e["doc"], problems)


def test_missing_closing_sentence_fails():
    text = "Somewhat. The office must 'Assist families, tribal agencies and nongovernmental entities' in using NamUs, which is a service the bill funds for families of missing people."
    assert any("closing sentence" in p for p in xp.check("Somewhat", text, HB3345))


def test_paragraph_for_a_different_answer_fails():
    problems = xp.check("Yes", _example("survivor_relative_input", "Somewhat"), HB3345)
    assert any("must start with 'Yes.'" in p for p in problems)
    assert any("It is yes because" in p for p in problems)


def test_invented_quote_fails():
    text = ("No. The bill says the office must 'hold quarterly listening sessions with survivors' and "
            "nothing more. It is No because the office is told to serve families, not hear from them.")
    assert any("quote not found" in p for p in xp.check("No", text, HB3345))


def test_generic_boilerplate_fails():
    text = ("Somewhat. The bill's sponsor, Rep. Ruth Buffalo, is Indigenous. It is Somewhat rather than "
            "Yes because the bill itself does not require consulting or working with Tribes or Indigenous organizations.")
    assert any("generic boilerplate" in p for p in xp.check("Somewhat", text, ""))


def test_parse_keeps_answer_locked_and_reads_supported():
    answers = {q: "No" for q in xp.FIELDS}
    raw = {q: {"explanation": "No. x", "supported": "false"} for q in xp.FIELDS}
    out = xp.parse(raw, answers, "")
    assert all(v["answer"] == "No" and v["supported"] is False for v in out.values())


def test_repeated_closing_sentences_are_reported():
    e = {"explanation": "No. Something. It is No because the resolution only recognizes a day."}
    rows = [{"record_id": "a", "explanations": {"mechanisms": e}}, {"record_id": "b", "explanations": {"mechanisms": e}}]
    assert list(xp.repeated_closings(rows).values()) == [["a", "b"]]


def test_prompt_carries_locked_answers_and_examples():
    answers = {q: "Yes" for q in xp.FIELDS}
    user, cut = xp.build_user(primary="text", related="", answers=answers, sponsors="", title="T")
    assert "Settled answer: Yes." in user and "Ida's Law" in user and cut is False
