"""Review panel G2: a document's details (State, Name, Categories, Summary, source link)."""

from __future__ import annotations

import json

import pytest

from tests.test_review_flags import FakeAirtable
from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures

HR136 = "recFixtureHR136:indigenous_representation"


@pytest.fixture()
def airtable(monkeypatch, review_env):  # noqa: F811
    from review import details

    fake = FakeAirtable()
    fake.pending_table.records["recFixtureHR136"]["fields"].update(
        {"State": "HI", "Name": "Women, Girls, and Girls", "Categories": ["Taskforce", "['Data Collection'"], "Summary": "Old.", "Bill Overview (Link)": "https://example.org/hr136"}
    )
    monkeypatch.setattr(details, "_fixture", lambda: False)
    monkeypatch.setattr(details, "_client", lambda: fake)
    return fake


def _setup(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    make_person("sutton@example.com", name="Sutton Reyes")
    sign_in(client, "maya@example.com")


def _loaded(client, item=HR136):  # noqa: F811
    d = client.get(f"/api/review/items/{item}/details").get_json()
    return {k: d[k] for k in ("state", "name", "categories", "summary", "link")}


def _save(client, changes, item=HR136, loaded=None):  # noqa: F811
    """Save like the card does: what it loaded, plus the form with these changes."""
    loaded = loaded or _loaded(client, item)
    return client.post(f"/api/review/items/{item}/details", json={"loaded": loaded, "value": {**loaded, **changes}}, headers=H)


def test_details_read_the_pending_row(client, airtable):  # noqa: F811
    _setup(client)
    d = client.get(f"/api/review/items/{HR136}/details").get_json()
    assert d["state"] == "HI" and d["stateText"] == "HI · Hawaii" and d["name"] == "Women, Girls, and Girls"
    # An old stringified-list entry counts as the category inside it.
    assert d["categories"] == ["Taskforce", "Data Collection"] and d["otherCategories"] == ["['Data Collection'"]
    assert d["categoryChoices"][0] == "Taskforce" and len(d["categoryChoices"]) == 6
    assert {"code": "National", "name": "National"} in d["states"]


def test_save_writes_only_changed_fields_after_a_backup(client, airtable):  # noqa: F811
    from review import config

    _setup(client)
    resp = _save(client, {"name": "Women and Girls", "categories": ["Taskforce", "MMIP Relatives"]})
    assert resp.status_code == 200
    d = resp.get_json()
    assert d["changed"] == ["Categories", "Name"] and d["name"] == "Women and Girls"
    assert airtable.writes == [("recFixtureHR136", {"Name": "Women and Girls", "Categories": ["Taskforce", "MMIP Relatives"]})]
    backup = next((config.db_path().parent / "backups" / "review_details").glob("*-recFixtureHR136.json"))
    assert json.loads(backup.read_text())["fields"]["Name"] == "Women, Girls, and Girls"
    assert oct(backup.stat().st_mode & 0o777) == "0o600"
    assert d["lastEdit"]["by"] == "Maya R."


def test_nothing_changed_writes_nothing(client, airtable):  # noqa: F811
    _setup(client)
    resp = _save(client, {"name": "Women, Girls, and Girls"})
    assert resp.status_code == 200 and resp.get_json()["changed"] == [] and airtable.writes == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"state": "Hawaii"}, "Pick a state"),
        ({"name": "   "}, "can’t be empty"),
        ({"categories": ["Taskforce", "Made Up"]}, "from the list"),
        ({"link": "legiscan.com/HI/bill/HR136/2020"}, "http:// or https://"),
        ({"link": "javascript:alert(1)"}, "http:// or https://"),
    ],
)
def test_bad_values_are_refused_and_nothing_is_written(client, airtable, body, message):  # noqa: F811
    _setup(client)
    resp = _save(client, body)
    assert resp.status_code == 400 and message in resp.get_json()["message"]
    assert airtable.writes == []


def test_district_posting_can_take_a_state_and_us_is_kept(client, airtable):  # noqa: F811
    _setup(client)
    airtable.pending_table.records["recFixtureHR136"]["fields"]["State"] = "US"
    d = client.get(f"/api/review/items/{HR136}/details").get_json()
    assert d["stateText"] == "National" and {"code": "US", "name": "National (US)"} in d["states"]
    assert _save(client, {"state": "US"}).get_json()["changed"] == []
    assert _save(client, {"state": "MT"}).get_json()["changed"] == ["State"]


