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
        self.created, self.updated, self.fail, self.rows = [], [], fail, []

    def create(self, fields, typecast=False):
        if self.fail:
            raise ConnectionError("down")
        rec = {"id": f"recAt{len(self.rows) + 1}", "fields": fields}
        self.created.append(fields)
        self.rows.append(rec)
        return rec

    def update(self, rid, fields, typecast=False):
        self.updated.append((rid, fields))
        return {"id": rid}

    def all(self, formula=None, max_records=None):
        import re

        col, val = re.match(r"\{(.+)\}=(\d+)", formula).groups()
        return [r for r in self.rows if r["fields"].get(col) == int(val)][: max_records or None]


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


@pytest.fixture()
def live_env(monkeypatch, review_env):  # noqa: F811
    """The switch on and real (not test-bill) rows."""
    monkeypatch.setenv("REVIEW_AIRTABLE_ANSWERS", "on")
    monkeypatch.setenv("REVIEW_WAVE_SOURCE", "airtable")


def _action(n=1):
    from review import audit

    for i in range(n):
        audit.log("details_edited", record_id=f"recLive{i}", person_id=None, person_name="Maya R.", person_email="maya@example.com",
                  bill="HB1", why="Changed: State", before={"State": "US"}, after={"State": "MT"}, ref="", backup="20261210-x-recLive.json")


def test_both_syncs_do_nothing_while_switched_off(review_env, airtable_tables):  # noqa: F811
    from review import airtable_answers, audit

    _action()
    assert audit.sync_once()["skipped"] == 1 and airtable_answers.sync_once()["skipped"] == 1
    assert airtable_tables == {}


def test_test_bills_never_sync(review_env, airtable_tables, monkeypatch):  # noqa: F811
    from review import audit

    monkeypatch.setenv("REVIEW_AIRTABLE_ANSWERS", "on")
    _action()  # fixture mode: kept local
    assert audit.sync_once()["skipped"] == 1  # and the sync itself stays off in fixture mode
    monkeypatch.setenv("REVIEW_WAVE_SOURCE", "airtable")
    assert audit.sync_once() == {"sent": 0, "failed": 0, "skipped": 0}
    assert _trail()[0]["local"] == 1


def test_actions_sync_once_with_ref_night_and_backup(live_env, airtable_tables):  # noqa: F811
    from review import audit

    _action()
    assert audit.sync_once()["sent"] == 1
    assert audit.sync_once()["sent"] == 0  # synced rows aren't sent again
    f = airtable_tables["Review Actions"].created[0]
    assert f["Kind"] == "Details edited" and f["Bill"] == "HB1" and f["Backup"] == "20261210-x-recLive.json" and f["Audit id"] == 1


def test_a_failure_backs_off_and_new_rows_go_first(live_env, airtable_tables):  # noqa: F811
    from review import audit
    from review.db import connect

    _action(1)
    airtable_tables["Review Actions"] = FakeTable(fail=True)
    assert audit.sync_once()["failed"] == 1
    assert audit.sync_once() == {"sent": 0, "failed": 0, "skipped": 0}  # not due yet
    _action(1)
    airtable_tables["Review Actions"].fail = False
    assert audit.sync_once()["sent"] == 1  # the new one goes; the failed one still waits
    with connect() as conn:
        assert [r[0] for r in conn.execute("SELECT airtable_status FROM audit_log ORDER BY id")] == ["failed", "synced"]


def test_a_row_that_never_syncs_gives_up_after_ten_tries_and_is_counted(live_env, airtable_tables):  # noqa: F811
    from review import audit, outbox
    from review.db import transaction

    _action(1)
    airtable_tables["Review Actions"] = FakeTable(fail=True)
    for _ in range(outbox.MAX_ATTEMPTS):
        with transaction() as conn:
            conn.execute("UPDATE audit_log SET airtable_next_try = NULL")
        audit.sync_once()
    assert _trail()[0]["airtable_status"] == "error" and outbox.problems() == 1
    assert audit.sync_once() == {"sent": 0, "failed": 0, "skipped": 0}


def test_a_create_that_landed_is_taken_over_not_duplicated(live_env, airtable_tables):  # noqa: F811
    from review import audit
    from review.db import transaction

    _action(1)
    t = airtable_tables.setdefault("Review Actions", FakeTable())
    t.rows.append({"id": "recLanded", "fields": {"Audit id": 1}})  # created, but the local update never happened
    with transaction() as conn:
        conn.execute("UPDATE audit_log SET airtable_status = 'failed', airtable_attempts = 1")
    assert audit.sync_once()["sent"] == 1
    assert t.created == [] and _trail()[0]["airtable_record_id"] == "recLanded"


def test_answers_sync_writes_answers_and_takes_over_too(live_env, airtable_tables):  # noqa: F811
    from review import airtable_answers
    from review.db import iso, transaction

    pid = make_person("maya@example.com", name="Maya Rivera")
    with transaction() as conn:
        conn.execute(
            "INSERT INTO answers(item_id, wave, record_id, bill_label, person_id, first_answer, final_answer, draft_answer, why, settled, status, created_at, updated_at) "
            "VALUES ('recLive1:indigenous_representation', 'indigenous_representation', 'recLive1', 'AJR17', ?, 'No', 'No', 'No', 'From outside.', 'agreed', 'recorded', ?, ?)",
            (pid, iso(), iso()),
        )
    assert airtable_answers.sync_once()["sent"] == 1
    f = airtable_tables["Review Answers"].created[0]
    assert f["Bill"] == "AJR17" and f["First answer"] == "No" and f["Final answer"] == "No" and f["Reason"] == "From outside." and f["Settled by"] == "Agreed"


def test_an_interrupted_approval_finished_by_a_takeover_is_on_the_trail(client, review_env):  # noqa: F811
    from tests.test_review_flags import FakeAirtable, _stuck_deciding
    from review import flags

    fake = FakeAirtable()
    flags_patch = pytest.MonkeyPatch()
    flags_patch.setattr(flags, "_fixture", lambda: False)
    flags_patch.setattr(flags, "_client", lambda: fake)
    flags_patch.setattr(flags, "notify_slack", lambda text: None)
    try:
        make_person("maya@example.com", name="Maya Rivera")
        make_person("austin@example.com", name="Austin Serio", rule_manager=True)
        sign_in(client, "maya@example.com")
        fid = client.post("/api/review/items/recFixtureHR136:indigenous_representation/flag", json={"reason": "notmmip"}, headers=H).get_json()["id"]
        fake.pending_table.records["recFixtureHR136"]["fields"]["Review Status"] = "Rejected"
        _stuck_deciding(fid, minutes_ago=45, by_name="Austin S.")
        sign_in(client, "austin@example.com")
        client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    finally:
        flags_patch.undo()
    last = _trail()[-1]
    assert last["kind"] == "flag_approved" and last["person_name"] == "Austin S." and "interrupted write" in last["why"] and last["ref"] == f"flag {fid}"
