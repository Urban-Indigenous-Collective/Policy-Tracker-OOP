"""Review panel G6: lines that may matter (the keyword sweep)."""

from __future__ import annotations

from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures


def _marks(text, wave, spans=()):
    from review.sweep import sweep

    return sweep(text, wave, list(spans))["lines"]


def test_skips_quotes_and_their_repeats_and_short_lines():
    text = (
        "The board shall work to prevent violence in Tribal communities.\n\n"
        "Funds support prevention training for officers.\n\n"
        "The department shall submit a report each year.\n\n"
        "Funds support prevention training for officers.\n\n"
        "Short one: deter."
    )
    at = text.index("prevention training")
    lines = _marks(text, "prevention_efforts", [[at, at + 19]])
    assert [x["mark"].lower() for x in lines] == ["prevent"]  # the whole word, not more
    assert lines[0]["pre"] == "The board shall work to "


def test_uses_the_votes_own_patterns_so_bare_noise_words_dont_match():
    from release_vote import PERQ_HINT
    from review.sweep import pattern

    assert PERQ_HINT["mechanisms"] in pattern("mechanisms").pattern  # shared, not copied
    noisy = "The task force shall have nine members appointed by the governor."
    assert _marks(noisy, "indigenous_representation") == []
    seated = "One member shall be appointed from a federally recognized Tribe in the state."
    assert len(_marks(seated, "indigenous_representation")) == 1


def test_stems_catch_other_forms():
    assert _marks("The office shall complete an evaluation of the program every two years.", "mechanisms")
    assert _marks("The liaison works in collaboration with Tribal governments across the state.", "centering_indigenous_voices")
    assert _marks("Programs measuring outcomes for families will continue.", "mechanisms")


def test_citations_dont_cut_sentences():
    from review.sweep import sentences

    text = "Funds go to Tribes as defined in 25 U.S.C. 5304(e) and Pub. L. 116-166 for prevention. Sec. 3. The office shall report."
    parts = [text[a:b].strip() for a, b in sentences(text)]
    assert parts[0] == "Funds go to Tribes as defined in 25 U.S.C. 5304(e) and Pub. L. 116-166 for prevention."
    lines = _marks(text, "prevention_efforts")
    assert lines and lines[0]["pre"].startswith("Funds go to Tribes as defined in 25 U.S.C. 5304(e)")


def test_recitals_and_deleted_text_are_tagged():
    text = (
        "WHEREAS, prevention programs in Tribal communities are underfunded;\n"
        "The department shall [-fund prevention programs-] [+study the need+] this year.\n"
        "The department shall fund outreach in every county."
    )
    tags = [(x["tag"], x["mark"].lower()) for x in _marks(text, "prevention_efforts")]
    assert tags == [("recital", "prevention"), ("deleted", "prevention"), ("", "outreach")]


def test_the_bill_screen_gets_the_lines_and_anchors_them_in_the_document(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    d = client.post("/api/review/items/recFixtureHR136:indigenous_representation/open", headers=H).get_json()
    sw = d["sweep"]
    assert sw["words"] and all("tag" in x for x in sw["lines"])
    anchored = {m["n"] for b in d["blocks"] for m in b.get("sweeps", [])}
    assert anchored == {x["n"] for x in sw["lines"]}


def test_a_line_with_a_hit_still_in_force_isnt_tagged_deleted():
    lines = _marks("The office shall [-prevent and-] reduce violence by 1.5 percent.", "prevention_efforts")
    assert lines[0]["tag"] == "" and lines[0]["mark"].lower() == "reduce"