def test_someone_else_holding_the_document_blocks_the_save(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "sutton@example.com")
    client.post(f"/api/review/items/{HR136}/open", headers=H)
    sign_in(client, "maya@example.com")
    resp = _save(client, {"name": "Women and Girls"})
    assert resp.status_code == 409 and airtable.writes == []


def test_airtable_down_changes_nothing(client, airtable):  # noqa: F811
    _setup(client)
    airtable.down = True
    resp = _save(client, {"name": "Women and Girls"})
    assert resp.status_code == 502 and "nothing changed" in resp.get_json()["message"]
    from review.db import connect

    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM detail_edits").fetchone()[0] == 0


def test_fixture_mode_keeps_edits_local(client, review_env, monkeypatch):  # noqa: F811
    from review import details

    monkeypatch.setattr(details, "_client", lambda: (_ for _ in ()).throw(AssertionError("no Airtable in fixture mode")))
    _setup(client)
    assert _save(client, {"summary": "A task force on MMIWG."}).get_json()["summary"] == "A task force on MMIWG."
    assert client.get(f"/api/review/items/{HR136}/details").get_json()["summary"] == "A task force on MMIWG."


def test_wave_items_read_pendings_real_field_names():
    from review.waves import items_from_record

    rec = {"id": "rec1", "fields": {"Name": "A Name", "Bill Number": "SB1", "Bill Overview (Link)": "https://x.org/sb1", "Needs check": ""}}
    from review import waves

    flags = {"indigenous_representation": {"quotes": [], "proposed": "Yes"}}
    orig = waves.parse_needs_check
    waves.parse_needs_check = lambda s: flags
    try:
        it = items_from_record(rec, text="")[0]
    finally:
        waves.parse_needs_check = orig
    assert it["title"] == "A Name" and it["link"] == "https://x.org/sb1"


def test_saving_one_field_leaves_the_others_alone(client, airtable):  # noqa: F811
    _setup(client)
    resp = _save(client, {"state": "MT"})
    assert resp.get_json()["changed"] == ["State"]
    # The old stringified entry stays: nobody changed the categories.
    assert airtable.writes == [("recFixtureHR136", {"State": "MT"})]


def test_a_field_changed_underneath_gets_a_409_and_isnt_reverted(client, airtable):  # noqa: F811
    _setup(client)
    loaded = _loaded(client)
    # The nightly close-out trims the summary while the card is open.
    airtable.pending_table.records["recFixtureHR136"]["fields"]["Summary"] = "Trimmed."
    ok = _save(client, {"state": "MT"}, loaded=loaded)  # not touching the summary: fine
    assert ok.status_code == 200 and airtable.writes == [("recFixtureHR136", {"State": "MT"})]
    resp = _save(client, {"summary": "My rewrite."}, loaded=loaded)  # touching it: refused
    assert resp.status_code == 409 and "Summary changed since you opened it" in resp.get_json()["message"]
    assert airtable.pending_table.records["recFixtureHR136"]["fields"]["Summary"] == "Trimmed."


@pytest.mark.parametrize("status", ["Approved", "Rejected"])
def test_only_rows_waiting_for_review_can_be_edited(client, airtable, status):  # noqa: F811
    _setup(client)
    loaded = _loaded(client)
    airtable.pending_table.records["recFixtureHR136"]["fields"]["Review Status"] = status
    resp = _save(client, {"state": "MT"}, loaded=loaded)
    assert resp.status_code == 409 and f"now says {status}" in resp.get_json()["message"]
    assert airtable.writes == []


def test_a_set_aside_document_cant_be_edited(client, airtable, monkeypatch):  # noqa: F811
    from review import flags

    monkeypatch.setattr(flags, "notify_slack", lambda text: None)
    _setup(client)
    loaded = _loaded(client)
    client.post(f"/api/review/items/{HR136}/flag", json={"reason": "notmmip"}, headers=H)
    resp = _save(client, {"state": "MT"}, loaded=loaded)
    assert resp.status_code == 409 and "flagged as not belonging" in resp.get_json()["message"]


def test_links_with_spaces_or_newlines_are_refused(client, airtable):  # noqa: F811
    _setup(client)
    for bad in ("https://example.org/a b", "https://example.org/a\nb", "https://exämple.org/x"):
        assert _save(client, {"link": bad}).status_code == 400
    assert airtable.writes == []


def test_parse_categories_reads_old_stringified_lists():
    from review.details import parse_categories

    assert parse_categories(["['Taskforce', 'Data Collection']", "MMIP Relatives", "Categories", ""]) == ["Taskforce", "Data Collection", "MMIP Relatives"]
    assert parse_categories(['["[\'US Law Enforcement\'"']) == ["US Law Enforcement"]
