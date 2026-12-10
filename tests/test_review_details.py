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


def _save(client, body, item=HR136):  # noqa: F811
    return client.post(f"/api/review/items/{item}/details", json=body, headers=H)


def test_details_read_the_pending_row(client, airtable):  # noqa: F811
    _setup(client)
    d = client.get(f"/api/review/items/{HR136}/details").get_json()
    assert d["state"] == "HI" and d["stateText"] == "HI · Hawaii" and d["name"] == "Women, Girls, and Girls"
    assert d["categories"] == ["Taskforce"] and d["otherCategories"] == ["['Data Collection'"]
    assert d["categoryChoices"][0] == "Taskforce" and len(d["categoryChoices"]) == 6
    assert {"code": "National", "name": "National"} in d["states"]


def test_save_writes_only_changed_fields_after_a_backup(client, airtable):  # noqa: F811
    from review import config

    _setup(client)
    resp = _save(client, {"state": "HI", "name": "Women and Girls", "categories": ["Taskforce", "Data Collection"], "summary": "Old.", "link": "https://example.org/hr136"})
    assert resp.status_code == 200
    d = resp.get_json()
    assert d["changed"] == ["Categories", "Name"] and d["name"] == "Women and Girls"
    assert airtable.writes == [("recFixtureHR136", {"Name": "Women and Girls", "Categories": ["Taskforce", "Data Collection"]})]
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
