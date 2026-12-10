"""Review panel G3: Nightly → "needs a person": held explanations, parked rows, notes."""

from __future__ import annotations

import json

import pytest

from tests.test_review_flags import FakeAirtable
from tests.test_review_panel import H, client, make_person, review_env, sign_in  # noqa: F401 - fixtures

HR = "recFixtureHR136"
FIXED = {
    "indigenous_representation": "Somewhat. The task force includes 'One representative from Papa Ola Lokahi' as a nonvoting member, so a Native Hawaiian health body has a seat but no vote. It is Somewhat rather than Yes because the role carries no vote.",
    "mechanisms": "Yes. The task force must report its findings and recommendations to the legislature before the next regular session. It is Yes because the results go to the legislature.",
}


def _setup(client):  # noqa: F811
    make_person("maya@example.com", name="Maya Rivera")
    make_person("sutton@example.com", name="Sutton Reyes")
    sign_in(client, "maya@example.com")


def _view(client):  # noqa: F811
    return client.get("/api/review/nightly").get_json()


def test_the_sample_night_shows_what_needs_a_person(client, review_env):  # noqa: F811
    _setup(client)
    v = _view(client)
    e = v["explanations"][0]
    assert e["recordId"] == HR and e["billId"] == "HR136"
    failing = {q["field"]: q for q in e["questions"] if q["failing"]}
    assert set(failing) == {"indigenous_representation", "mechanisms"} and e["failingCount"] == 2
    assert failing["indigenous_representation"]["problems"] == ["The closing sentence is missing. It needs “It is Somewhat rather than Yes because…”."]
    assert failing["mechanisms"]["problems"][0].startswith("The quote isn’t in the document: ‘submit a report of its findings’")
    assert [q["label"] for q in e["questions"]] == ["Representation", "Mechanisms", "Centering", "Survivor input", "Prevention", "Gender"]
    assert v["parked"][0]["recordId"] == "recFixtureS336" and v["parked"][0]["failures"] == 3 and not v["parked"][0]["queued"]
    assert v["notes"][0]["kind"] == "changed"
    assert v["needsCount"] == 2 and len(v["houseStyle"]) == 4


def test_recheck_runs_the_jobs_own_checks(client, review_env):  # noqa: F811
    _setup(client)
    r = client.post(f"/api/review/nightly/{HR}/recheck", json={"explanations": {"mechanisms": FIXED["mechanisms"]}}, headers=H).get_json()
    assert r["pass"] is False and r["problems"]["mechanisms"] == [] and r["problems"]["indigenous_representation"]
    r = client.post(f"/api/review/nightly/{HR}/recheck", json={"explanations": FIXED}, headers=H).get_json()
    assert r["pass"] is True


def test_approve_refuses_while_checks_fail_then_approves_once(client, review_env):  # noqa: F811
    _setup(client)
    r = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": {"mechanisms": FIXED["mechanisms"]}}, headers=H).get_json()
    assert r["approved"] is False
    r = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H).get_json()
    assert r["approved"] is True
    e = _view(client)["explanations"][0]
    assert e["approved"] and e["approvedBy"] == "Maya R." and _view(client)["needsCount"] == 1
    resp = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    assert resp.status_code == 409 and "already approved" in resp.get_json()["message"]


def test_try_again_is_queued_once(client, review_env):  # noqa: F811
    _setup(client)
    assert client.post("/api/review/nightly/recFixtureS336/try-again", headers=H).get_json() == {"queued": True}
    assert client.post("/api/review/nightly/recFixtureS336/try-again", headers=H).get_json() == {"queued": True}
    v = _view(client)
    assert v["parked"][0]["queued"] and v["needsCount"] == 1
    assert client.post("/api/review/nightly/recNotParked1/try-again", headers=H).status_code == 404


# --- against Airtable and the job's files ------------------------------------------------


