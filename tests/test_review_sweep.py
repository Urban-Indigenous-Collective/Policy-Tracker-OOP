"""Review panel G6: lines that may matter (the keyword sweep)."""

from __future__ import annotations

from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures


def test_sweep_finds_keyword_sentences_with_endings_and_skips_the_quotes():
    from review.sweep import sweep

    text = (
        "The board shall work to prevent violence in Tribal communities.\n\n"
        "Funds support prevention training for officers.\n\n"
        "The department shall submit a report each year.\n\n"
        "Funds support prevention training for officers.\n\n"
        "Short one: deter."
    )
    quote_at = text.index("prevention training")
    r = sweep(text, "prevention_efforts", [[quote_at, quote_at + 19]])
    marks = [(x["mark"].lower(), x["n"]) for x in r["lines"]]
    # "prevent" matches; the quoted sentence and its exact repeat are left out; short lines too.
    assert marks == [("prevent", 1)]
    assert r["lines"][0]["pre"] == "The board shall work to " and r["total"] == 1
    assert "report" not in [x["mark"] for x in r["lines"]]


def test_multiword_keywords_and_plurals():
    from review.sweep import sweep

    text = "The tribal government appoints two members to the council.\n\nA listening session is held in each region."
    rep = sweep(text, "indigenous_representation", [])
    assert rep["lines"][0]["mark"].lower() == "tribal government"
    cen = sweep(text, "centering_indigenous_voices", [])
    assert any(x["mark"].lower() == "listening session" for x in cen["lines"])


def test_the_bill_screen_gets_the_lines_and_anchors_them_in_the_document(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    d = client.post("/api/review/items/recFixtureHR136:indigenous_representation/open", headers=H).get_json()
    sw = d["sweep"]
    assert sw["words"][0] == "consult" and sw["lines"]
    anchored = {m["n"] for b in d["blocks"] for m in b.get("sweeps", [])}
    assert anchored == {x["n"] for x in sw["lines"]}
    quoted = [q["mark"] for q in d["quotes"]]
    assert not any(q in (x["pre"] + x["mark"] + x["post"]) for q in quoted for x in sw["lines"])
