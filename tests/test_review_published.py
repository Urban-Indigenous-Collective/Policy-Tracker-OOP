"""Review panel G8 and G5: published last night, and sending a live record back."""

from __future__ import annotations

import json

import pytest

from tests.test_review_flags import FakeAirtable, FakeTable
from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures


def _setup(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    sign_in(client, "maya@example.com")


def test_the_sample_night_lists_what_was_published(client, review_env):  # noqa: F811
    _setup(client)
    p = client.get("/api/review/published").get_json()
    (item,) = p["items"]
    assert item["billId"] == "HR136" and item["status"] == "live" and len(item["questions"]) == 6
    assert item["questions"][0]["label"] == "Representation" and item["questions"][0]["explanation"]


def test_looks_right_marks_and_unmarks(client, review_env):  # noqa: F811
    _setup(client)
    assert client.post("/api/review/published/recFixtureHR136/looks-right", json={"on": True}, headers=H).get_json() == {"lookedRight": "Maya R."}
    assert client.get("/api/review/published").get_json()["items"][0]["lookedRight"] == "Maya R."
    client.post("/api/review/published/recFixtureHR136/looks-right", json={"on": False}, headers=H)
    assert client.get("/api/review/published").get_json()["items"][0]["lookedRight"] is None


class LiveFake(FakeAirtable):
    def __init__(self):
        super().__init__()
        self.live_table = FakeTable({
            "recLive1": {"id": "recLive1", "fields": {"Name": "Southern District of Mississippi: MMIP initiative", "Bill Number": "PR-0301",
                                                      "State": "MS", "Review Status": "Live", "Bill Overview (Link)": "https://example.org/pr-0301"}},
            "recLive2": {"id": "recLive2", "fields": {"Name": "No status yet", "Bill Number": "HB9", "State": "WA"}},
        })

    def find_by_url(self, table, url, field="Bill Overview (Link)"):
        return next((r for r in table.records.values() if r["fields"].get(field) == url), None)


@pytest.fixture()
def live(monkeypatch, review_env, tmp_path):  # noqa: F811
    from review import published

    fake = LiveFake()
    monkeypatch.setattr(published, "_fixture", lambda: False)
    monkeypatch.setattr(published, "_client", lambda: fake)
    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path))
    return fake


def test_send_back_backs_up_sets_the_status_and_is_audited(client, live):  # noqa: F811
    from review import config
    from review.db import connect

    _setup(client)
    assert client.post("/api/review/live/recLive1/send-back", json={"note": "Answers predate the Dec 8 rulings."}, headers=H).get_json()["sentBack"]
    assert live.writes == [("recLive1", {"Review Status": "Send Back to Pending"})]
    backup = next((config.db_path().parent / "backups" / "review_send_back").glob("*-recLive1.json"))
    assert json.loads(backup.read_text())["fields"]["Review Status"] == "Live"
    with connect() as conn:
        a = conn.execute("SELECT kind, why, backup, before FROM audit_log").fetchone()
    assert a[0] == "send_back" and a[1] == "Answers predate the Dec 8 rulings." and a[2] == backup.name
    assert json.loads(a[3]) == {"Review Status": "Live"}


def test_send_back_needs_a_note_and_a_live_row(client, live):  # noqa: F811
    _setup(client)
    assert client.post("/api/review/live/recLive1/send-back", json={"note": ""}, headers=H).status_code == 400
    live.live_table.records["recLive1"]["fields"]["Review Status"] = "Send Back to Pending"
    assert client.post("/api/review/live/recLive1/send-back", json={"note": "Wrong state."}, headers=H).status_code == 409
    assert client.post("/api/review/live/recNope1/send-back", json={"note": "Wrong state."}, headers=H).status_code == 409
    assert live.writes == []


def test_undo_restores_the_status_it_had_while_it_still_says_send_back(client, live):  # noqa: F811
    _setup(client)
    client.post("/api/review/live/recLive2/send-back", json={"note": "Wrong state."}, headers=H)
    assert client.post("/api/review/live/recLive2/send-back/undo", headers=H).get_json() == {"sentBack": False}
    assert live.writes[-1] == ("recLive2", {"Review Status": None})  # it had no status before
    client.post("/api/review/live/recLive1/send-back", json={"note": "Wrong state."}, headers=H)
    del live.live_table.records["recLive1"]  # the approval sync moved it to Pending
    resp = client.post("/api/review/live/recLive1/send-back/undo", headers=H)
    assert resp.status_code == 409 and "isn’t on the site any more" in resp.get_json()["message"]


def test_search_finds_live_records_by_name_or_number(client, live, monkeypatch):  # noqa: F811
    _setup(client)
    seen = []

    def all_(formula=None, max_records=None):
        seen.append(formula)
        return [live.live_table.records["recLive1"]]

    live.live_table.all = all_
    r = client.get("/api/review/live/search?q=Mississippi's").get_json()
    assert r["results"][0]["liveId"] == "recLive1" and r["results"][0]["billId"] == "PR-0301" and r["results"][0]["state"] == "Mississippi"
    assert "mississippi\\'s" in seen[0]  # the quote is escaped in the formula
    assert client.get("/api/review/live/search?q=a").get_json() == {"results": []}