@pytest.fixture()
def live(monkeypatch, review_env, tmp_path):  # noqa: F811
    """Real paths: the job's results in NIGHTLY_VOTE_DIR, a fake Airtable."""
    from review import nightly
    from review.fixtures import _BILLS

    (tmp_path / "nightly").mkdir()
    night = nightly._fixture_night()
    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path / "nightly"))
    (tmp_path / "nightly" / "nightly_vote_results.json").write_text(json.dumps(night))
    from eval_pipeline import EVAL_FIELDS

    fake = FakeAirtable()
    answers = {col: night["wave"]["held"][0]["explanations"][q]["answer"] for q, col in EVAL_FIELDS.items()}
    fake.pending_table.records[HR]["fields"].update(
        {"Summary": "A task force. Wrong sentence.", "Needs check": '• Summary sentence to confirm: "Wrong sentence." (a source says otherwise, checker)', "Flags open": 2, **answers}
    )
    monkeypatch.setattr(nightly, "_client", lambda: fake)
    # The text last night's explanation pass checked, as the job keeps it for held rows.
    texts = tmp_path / "nightly" / "nightly_vote_texts"
    texts.mkdir()
    (texts / f"{HR}.json").write_text(json.dumps({"primary": _BILLS[HR]["text"], "related": ""}))
    return fake


