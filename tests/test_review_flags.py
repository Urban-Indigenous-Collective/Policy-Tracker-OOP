"""Review panel G1: "doesn't belong" flags, set aside, rule managers decide, Airtable writes."""

from __future__ import annotations

import json

import pytest

from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures

HR136 = "recFixtureHR136:indigenous_representation"
HR136_PREV = "recFixtureHR136:prevention_efforts"
AJR17 = "recFixtureAJR17:indigenous_representation"


class FakeTable:
    def __init__(self, records):
        self.records = records

    def get(self, rid):
        import requests

        if rid not in self.records:
            resp = requests.Response()
            resp.status_code = 404
            raise requests.HTTPError("404", response=resp)
        return json.loads(json.dumps(self.records[rid]))

    def all(self, formula=None, **kw):
        import re

        ids = re.findall(r"RECORD_ID\(\)='(rec\w+)'", formula or "")
        return [json.loads(json.dumps(self.records[r])) for r in ids if r in self.records]


class FakeAirtable:
    """Stands in for AirtableClient: Pending rows by id, every write logged."""

    def __init__(self):
        self.pending_table = FakeTable(
            {
                "recFixtureHR136": {"id": "recFixtureHR136", "fields": {"Review Status": "Pending Review", "Name": "HR136"}},
                "recFixtureAJR17": {"id": "recFixtureAJR17", "fields": {"Review Status": "Pending Review", "Name": "AJR17"}},
            }
        )
        self.writes: list[tuple[str, dict]] = []
        self.down = False

    def update_record(self, table, rid, fields):
        if self.down:
            raise ConnectionError("airtable down")
        self.writes.append((rid, fields))
        table.records[rid]["fields"].update(fields)
        return table.records[rid]


@pytest.fixture()
def airtable(monkeypatch, review_env):  # noqa: F811
    from review import flags

    fake = FakeAirtable()
    monkeypatch.setattr(flags, "_fixture", lambda: False)
    monkeypatch.setattr(flags, "_client", lambda: fake)
    posts: list[str] = []
    monkeypatch.setattr(flags, "notify_slack", posts.append)
    fake.slack = posts
    return fake


