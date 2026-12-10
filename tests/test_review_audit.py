"""Review panel G7: the audit trail (Review Answers and Review Actions syncs)."""

from __future__ import annotations

import json

import pytest

from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures


def _trail():
    from review.db import connect, rows

    with connect() as conn:
        return rows(conn, "SELECT * FROM audit_log ORDER BY id")


@pytest.fixture()
def quiet(monkeypatch):
    from review import flags

    monkeypatch.setattr(flags, "notify_slack", lambda text: None)


def test_flags_and_decisions_are_on_the_trail(client, review_env, quiet):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    make_person("austin@example.com", name="Austin Serio", rule_manager=True)
    sign_in(client, "maya@example.com")
    fid = client.post("/api/review/items/recFixtureHR136:indigenous_representation/flag", json={"reason": "dup", "keep": "the Federal Register copy", "note": "Same text."}, headers=H).get_json()["id"]
    sign_in(client, "austin@example.com")
    client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    client.post(f"/api/review/flags/{fid}/undo", headers=H)
    t = _trail()
    assert [r["kind"] for r in t] == ["flagged", "flag_declined", "flag_undone"]
    assert t[0]["person_name"] == "Maya R." and t[0]["bill"] == "HR136" and t[0]["record_id"] == "recFixtureHR136"
    assert t[0]["why"] == "Duplicate or repost (kept instead: the Federal Register copy). Note: Same text."
    assert t[1]["person_email"] == "austin@example.com"


def test_detail_edits_carry_before_and_after(client, review_env):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    item = "recFixtureHR136:indigenous_representation"
    d = client.get(f"/api/review/items/{item}/details").get_json()
    loaded = {k: d[k] for k in ("state", "name", "categories", "summary", "link")}
    client.post(f"/api/review/items/{item}/details", json={"loaded": loaded, "value": {**loaded, "summary": "A task force."}}, headers=H)
    (row,) = _trail()
    assert row["kind"] == "details_edited" and row["why"] == "Changed: Summary"
    assert json.loads(row["before"]) == {"Summary": ""} and json.loads(row["after"]) == {"Summary": "A task force."}


def test_nightly_actions_are_on_the_trail(client, review_env):  # noqa: F811
    from tests.test_review_nightly import FIXED, HR

    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    client.post("/api/review/nightly/recFixtureS336/try-again/undo", headers=H)
    client.post("/api/review/nightly/recFixtureAJR17/review-now", headers=H)
    t = _trail()
    assert [r["kind"] for r in t] == ["explanations_approved", "try_again", "request_cancelled", "review_now"]
    after = json.loads(t[0]["after"])
    assert set(after["edited explanations"]) == {"indigenous_representation", "mechanisms"}
    assert after["answers"]["indigenous_representation"] == "Somewhat"
    assert "need a look" in t[0]["why"]


class FakeTable:
    def __init__(self, fail=False):
        self.created, self.updated, self.fail = [], [], fail

    def create(self, fields, typecast=False):
        if self.fail:
            raise ConnectionError("down")
        self.created.append(fields)
        return {"id": f"recAudit{len(self.created)}"}

    def update(self, rid, fields, typecast=False):
        self.updated.append((rid, fields))
        return {"id": rid}


@pytest.fixture()
def airtable_tables(monkeypatch):
    import airtable_client

    tables: dict[str, FakeTable] = {}

    class FakeApi:
        def table(self, base, name):
            return tables.setdefault(name, FakeTable())

    class FakeClient:
        def __init__(self, *a, **k):
            self.api = FakeApi()

    monkeypatch.setattr(airtable_client, "AirtableClient", FakeClient)
    monkeypatch.setenv("AIRTABLE_BASE_ID", "appTest")
    return tables


def test_both_syncs_do_nothing_while_switched_off(client, review_env, quiet, airtable_tables):  # noqa: F811
    from review import airtable_answers, audit

    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    client.post("/api/review/items/recFixtureHR136:indigenous_representation/flag", json={"reason": "notmmip"}, headers=H)
    assert audit.sync_once()["skipped"] == 1 and airtable_answers.sync_once()["skipped"] == 1
    assert airtable_tables == {}


def test_actions_sync_once_each_and_a_failure_waits_for_the_next_try(client, review_env, quiet, airtable_tables, monkeypatch):  # noqa: F811
    from review import audit

    monkeypatch.setenv("REVIEW_AIRTABLE_ANSWERS", "on")
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    client.post("/api/review/items/recFixtureHR136:indigenous_representation/flag", json={"reason": "notmmip"}, headers=H)
    airtable_tables["Review Actions"] = FakeTable(fail=True)
    assert audit.sync_once() == {"sent": 0, "failed": 1, "skipped": 0}
    assert _trail()[0]["airtable_status"] == "failed"
    airtable_tables["Review Actions"].fail = False
    assert audit.sync_once()["sent"] == 1
    assert audit.sync_once()["sent"] == 0  # synced rows aren't sent again
    f = airtable_tables["Review Actions"].created[0]
    assert f["Kind"] == "Flagged as not belonging" and f["Bill"] == "HR136" and f["Person"] == "Maya R." and f["Audit id"] == 1


def test_answers_sync_writes_the_first_and_final_answer_and_the_reason(client, review_env, airtable_tables, monkeypatch):  # noqa: F811
    from review import airtable_answers

    monkeypatch.setenv("REVIEW_AIRTABLE_ANSWERS", "on")
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")
    item = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{item}/open", headers=H)
    client.post(f"/api/review/items/{item}/answer", json={"answer": "No", "why": "Recommendations come from outside."}, headers=H)
    r = airtable_answers.sync_once()
    assert r["sent"] == 1
    f = airtable_tables["Review Answers"].created[0]
    assert f["Bill"] == "AJR17" and f["First answer"] == "No" and f["Draft answer"] == "No" and f["Final answer"] == "No"
    assert f["Reason"] == "Recommendations come from outside." and f["Settled by"] == "Agreed"