def test_approve_writes_the_row_with_the_jobs_closing_step_after_a_backup(client, live):  # noqa: F811
    from review import config

    _setup(client)
    r = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H).get_json()
    assert r["approved"] and r["removedSentences"] == ["Wrong sentence."]
    rid, fields = live.writes[-1]
    assert rid == HR and fields["Review Status"] == "Approved" and fields["Flags open"] == 0
    assert fields["Indigenous Representation Required?"] == "Somewhat"
    assert fields["Indigenous Representation Required"] == FIXED["indigenous_representation"]
    assert fields["Summary"] == "A task force."
    backup = next((config.db_path().parent / "backups" / "review_nightly").glob(f"*-{HR}.json"))
    assert oct(backup.stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("status", ["Approved", "Rejected"])
def test_approve_only_writes_a_row_still_waiting(client, live, status):  # noqa: F811
    _setup(client)
    live.pending_table.records[HR]["fields"]["Review Status"] = status
    resp = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    assert resp.status_code == 409 and live.writes == []


def test_approve_with_airtable_down_records_nothing(client, live):  # noqa: F811
    _setup(client)
    live.down = True
    resp = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    assert resp.status_code == 502
    assert not _view(client)["explanations"][0]["approved"]


def test_try_again_appends_the_agreed_request(client, live, tmp_path):  # noqa: F811
    _setup(client)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    lines = (tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()
    assert len(lines) == 1
    req = json.loads(lines[0])
    assert req["action"] == "try_again" and req["record_id"] == "recFixtureS336" and req["by"] == "maya@example.com"


def test_a_set_aside_document_isnt_offered_for_an_explanation_fix(client, live, monkeypatch):  # noqa: F811
    from review import flags

    monkeypatch.setattr(flags, "notify_slack", lambda text: None)
    _setup(client)
    client.post(f"/api/review/items/{HR}:indigenous_representation/flag", json={"reason": "notmmip"}, headers=H)
    v = _view(client)
    assert v["explanations"] == [] and any(n["kind"] == "set_aside" for n in v["notes"])
    assert client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H).status_code == 409


def test_a_parked_document_can_be_flagged_and_its_source_fixed(client, review_env, monkeypatch):  # noqa: F811
    from review import flags, waves

    monkeypatch.setattr(flags, "notify_slack", lambda text: None)
    monkeypatch.setattr(waves, "all_items", lambda **kw: [])  # parked: in no wave
    _setup(client)
    d = client.get("/api/review/items/recFixtureS336:parked/details").get_json()
    loaded = {k: d[k] for k in ("state", "name", "categories", "summary", "link")}
    r = client.post("/api/review/items/recFixtureS336:parked/details", json={"loaded": loaded, "value": {**loaded, "link": "https://web.archive.org/web/2020/https://example.org/s336"}}, headers=H)
    assert r.status_code == 200 and r.get_json()["changed"] == ["Bill Overview (Link)"]
    f = client.post("/api/review/items/recFixtureS336:parked/flag", json={"reason": "notpolicy"}, headers=H).get_json()
    assert f["status"] == "waiting" and f["waves"] == []
    assert _view(client)["parked"][0]["flagged"] is True


def test_try_again_can_be_taken_back_before_the_night(client, live, tmp_path):  # noqa: F811
    _setup(client)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    assert client.post("/api/review/nightly/recFixtureS336/try-again/undo", headers=H).get_json() == {"queued": False}
    lines = [json.loads(x) for x in (tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()]
    assert [x["action"] for x in lines] == ["try_again", "cancel"] and lines[1]["cancels"] == lines[0]["id"]
    assert _view(client)["parked"][0]["queued"] is False
    # Queue it again: a fresh request, not the taken-back one.
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    assert _view(client)["parked"][0]["queued"] is True


def test_undo_after_the_night_took_it_says_so(client, live, tmp_path):  # noqa: F811
    _setup(client)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    req = json.loads((tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()[0])
    (tmp_path / "nightly" / "nightly_vote_state.json").write_text(json.dumps({"requests_done": {req["id"]: "2026-12-11"}}))
    resp = client.post("/api/review/nightly/recFixtureS336/try-again/undo", headers=H)
    assert resp.status_code == 409 and "already took it" in resp.get_json()["message"]


def test_approve_checks_against_the_nights_text_including_related_context(client, live, tmp_path):  # noqa: F811
    from review.fixtures import _BILLS

    _setup(client)
    related = "The Hawaii State Legislature receives the report of its findings and recommendations every year."
    (tmp_path / "nightly" / "nightly_vote_texts" / f"{HR}.json").write_text(json.dumps({"primary": _BILLS[HR]["text"], "related": related}))
    mech = "Yes. The task force's work goes on record: the legislature 'receives the report of its findings and recommendations' each year. It is Yes because the results are published."
    r = client.post(f"/api/review/nightly/{HR}/recheck", json={"explanations": {**FIXED, "mechanisms": mech}}, headers=H).get_json()
    assert r["problems"]["mechanisms"] == [] and r["savedPage"] is False


def test_without_the_nights_text_the_check_says_it_used_the_saved_page(client, live, tmp_path, monkeypatch):  # noqa: F811
    from review import waves

    _setup(client)
    (tmp_path / "nightly" / "nightly_vote_texts" / f"{HR}.json").unlink()
    live.pending_table.records[HR]["fields"].update({"Bill Overview (Link)": "https://example.org/hr136", "Bill Text": "https://example.org/hr136.pdf"})
    seen = []
    monkeypatch.setattr(waves, "_saved_text", lambda urls: seen.append(urls) or "")
    r = client.post(f"/api/review/nightly/{HR}/recheck", json={"explanations": FIXED}, headers=H).get_json()
    assert r["savedPage"] is True
    assert seen[0] == ["https://example.org/hr136", "", "https://example.org/hr136.pdf"]  # the job's link order


def test_approve_refuses_when_an_answer_changed_since_the_night(client, live):  # noqa: F811
    _setup(client)
    live.pending_table.records[HR]["fields"]["Gender Inclusive Language?"] = "No"
    resp = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    assert resp.status_code == 409 and "answers changed since last night" in resp.get_json()["message"]
    assert live.writes == []


def test_approve_needs_a_recorded_portal_answer_for_each_flagged_question(client, live):  # noqa: F811
    from review.db import iso, transaction

    _setup(client)
    f = live.pending_table.records[HR]["fields"]
    f["Needs check"] = "• Indigenous Representation Required? proposed Yes (A Yes; B Somewhat)"
    f["Indigenous Representation Required?"] = "Yes"  # the row still holds the draft
    resp = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H)
    assert resp.status_code == 409  # no recorded answer for the flagged question
    with transaction() as conn:
        pid = conn.execute("SELECT id FROM people WHERE email = 'maya@example.com'").fetchone()[0]
        conn.execute(
            "INSERT INTO answers(item_id, wave, record_id, person_id, first_answer, final_answer, status, settled, created_at, updated_at) "
            "VALUES (?, 'indigenous_representation', ?, ?, 'Yes', 'Somewhat', 'recorded', 'changed', ?, ?)",
            (f"{HR}:indigenous_representation", HR, pid, iso(), iso()),
        )
    r = client.post(f"/api/review/nightly/{HR}/approve", json={"explanations": FIXED}, headers=H).get_json()
    assert r["approved"] is True


def test_undo_is_refused_once_a_running_night_read_the_request(client, live, tmp_path):  # noqa: F811
    _setup(client)
    client.post("/api/review/nightly/recFixtureS336/try-again", headers=H)
    req = json.loads((tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()[0])
    (tmp_path / "nightly" / "nightly_vote_started.json").write_text(json.dumps({"requests_seen": [req["id"]]}))
    resp = client.post("/api/review/nightly/recFixtureS336/try-again/undo", headers=H)
    assert resp.status_code == 409 and "already took it" in resp.get_json()["message"]


# --- the holding list (G4) --------------------------------------------------------------


def test_the_holding_list_shows_agreed_documents_with_their_answers(client, review_env):  # noqa: F811
    _setup(client)
    h = client.get("/api/review/nightly/holding").get_json()
    assert [r["recordId"] for r in h["rows"]] == ["recFixtureAJR17", "recFixtureHB251036"]  # longest wait first
    row = h["rows"][0]
    # The type is the nightly job's own guess_doc_type, whatever it says.
    assert row["billId"] == "AJR17" and row["type"] == "resolution" and row["answers"]["gender_inclusive"] == "Yes"
    assert row["waitedDays"] > 0 and row["asked"] is False
    assert [q["label"] for q in h["questions"]][0] == "Representation"


def test_review_now_queues_once_and_can_be_taken_back(client, live, tmp_path):  # noqa: F811
    _setup(client)
    (tmp_path / "nightly" / "nightly_vote_state.json").write_text(json.dumps({"agreed": [HR]}))
    assert client.post(f"/api/review/nightly/{HR}/review-now", headers=H).get_json() == {"queued": True}
    assert client.post(f"/api/review/nightly/{HR}/review-now", headers=H).get_json() == {"queued": True}
    lines = [json.loads(x) for x in (tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()]
    assert [x["action"] for x in lines] == ["review_now"]
    rows = client.get("/api/review/nightly/holding").get_json()["rows"]
    assert rows[0]["recordId"] == HR and rows[0]["asked"] is True
    assert client.post(f"/api/review/nightly/{HR}/review-now/undo", headers=H).get_json() == {"queued": False}
    lines = [json.loads(x) for x in (tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()]
    assert lines[-1]["action"] == "cancel" and lines[-1]["cancels"] == lines[0]["id"]
    assert client.get("/api/review/nightly/holding").get_json()["rows"][0]["asked"] is False


def test_review_now_only_for_documents_on_the_holding_list(client, live, tmp_path):  # noqa: F811
    _setup(client)
    (tmp_path / "nightly" / "nightly_vote_state.json").write_text(json.dumps({"agreed": []}))
    assert client.post(f"/api/review/nightly/{HR}/review-now", headers=H).status_code == 404


def test_undo_review_now_is_refused_once_a_night_read_it(client, live, tmp_path):  # noqa: F811
    _setup(client)
    (tmp_path / "nightly" / "nightly_vote_state.json").write_text(json.dumps({"agreed": [HR]}))
    client.post(f"/api/review/nightly/{HR}/review-now", headers=H)
    req = json.loads((tmp_path / "nightly" / "nightly_vote_requests.jsonl").read_text().splitlines()[0])
    (tmp_path / "nightly" / "nightly_vote_started.json").write_text(json.dumps({"requests_seen": [req["id"]]}))
    resp = client.post(f"/api/review/nightly/{HR}/review-now/undo", headers=H)
    assert resp.status_code == 409 and "next wave" in resp.get_json()["message"]


def test_an_older_nightly_actions_table_is_migrated(tmp_path):
    import sqlite3

    from review import db

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE nightly_actions (id INTEGER PRIMARY KEY, night TEXT NOT NULL DEFAULT '', record_id TEXT NOT NULL, "
        "action TEXT NOT NULL CHECK (action IN ('approved', 'try_again')), person_id INTEGER, person_name TEXT NOT NULL DEFAULT '', "
        "detail TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);"
        "INSERT INTO nightly_actions(record_id, action, created_at) VALUES ('rec1', 'try_again', 'x');"
    )
    conn.commit()
    conn.close()
    db.init(path)
    with db.transaction(path) as c:
        c.execute("INSERT INTO nightly_actions(record_id, action, created_at) VALUES ('rec2', 'review_now', 'y')")
        assert [r[0] for r in c.execute("SELECT record_id FROM nightly_actions ORDER BY id")] == ["rec1", "rec2"]


def test_a_review_now_document_whose_vote_failed_stays_on_the_list(client, live, tmp_path):  # noqa: F811
    _setup(client)
    (tmp_path / "nightly" / "nightly_vote_state.json").write_text(json.dumps({"agreed": [], "review_now": [HR]}))
    rows = client.get("/api/review/nightly/holding").get_json()["rows"]
    assert [r["recordId"] for r in rows] == [HR] and rows[0]["placed"] is True and rows[0]["asked"] is True


# --- the 95% bar (G9) ---------------------------------------------------------------------


def test_the_bar_compares_agreed_answers_with_blind_first_answers(client, review_env, tmp_path, monkeypatch):  # noqa: F811
    from review.db import iso, transaction

    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path))
    make_person("austin@example.com", name="Austin Serio", rule_manager=True)
    _setup(client)
    log = [
        {"item_id": "recA:gender_inclusive", "doc_type": "bill", "proposed": "Yes", "unanimous": True},
        {"item_id": "recB:gender_inclusive", "doc_type": "bill", "proposed": "Yes", "unanimous": True},
        {"item_id": "recC:mechanisms", "doc_type": "resolution", "proposed": "No", "unanimous": True},
        {"item_id": "recD:mechanisms", "doc_type": "resolution", "proposed": "No", "unanimous": False},  # not agreed: left out
    ]
    (tmp_path / "nightly_vote_items.jsonl").write_text("\n".join(json.dumps(x) for x in log))
    with transaction() as conn:
        pid = conn.execute("SELECT id FROM people WHERE email = 'maya@example.com'").fetchone()[0]
        for item, first in (("recA:gender_inclusive", "Yes"), ("recB:gender_inclusive", "Yes"), ("recC:mechanisms", "Somewhat"), ("recD:mechanisms", "No")):
            conn.execute(
                "INSERT INTO answers(item_id, wave, record_id, person_id, first_answer, final_answer, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'recorded', ?, ?)",
                (item, item.split(":")[1], item.split(":")[0], pid, first, first, iso(), iso()),
            )
    b = client.get("/api/review/nightly/bar").get_json()
    assert b["bar"] == 0.95 and b["overall"]["answers"] == 3 and b["overall"]["correct"] == 2 and b["overall"]["proven"] is False
    assert b["byType"]["bill"]["accuracy"] == 1.0 and b["byType"]["resolution"]["correct"] == 0
    assert b["missCount"] == 1 and "misses" not in b  # reviewers see the count only
    sign_in(client, "austin@example.com")
    m = client.get("/api/review/nightly/bar").get_json()["misses"]
    assert m == [{"itemId": "recC:mechanisms", "billId": "", "question": "Mechanisms", "docType": "resolution", "agreed": "No", "reviewer": "Somewhat"}]


def test_the_bar_with_nothing_checked_yet(client, review_env, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path))
    _setup(client)
    b = client.get("/api/review/nightly/bar").get_json()
    assert b["overall"]["answers"] == 0 and b["overall"]["accuracy"] is None and b["byType"] == {}