def _setup(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    make_person("sutton@example.com", name="Sutton Reyes")
    make_person("austin@example.com", name="Austin Serio", rule_manager=True)


def _ids(client, wave="indigenous_representation"):  # noqa: F811
    return [c["itemId"] for c in client.get(f"/api/review/waves/{wave}").get_json()["items"]]


def _flag(client, item=HR136, reason="notmmip", **kw):  # noqa: F811
    return client.post(f"/api/review/items/{item}/flag", json={"reason": reason, **kw}, headers=H)


def test_reviewer_flag_sets_the_document_aside_and_tells_rule_managers(client, airtable, review_env):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    client.post(f"/api/review/items/{HR136}/open", headers=H)
    resp = _flag(client, reason="dup", keep="the Federal Register copy", note="Same text word for word.")
    assert resp.status_code == 200
    f = resp.get_json()
    assert f["status"] == "waiting" and f["by"] == "Maya R." and f["keep"] == "the Federal Register copy"
    assert f["waves"] == ["Indigenous representation", "Prevention efforts"]
    # Out of both waves it was in, with no Airtable write yet.
    assert HR136 not in _ids(client) and HR136_PREV not in _ids(client, "prevention_efforts")
    assert airtable.writes == []
    # Rule managers get an email (not the flagger); Slack gets one line.
    to = [m["to"] for m in review_env["sent"]]
    assert to == ["austin@example.com"]
    assert "Flagged as not belonging" in review_env["sent"][0]["subject"]
    assert "Same text word for word" in review_env["sent"][0]["html"]
    assert len(airtable.slack) == 1 and "as a duplicate" in airtable.slack[0]


def test_reason_must_be_one_of_the_three(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    assert _flag(client, reason="source").status_code == 400
    assert _flag(client, reason="").status_code == 400


def test_set_aside_document_cant_be_opened_or_answered(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    _flag(client)
    sign_in(client, "sutton@example.com")
    resp = client.post(f"/api/review/items/{HR136}/open", headers=H)
    assert resp.status_code == 410 and "Maya R. flagged" in resp.get_json()["message"]
    resp = client.post(f"/api/review/items/{HR136}/answer", json={"answer": "Yes", "why": ""}, headers=H)
    assert resp.status_code == 410


def test_someone_holding_the_document_blocks_the_flag_and_learns_on_heartbeat(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "sutton@example.com")
    client.post(f"/api/review/items/{HR136}/open", headers=H)
    sign_in(client, "maya@example.com")
    resp = _flag(client)
    assert resp.status_code == 409 and "Sutton R." in resp.get_json()["message"]
    # Sutton flags it; Maya, opening the other wave's item later, is told.
    sign_in(client, "sutton@example.com")
    assert _flag(client).status_code == 200
    beat = client.post(f"/api/review/items/{HR136}/heartbeat", headers=H).get_json()
    assert beat["setAside"]["mine"] is True and beat["setAside"]["reasonLabel"] == "Not about MMIP"
    sign_in(client, "maya@example.com")
    beat = client.post(f"/api/review/items/{HR136_PREV}/heartbeat", headers=H).get_json()
    assert beat["setAside"]["by"] == "Sutton R." and beat["setAside"]["mine"] is False


def test_one_active_flag_per_document(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    _flag(client)
    sign_in(client, "sutton@example.com")
    resp = _flag(client, item=HR136_PREV)
    assert resp.status_code == 409 and "already flagged" in resp.get_json()["message"]


def test_flagger_can_take_it_back_before_a_decision(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "sutton@example.com")
    assert client.post(f"/api/review/flags/{fid}/undo", headers=H).status_code == 403
    sign_in(client, "maya@example.com")
    resp = client.post(f"/api/review/flags/{fid}/undo", headers=H)
    assert resp.get_json()["status"] == "withdrawn"
    assert HR136 in _ids(client)
    assert airtable.writes == []


def test_only_rule_managers_see_and_decide_the_queue(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    assert client.get("/api/review/flags").status_code == 403
    assert client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H).status_code == 403
    sign_in(client, "austin@example.com")
    q = client.get("/api/review/flags").get_json()
    assert q["waitingCount"] == 1 and q["waiting"][0]["id"] == fid
    assert client.get("/api/review/waves").get_json()["flagsWaiting"] == 1


def test_approve_backs_up_then_rejects_the_pending_row_and_emails_the_flagger(client, airtable, review_env):  # noqa: F811
    from review import config

    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client, note="An event listing.").get_json()["id"]
    sign_in(client, "austin@example.com")
    review_env["sent"].clear()
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    assert resp.status_code == 200 and resp.get_json()["status"] == "approved"
    assert airtable.writes == [("recFixtureHR136", {"Review Status": "Rejected"})]
    backups = list((config.db_path().parent / "backups" / "review_flags").glob("*-recFixtureHR136.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text())["fields"]["Review Status"] == "Pending Review"
    assert oct(backups[0].stat().st_mode & 0o777) == "0o600"
    assert [m["to"] for m in review_env["sent"]] == ["maya@example.com"]
    assert review_env["sent"][0]["subject"].startswith("Removed:")
    # Still out of every wave; a second decision is refused.
    assert HR136 not in _ids(client)
    assert client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H).status_code == 409


def test_decline_puts_it_back_and_undo_sets_it_aside_again(client, airtable, review_env):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "austin@example.com")
    review_env["sent"].clear()
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.get_json()["status"] == "declined"
    assert HR136 in _ids(client) and airtable.writes == []
    assert review_env["sent"][0]["subject"].startswith("Kept:")
    assert client.get("/api/review/flags").get_json()["recent"][0]["id"] == fid
    resp = client.post(f"/api/review/flags/{fid}/undo", headers=H)
    assert resp.get_json()["status"] == "waiting" and HR136 not in _ids(client)


def test_undo_an_approval_restores_the_row_while_it_still_says_rejected(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "austin@example.com")
    client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    resp = client.post(f"/api/review/flags/{fid}/undo", headers=H)
    assert resp.get_json()["status"] == "waiting"
    assert airtable.writes[-1] == ("recFixtureHR136", {"Review Status": "Pending Review"})


def test_undo_after_the_approval_sync_deleted_the_row_changes_nothing(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "austin@example.com")
    client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    del airtable.pending_table.records["recFixtureHR136"]
    resp = client.post(f"/api/review/flags/{fid}/undo", headers=H)
    assert resp.status_code == 409 and "approval sync already deleted" in resp.get_json()["message"]
    assert client.get("/api/review/flags").get_json()["recent"][0]["status"] == "approved"


def test_undo_refuses_when_someone_changed_the_row(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "austin@example.com")
    client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    airtable.pending_table.records["recFixtureHR136"]["fields"]["Review Status"] = "Approved"
    n = len(airtable.writes)
    resp = client.post(f"/api/review/flags/{fid}/undo", headers=H)
    assert resp.status_code == 409 and "now says Approved" in resp.get_json()["message"]
    assert len(airtable.writes) == n


def test_airtable_down_on_approve_leaves_the_flag_waiting(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    sign_in(client, "austin@example.com")
    airtable.down = True
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    assert resp.status_code == 502 and "nothing changed" in resp.get_json()["message"]
    q = client.get("/api/review/flags").get_json()
    assert q["waiting"][0]["status"] == "waiting"
    airtable.down = False
    assert client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H).status_code == 200


def test_a_rule_managers_own_flag_removes_it_at_once(client, airtable, review_env):  # noqa: F811
    _setup(client)
    sign_in(client, "austin@example.com")
    review_env["sent"].clear()
    f = _flag(client, item=AJR17, reason="notpolicy").get_json()
    assert f["status"] == "approved" and f["direct"] is True
    assert airtable.writes == [("recFixtureAJR17", {"Review Status": "Rejected"})]
    assert review_env["sent"] == []  # nobody else to ask
    assert "removed" in airtable.slack[0]
    # Undo puts it straight back in its wave.
    resp = client.post(f"/api/review/flags/{f['id']}/undo", headers=H)
    assert resp.get_json()["status"] == "withdrawn" and AJR17 in _ids(client)


def test_a_rule_managers_flag_fails_cleanly_when_airtable_is_down(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "austin@example.com")
    airtable.down = True
    resp = _flag(client, item=AJR17)
    assert resp.status_code == 502
    assert AJR17 in _ids(client)
    airtable.down = False
    assert _flag(client, item=AJR17).status_code == 200


def test_summary_shows_the_set_aside_row_without_counting_it(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    _flag(client)
    s = client.get("/api/review/waves/indigenous_representation/summary").get_json()
    row = next(r for r in s["rows"] if r["itemId"] == HR136)
    assert row["settled"] == "aside" and row["by"] == "You" and row["how"] == "Set aside as not about MMIP"
    assert sum(s["tallies"].values()) == 0


def test_fixture_mode_never_touches_airtable(client, review_env, monkeypatch):  # noqa: F811
    from review import flags

    monkeypatch.setattr(flags, "_client", lambda: (_ for _ in ()).throw(AssertionError("no Airtable in fixture mode")))
    monkeypatch.setattr(flags, "notify_slack", lambda text: None)
    _setup(client)
    sign_in(client, "austin@example.com")
    assert _flag(client).get_json()["status"] == "approved"


def test_flag_emails_render(review_env):  # noqa: F811
    from review import emails

    f = {
        "id": 3, "reason": "dup", "reasonLabel": "Duplicate or repost", "by": "Sutton R.", "billId": "PROC",
        "title": "Missing or Murdered Indigenous Persons Awareness Day, 2024", "place": "national · 2024",
        "docMeta": "A presidential proclamation", "waves": ["Prevention efforts"], "keep": "the Federal Register copy",
        "note": "Same text word for word.", "status": "approved",
    }
    subject, page = emails.render_flag_raised(f, link="https://x/review/rule-changes?flag=3")
    assert subject == "Flagged as not belonging: PROC, Missing or Murdered Indigenous Persons Awareness Day, 2024"
    assert "Sutton R. flagged a document as a duplicate" in page and "set aside from the Prevention efforts wave" in page
    assert "Kept instead: the Federal Register copy" in page
    subject, page = emails.render_flag_decided(f, decided_by="Austin S.", link="https://x/review")
    assert subject.startswith("Removed:") and "decided by Austin S." in page


def test_fixture_mode_never_posts_to_slack(review_env, monkeypatch):  # noqa: F811
    import slack_client

    from review import flags

    monkeypatch.setattr(slack_client.SlackNotifier, "notify_info", lambda self, text: (_ for _ in ()).throw(AssertionError("posted")))
    flags.notify_slack("test")  # REVIEW_WAVE_SOURCE=fixture in tests


def _stuck_deciding(fid, *, minutes_ago, by_name="Rae M."):
    from datetime import timedelta

    from review.db import iso, transaction, utc_now

    with transaction() as conn:
        conn.execute(
            "UPDATE flags SET status = 'deciding', decided_by = (SELECT id FROM people WHERE email = 'austin@example.com'), "
            "decided_by_name = ?, decided_at = ? WHERE id = ?",
            (by_name, iso(utc_now() - timedelta(minutes=minutes_ago)), fid),
        )


def test_a_claimed_flag_cant_be_decided_by_a_second_rule_manager(client, airtable):  # noqa: F811
    _setup(client)
    make_person("rae@example.com", name="Rae Moon", rule_manager=True)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    _stuck_deciding(fid, minutes_ago=0)
    sign_in(client, "rae@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.status_code == 409 and airtable.writes == []


def test_a_stale_claim_whose_row_says_rejected_is_finished_not_declined(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    # The first approval wrote Airtable, then the process died before recording it.
    airtable.pending_table.records["recFixtureHR136"]["fields"]["Review Status"] = "Rejected"
    _stuck_deciding(fid, minutes_ago=45)
    sign_in(client, "austin@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.status_code == 409 and "already removed" in resp.get_json()["message"]
    recent = client.get("/api/review/flags").get_json()["recent"]
    assert recent[0]["id"] == fid and recent[0]["status"] == "approved"
    assert HR136 not in _ids(client)


def test_a_stale_claim_on_a_waiting_row_can_be_taken_over(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    _stuck_deciding(fid, minutes_ago=45)
    sign_in(client, "austin@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.get_json()["status"] == "declined" and HR136 in _ids(client)


@pytest.mark.parametrize("row_state", ["Approved", "gone"])
def test_approve_refuses_a_row_no_longer_waiting_and_frees_the_claim(client, airtable, row_state):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    if row_state == "gone":
        del airtable.pending_table.records["recFixtureHR136"]
    else:
        airtable.pending_table.records["recFixtureHR136"]["fields"]["Review Status"] = "Approved"
    sign_in(client, "austin@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "approve"}, headers=H)
    assert resp.status_code == 409
    assert ("now says Approved" if row_state == "Approved" else "is gone") in resp.get_json()["message"]
    assert airtable.writes == []
    assert client.get("/api/review/flags").get_json()["waiting"][0]["status"] == "waiting"
    # The claim is free again: declining still works.
    assert client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H).status_code == 200


def test_a_rule_managers_own_flag_on_an_approved_row_is_withdrawn(client, airtable):  # noqa: F811
    _setup(client)
    airtable.pending_table.records["recFixtureAJR17"]["fields"]["Review Status"] = "Approved"
    sign_in(client, "austin@example.com")
    resp = _flag(client, item=AJR17)
    assert resp.status_code == 409 and airtable.writes == []
    assert AJR17 in _ids(client)
    airtable.pending_table.records["recFixtureAJR17"]["fields"]["Review Status"] = "Pending Review"
    assert _flag(client, item=AJR17).get_json()["status"] == "approved"


def test_fixture_mode_keeps_flag_emails_local(client, review_env, monkeypatch):  # noqa: F811
    from review import flags

    monkeypatch.setattr(flags, "notify_slack", lambda text: None)
    _setup(client)
    sign_in(client, "maya@example.com")
    _flag(client)
    assert review_env["sent"] == []
    assert any("-flag-" in p.name for p in (review_env["tmp"] / "outbox").iterdir())


def test_a_claim_still_inside_a_slow_airtable_write_cant_be_taken_over(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    _stuck_deciding(fid, minutes_ago=12)  # a reject retrying through a 429 spell
    sign_in(client, "austin@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.status_code == 409


def test_a_takeover_that_cant_read_the_row_lets_go(client, airtable):  # noqa: F811
    _setup(client)
    sign_in(client, "maya@example.com")
    fid = _flag(client).get_json()["id"]
    _stuck_deciding(fid, minutes_ago=45)

    def broken(rid):
        raise ConnectionError("airtable down")

    airtable.pending_table.get = broken
    sign_in(client, "austin@example.com")
    resp = client.post(f"/api/review/flags/{fid}/decide", json={"decision": "decline"}, headers=H)
    assert resp.status_code == 502
    assert client.get("/api/review/flags").get_json()["waiting"][0]["status"] == "waiting"