def test_last_nights_approvals_are_found_on_the_site_by_their_link(client, live, tmp_path):  # noqa: F811
    _setup(client)
    (tmp_path / "nightly_vote_results.json").write_text(json.dumps({"night": "2026-12-10", "finished_at": "2026-12-10T10:31:00+00:00",
        "wave": {"approved": [{"record_id": "recPendingGone", "url": "https://example.org/pr-0301", "bill": "PR-0301", "title": "x", "state": "MS"}]}}))
    p = client.get("/api/review/published").get_json()
    (item,) = p["items"]
    assert item["liveId"] == "recLive1" and item["status"] == "live" and item["billId"] == "PR-0301"
    assert item["sitePath"].startswith("/states/MS/bills/pr-0301")
    client.post("/api/review/live/recLive1/send-back", json={"note": "Wrong state.", "key": "recPendingGone"}, headers=H)
    item = client.get("/api/review/published").get_json()["items"][0]
    assert item["status"] == "sent_back" and item["sentBackBy"] == "Maya R."


def test_an_approval_not_yet_synced_is_read_from_pending(client, live, tmp_path):  # noqa: F811
    _setup(client)
    live.pending_table.records["recFixtureHR136"]["fields"].update({"Bill Number": "HR136", "Review Status": "Approved", "Bill Overview (Link)": "https://example.org/hr136"})
    (tmp_path / "nightly_vote_results.json").write_text(json.dumps({"night": "n", "wave": {"approved": [{"record_id": "recFixtureHR136", "url": ""}]}}))
    (item,) = client.get("/api/review/published").get_json()["items"]
    assert item["status"] == "awaiting_sync" and item["liveId"] == ""


def test_a_sent_back_record_gets_one_review_now_with_the_note_once_it_is_back_in_pending(client, live, tmp_path):  # noqa: F811
    from review import published

    _setup(client)
    client.post("/api/review/live/recLive1/send-back", json={"note": "Answers predate the Dec 8 rulings."}, headers=H)
    # Before the approval sync moves it, nothing is filed.
    assert published.follow_up_send_backs() == 0
    # The sync moved it: a new Pending row with the same link, waiting for review.
    live.pending_table.records["recBack1"] = {"id": "recBack1", "fields": {"Bill Overview (Link)": "https://example.org/pr-0301", "Review Status": "Pending Review", "Bill Number": "PR-0301"}}
    live.find_by_url = lambda table, url, field="Bill Overview (Link)": next((r for r in table.records.values() if r["fields"].get(field) == url), None)
    assert published.follow_up_send_backs() == 1
    assert published.follow_up_send_backs() == 0  # once
    lines = [json.loads(x) for x in (tmp_path / "nightly_vote_requests.jsonl").read_text().splitlines()]
    assert [(x["action"], x["record_id"]) for x in lines] == [("review_now", "recBack1")]
    assert lines[0]["note"] == "Sent back: Answers predate the Dec 8 rulings." and lines[0]["by"] == "maya@example.com"
    assert published.sent_back_note("recBack1") == {"by": "Maya R.", "note": "Answers predate the Dec 8 rulings.", "at": published.sent_back_note("recBack1")["at"]}


def test_the_bill_screen_shows_why_it_was_sent_back(client, review_env):  # noqa: F811
    from review.db import iso, transaction

    _setup(client)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO published_marks(record_key, live_id, action, person_name, note, url, pending_id, request_id, created_at) "
            "VALUES ('x', 'recLive1', 'send_back', 'Sutton R.', 'Wrong state.', 'u', 'recFixtureHR136', 'r1', ?)",
            (iso(),),
        )
    d = client.post("/api/review/items/recFixtureHR136:indigenous_representation/open", headers=H).get_json()
    assert d["sentBack"]["by"] == "Sutton R." and d["sentBack"]["note"] == "Wrong state."


def test_a_follow_up_already_claimed_isnt_filed_twice(client, live, tmp_path):  # noqa: F811
    from review import published
    from review.db import connect, transaction

    _setup(client)
    client.post("/api/review/live/recLive1/send-back", json={"note": "Wrong state."}, headers=H)
    live.pending_table.records["recBack1"] = {"id": "recBack1", "fields": {"Bill Overview (Link)": "https://example.org/pr-0301", "Review Status": "Pending Review"}}
    live.find_by_url = lambda table, url, field="Bill Overview (Link)": next((r for r in table.records.values() if r["fields"].get(field) == url), None)
    with transaction() as conn:  # another caller got there first
        conn.execute("UPDATE published_marks SET request_id = 'claiming x'")
    assert published.follow_up_send_backs() == 0
    assert not (tmp_path / "nightly_vote_requests.jsonl").exists()
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE kind = 'review_now'").fetchone()[0] == 0
