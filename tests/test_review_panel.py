"""Review panel: auth, invites, waves, pushback, locks, rule changes, people, emails."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest

H = {"X-Review-Request": "1"}


@pytest.fixture()
def review_env(tmp_path, monkeypatch):
    monkeypatch.setenv("REVIEW_DB_PATH", str(tmp_path / "review.db"))
    monkeypatch.setenv("REVIEW_DEV_OUTBOX", str(tmp_path / "outbox"))
    monkeypatch.setenv("REVIEW_MAIL_PROVIDER", "shared")
    from review import model, waves

    waves.clear_cache()
    model._health.update(at=0.0, ok=None, reason="")
    sent: list[dict] = []
    import subscriptions.mail as mail

    monkeypatch.setattr(mail, "send_email", lambda *, to, subject, html: sent.append({"to": to, "subject": subject, "html": html}))
    return {"tmp": tmp_path, "sent": sent}


@pytest.fixture()
def client(review_env):
    import app as app_module
    from review.db import transaction
    from review.auth import ensure_owner

    with transaction() as conn:
        ensure_owner(conn)
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def make_person(email, *, role="reviewer", password="correct horse battery", name="", rule_manager=False, is_uic=False, access_ends=None):
    from review.auth import hash_password
    from review.db import iso, transaction

    with transaction() as conn:
        cur = conn.execute(
            "INSERT INTO people(email, name, role, rule_manager, is_uic, status, password_hash, signs_in_with, access_ends, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?, 'password', ?, ?)",
            (email, name, role, 1 if rule_manager else 0, 1 if is_uic else 0, hash_password(password), access_ends, iso()),
        )
        return int(cur.lastrowid)


def sign_in(client, email, password="correct horse battery"):
    return client.post("/api/review/auth/password", json={"email": email, "password": password}, headers=H)


def token_from(sent):
    m = re.search(r"token=([A-Za-z0-9_\-]+)", sent[-1]["html"])
    assert m
    return m.group(1)


# --- auth -----------------------------------------------------------------------------


def test_password_sign_in_sets_httponly_cookies_and_me_works(client, monkeypatch):
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "https://policy.example.org")  # Secure cookies on https
    make_person("maya@example.com", name="Maya Rivera")
    resp = sign_in(client, "maya@example.com")
    assert resp.status_code == 200
    cookies = resp.headers.getlist("Set-Cookie")
    assert any(c.startswith("uic_review_at=") and "HttpOnly" in c and "Secure" in c and "SameSite=Strict" in c for c in cookies)
    me = client.get("/api/review/me").get_json()["me"]
    assert me["shortName"] == "Maya R." and me["role"] == "reviewer"


def test_wrong_password_and_unknown_email_look_the_same(client):
    make_person("maya@example.com")
    a = sign_in(client, "maya@example.com", "wrong password!!")
    b = sign_in(client, "nobody@example.com", "wrong password!!")
    assert a.status_code == b.status_code == 401
    assert a.get_json() == b.get_json()


def test_sign_in_is_rate_limited(client, monkeypatch):
    monkeypatch.setenv("REVIEW_SIGNIN_RATE_MAX", "3")
    make_person("maya@example.com")
    codes = [sign_in(client, "maya@example.com", "nope nope nope").status_code for _ in range(4)]
    assert codes[-1] == 429


def test_posts_need_the_request_header(client):
    make_person("maya@example.com")
    assert client.post("/api/review/auth/password", json={"email": "maya@example.com", "password": "x"}).status_code == 403


def test_end_date_stops_sign_in(client):
    make_person("intern@example.com", access_ends=(date.today() - timedelta(days=1)).isoformat())
    assert sign_in(client, "intern@example.com").status_code == 401


def test_refresh_rechecks_access(client):
    from review.db import transaction

    pid = make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    client.delete_cookie("uic_review_at", path="/api/review")
    assert client.get("/api/review/me").status_code == 200  # refreshed from the refresh cookie
    with transaction() as conn:
        conn.execute("UPDATE people SET status = 'ended' WHERE id = ?", (pid,))
    client.delete_cookie("uic_review_at", path="/api/review")
    assert client.get("/api/review/me").status_code == 401


def test_sign_out_ends_the_session(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    assert client.post("/api/review/auth/sign-out", headers=H).status_code == 200
    assert client.get("/api/review/me").status_code == 401


def test_password_hash_is_argon2_and_min_length(client):
    from review.auth import AuthError, hash_password

    assert hash_password("twelve chars!").startswith("$argon2id$")
    with pytest.raises(AuthError):
        hash_password("short")


# --- invites and resets ---------------------------------------------------------------


def test_invite_set_password_flow_single_use(client, review_env):
    make_person("admin@example.com", role="admin", name="Jordan Tso")
    sign_in(client, "admin@example.com")
    r = client.post("/api/review/people/invite", json={"email": "Maya@Example.com", "name": "Maya Rivera", "role": "reviewer", "accessEnds": (date.today() + timedelta(days=90)).isoformat()}, headers=H)
    assert r.status_code == 200, r.get_json()
    token = token_from(review_env["sent"])
    from review.db import connect

    with connect() as conn:
        stored = [row[0] for row in conn.execute("SELECT token_hash FROM tokens")]
    assert token not in stored and len(stored[0]) == 64  # only a hash is kept
    info = client.get(f"/api/review/auth/token?token={token}").get_json()
    assert info["state"] == "ok" and info["email"] == "maya@example.com" and info["invitedBy"] == "Jordan T."
    other = client.application.test_client()
    assert other.post("/api/review/auth/token", json={"token": token, "password": "short"}, headers=H).status_code == 400
    assert other.post("/api/review/auth/token", json={"token": token, "password": "a long enough password"}, headers=H).status_code == 200
    assert other.get("/api/review/me").get_json()["me"]["email"] == "maya@example.com"
    assert client.get(f"/api/review/auth/token?token={token}").get_json()["state"] == "used"


def test_expired_invite(client, review_env):
    from review.db import transaction

    make_person("admin@example.com", role="admin")
    sign_in(client, "admin@example.com")
    client.post("/api/review/people/invite", json={"email": "lee@example.com", "role": "reviewer"}, headers=H)
    token = token_from(review_env["sent"])
    with transaction() as conn:
        conn.execute("UPDATE tokens SET expires_at = '2020-01-01T00:00:00+00:00'")
    assert client.get(f"/api/review/auth/token?token={token}").get_json()["state"] == "expired"


def test_reset_request_never_reveals_membership(client, review_env):
    make_person("maya@example.com")
    a = client.post("/api/review/auth/reset-request", json={"email": "maya@example.com"}, headers=H)
    b = client.post("/api/review/auth/reset-request", json={"email": "stranger@example.com"}, headers=H)
    assert a.get_json() == b.get_json() == {"ok": True}
    assert len(review_env["sent"]) == 1 and review_env["sent"][0]["to"] == "maya@example.com"
    token = token_from(review_env["sent"])
    assert client.post("/api/review/auth/token", json={"token": token, "password": "brand new password"}, headers=H).status_code == 200
    assert sign_in(client, "maya@example.com", "brand new password").status_code == 200


def test_reset_link_lasts_one_hour(client, review_env):
    from review.db import connect, parse_iso

    make_person("maya@example.com")
    client.post("/api/review/auth/reset-request", json={"email": "maya@example.com"}, headers=H)
    with connect() as conn:
        t = conn.execute("SELECT created_at, expires_at FROM tokens").fetchone()
    assert (parse_iso(t[1]) - parse_iso(t[0])).total_seconds() == 3600


# --- Google ---------------------------------------------------------------------------


def test_google_uic_hd_is_admin_but_email_text_alone_is_not(client):
    from review.auth import AuthError, sign_in_with_google

    p, via = sign_in_with_google(sub="g-1", email="jordan@urbanindigenouscollective.org", email_verified=True, hd="urbanindigenouscollective.org", name="Jordan Tso")
    assert p.is_admin and p.is_uic and via == "google_uic"
    with pytest.raises(AuthError) as exc:
        sign_in_with_google(sub="g-2", email="fake@urbanindigenouscollective.org", email_verified=True, hd=None, name="Fake")
    assert exc.value.code == "not_invited"


def test_google_invited_personal_account(client):
    from review.auth import sign_in_with_google
    from review.db import iso, transaction

    with transaction() as conn:
        conn.execute("INSERT INTO people(email, role, status, created_at) VALUES ('sam@example.com', 'reviewer', 'invited', ?)", (iso(),))
    p, via = sign_in_with_google(sub="g-3", email="sam@example.com", email_verified=True, hd=None, name="Sam Kee")
    assert p.status == "active" and not p.is_admin and via == "google"


def test_google_callback_rejects_bad_state(client):
    r = client.get("/api/review/auth/google/callback?state=x&code=y")
    assert r.status_code == 302 and "notice=google_failed" in r.headers["Location"]


def test_safe_next_only_allows_review_paths():
    from review.google_oauth import safe_next

    assert safe_next("/review/rule-changes?id=3") == "/review/rule-changes?id=3"
    assert safe_next("https://evil.example") == "/review"
    assert safe_next("//evil.example/review") == "/review"


# --- waves ----------------------------------------------------------------------------


def test_waves_overview_skips_empty_waves(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    ov = client.get("/api/review/waves").get_json()
    assert [w["wave"] for w in ov["waves"]] == ["indigenous_representation", "prevention_efforts"]
    assert ov["current"] == "indigenous_representation"


def test_draft_hidden_until_answer_and_agreeing_records_without_pushback(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    item = client.post("/api/review/items/recFixtureHR136:indigenous_representation/open", headers=H).get_json()
    assert "draft" not in item and item["quotes"][0]["mark"] == "One representative from Papa Ola Lokahi"
    a = client.post("/api/review/items/recFixtureHR136:indigenous_representation/answer", json={"answer": "Yes", "why": "Listed seat"}, headers=H).get_json()
    assert a["status"] == "recorded" and a["settled"] == "agreed" and a["exchange"] == []


def test_disagreeing_gets_one_pushback_one_reply_then_keep_or_change(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    iid = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    a = client.post(f"/api/review/items/{iid}/answer", json={"answer": "Somewhat", "why": "They shape the work"}, headers=H).get_json()
    assert a["status"] == "open" and a["exchange"][-1]["who"] == "model"
    assert a["exchange"][-1]["ruleLine"] == "No"
    r = client.post(f"/api/review/answers/{a['id']}/reply", json={"text": "But they advise"}, headers=H).get_json()
    assert [m["who"] for m in r["exchange"]] == ["you", "model", "you", "model"]
    assert client.post(f"/api/review/answers/{a['id']}/reply", json={"text": "again"}, headers=H).status_code == 409
    assert client.post(f"/api/review/answers/{a['id']}/settle", json={"choice": "maybe"}, headers=H).status_code == 400
    done = client.post(f"/api/review/answers/{a['id']}/settle", json={"choice": "keep"}, headers=H).get_json()
    assert done["final"] == "Somewhat" and done["settled"] == "kept"


def test_offline_model_records_pending_then_bill_comes_back(client, monkeypatch):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    monkeypatch.setenv("REVIEW_MODEL_STUB_OFFLINE", "1")
    iid = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    a = client.post(f"/api/review/items/{iid}/answer", json={"answer": "Yes", "why": "x"}, headers=H).get_json()
    assert a["offline"] is True and a["offlinePlanned"] is False
    p = client.post(f"/api/review/answers/{a['id']}/pending", headers=H).get_json()
    assert p["status"] == "pending" and p["final"] == "Yes"
    summary = client.get("/api/review/waves/indigenous_representation/summary").get_json()
    assert next(r for r in summary["rows"] if r["itemId"] == iid)["how"] == "Pushback pending"
    monkeypatch.delenv("REVIEW_MODEL_STUB_OFFLINE")
    from review import model

    assert model.sweep_pending() == 1
    wave = client.get("/api/review/waves/indigenous_representation").get_json()
    assert wave["next"] == iid  # it comes back to the same reviewer first
    back = client.get(f"/api/review/answers/{a['id']}").get_json()
    assert back["status"] == "ready" and back["exchange"][-1]["who"] == "model"
    assert client.post(f"/api/review/answers/{a['id']}/settle", json={"choice": "change"}, headers=H).get_json()["settled"] == "changed"


def test_offline_for_the_overnight_check_is_flagged_planned(client, monkeypatch):
    """The maintenance marker (overnight answer check) tells reviewers why the model is away."""
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    monkeypatch.setenv("REVIEW_MODEL_STUB_OFFLINE", "planned")
    iid = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    a = client.post(f"/api/review/items/{iid}/answer", json={"answer": "Yes", "why": "x"}, headers=H).get_json()
    assert a["offline"] is True and a["offlinePlanned"] is True
    assert client.get(f"/api/review/answers/{a['id']}").get_json()["offlinePlanned"] is True


def test_rule_lines_carry_shorter_bill_and_phone_wording(client):
    from review.db import connect
    from review.rules import RULES, lines_for

    with connect() as conn:
        rep = {l["tier"]: l for l in lines_for(conn, "indigenous_representation")}
        prev = {l["tier"]: l for l in lines_for(conn, "prevention_efforts")}
    full = RULES["indigenous_representation"]["lines"]
    assert rep["Somewhat"]["bill"].startswith("Inclusion is possible but not guaranteed: a broader group, one optional seat")
    assert rep["Somewhat"]["phone"].startswith("Possible but not guaranteed")
    assert rep["Yes"]["bill"] == full["Yes"] and rep["Yes"]["phone"].startswith("The document gives a member")
    assert rep["No"]["bill"] == rep["No"]["phone"] == full["No"]
    assert all(l["bill"] == l["phone"] == l["text"] for l in prev.values())  # no short wording: full lines


def test_locks_show_who_has_the_bill_and_expire(client):
    from review.db import transaction

    make_person("maya@example.com", name="Maya Rivera")
    make_person("jordan@example.com", name="Jordan Tso")
    sign_in(client, "jordan@example.com")
    iid = "recFixtureHB251036:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    other = client.application.test_client()
    sign_in(other, "maya@example.com")
    locked = other.post(f"/api/review/items/{iid}/open", headers=H).get_json()
    assert locked["lockedBy"] == {"name": "Jordan T.", "initials": "JT"} and locked["quotes"] == []
    assert other.post(f"/api/review/items/{iid}/answer", json={"answer": "Yes"}, headers=H).status_code == 409
    wave = other.get(f"/api/review/waves/indigenous_representation?skip={iid}").get_json()
    assert wave["next"] != iid
    with transaction() as conn:
        conn.execute("UPDATE locks SET heartbeat_at = '2020-01-01T00:00:00+00:00'")
    assert other.post(f"/api/review/items/{iid}/open", headers=H).get_json()["lockedBy"] is None


def test_leaving_frees_the_lock(client):
    make_person("maya@example.com")
    make_person("jordan@example.com")
    sign_in(client, "jordan@example.com")
    iid = "recFixtureHB251036:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    client.post(f"/api/review/items/{iid}/leave", headers=H)
    other = client.application.test_client()
    sign_in(other, "maya@example.com")
    assert other.post(f"/api/review/items/{iid}/open", headers=H).get_json()["lockedBy"] is None


def test_wave_complete_tallies_and_by_column(client):
    make_person("maya@example.com", name="Maya Rivera")
    make_person("jordan@example.com", name="Jordan Tso")
    sign_in(client, "maya@example.com")
    other = client.application.test_client()
    sign_in(other, "jordan@example.com")
    answers = {"recFixtureHR136": "Yes", "recFixtureAJR17": "No", "recFixtureS336": "No"}
    for rid, ans in answers.items():
        iid = f"{rid}:indigenous_representation"
        client.post(f"/api/review/items/{iid}/open", headers=H)
        client.post(f"/api/review/items/{iid}/answer", json={"answer": ans}, headers=H)
    iid = "recFixtureHB251036:indigenous_representation"
    other.post(f"/api/review/items/{iid}/open", headers=H)
    a = other.post(f"/api/review/items/{iid}/answer", json={"answer": "Somewhat"}, headers=H).get_json()
    other.post(f"/api/review/answers/{a['id']}/settle", json={"choice": "change"}, headers=H)
    s = client.get("/api/review/waves/indigenous_representation/summary").get_json()
    assert s["tallies"] == {"agreed": 3, "changed": 1, "kept": 0, "pending": 0}
    assert {r["billId"]: r["by"] for r in s["rows"]}["HB25-1036"] == "Jordan T."
    assert s["nextWave"] == "prevention_efforts"
    assert client.get("/api/review/waves").get_json()["current"] == "prevention_efforts"


def test_undo_reopens_the_bill(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    iid = "recFixtureHR136:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    a = client.post(f"/api/review/items/{iid}/answer", json={"answer": "Yes"}, headers=H).get_json()
    client.post(f"/api/review/answers/{a['id']}/undo", headers=H)
    assert client.get("/api/review/waves/indigenous_representation").get_json()["items"][0]["state"] == "open"


# --- rules and rule changes -----------------------------------------------------------


def test_rules_cover_every_question_and_prevention_has_no_somewhat():
    from review.rules import RULES, choices

    assert choices("prevention_efforts") == ["Yes", "No"]
    assert all(r["question"].endswith("?") for r in RULES.values())


def _activate_owner(email="owner@urbanindigenouscollective.org"):
    """The seeded owner starts as an invite; give it a password so tests can sign in."""
    from review.auth import hash_password
    from review.db import transaction

    with transaction() as conn:
        conn.execute(
            "UPDATE people SET status = 'active', password_hash = ?, signs_in_with = 'password' WHERE email = ?",
            (hash_password("correct horse battery"), email),
        )


def test_owner_admins_hand_on_ownership_and_rule_managers(client, review_env):
    """Reviewer < admin < owner admin; rule manager is granted case by case by owner admins.
    Owners are managed in the app, so the panel never depends on one address."""
    from review.db import connect, transaction
    from review.auth import ensure_owner

    _activate_owner()
    co = make_person("sutton@urbanindigenouscollective.org", role="admin", is_uic=True)
    admin = make_person("admin@example.com", role="admin")
    rev = make_person("rev@example.com")
    make_person("rm@example.com", rule_manager=True)

    o = client.application.test_client()
    sign_in(o, "owner@urbanindigenouscollective.org")
    me = o.get("/api/review/me").get_json()["me"]
    assert me["isOwner"] and me["isRuleManager"]  # the first seeded owner also gets rule-change emails
    assert o.post(f"/api/review/people/{co}/owner", json={"on": True}, headers=H).status_code == 200

    c = client.application.test_client()
    sign_in(c, "sutton@urbanindigenouscollective.org")
    me = c.get("/api/review/me").get_json()["me"]
    assert me["isOwner"] and me["isAdmin"] and not me["isRuleManager"]  # owning doesn't mean emails
    listing = c.get("/api/review/people").get_json()
    assert listing["canManageOwners"] and listing["canAppointRuleManagers"]
    assert next(p for p in listing["people"] if p["id"] == co)["role"] == "owner"
    assert c.get("/api/review/proposals").status_code == 403  # rule changes need the rule-manager grant
    assert c.post(f"/api/review/people/{rev}/rule-manager", json={"on": True}, headers=H).status_code == 200

    # Admins add people and promote reviewers, but can't touch owners or appoint rule managers.
    a = client.application.test_client()
    sign_in(a, "admin@example.com")
    assert a.post(f"/api/review/people/{rev}/role", json={"role": "admin"}, headers=H).status_code == 200
    assert a.post(f"/api/review/people/{co}/owner", json={"on": False}, headers=H).status_code == 403
    assert a.post(f"/api/review/people/{rev}/owner", json={"on": True}, headers=H).status_code == 403
    assert a.post(f"/api/review/people/{co}/role", json={"role": "reviewer"}, headers=H).status_code == 403
    assert a.post(f"/api/review/people/{rev}/rule-manager", json={"on": False}, headers=H).status_code == 403

    # Rule-change emails go to rule managers only.
    sign_in(client, "rev@example.com")
    iid = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    assert client.post("/api/review/proposals", json={"itemId": iid, "line": "Somewhat", "text": "So is asking Tribes for recommendations.", "why": "x"}, headers=H).status_code == 200
    assert {m["to"] for m in review_env["sent"]} == {"owner@urbanindigenouscollective.org", "rm@example.com", "rev@example.com"}

    # Ownership passes on: the co-owner removes the original, then can't remove the last one.
    oid = o.get("/api/review/me").get_json()["me"]["id"]
    assert c.post(f"/api/review/people/{oid}/owner", json={"on": False}, headers=H).status_code == 200
    assert c.post(f"/api/review/people/{co}/owner", json={"on": False}, headers=H).get_json()["error"] == "last_owner"
    assert o.post(f"/api/review/people/{co}/owner", json={"on": False}, headers=H).status_code == 403  # no longer an owner

    # The server settings only seed owners while none is left.
    with transaction() as conn:
        ensure_owner(conn)
    with connect() as conn:
        owners = [r[0] for r in conn.execute("SELECT email FROM people WHERE is_owner = 1")]
    assert owners == ["sutton@urbanindigenouscollective.org"]
    with transaction() as conn:
        conn.execute("UPDATE people SET status = 'ended', is_owner = 0")
        ensure_owner(conn)
    with connect() as conn:
        assert [r[0] for r in conn.execute("SELECT email FROM people WHERE is_owner = 1")] == ["owner@urbanindigenouscollective.org"]
    assert admin  # (used above)


def test_proposal_emails_rule_managers_and_decision_emails_proposer(client, review_env):
    from review.rules import RULES

    make_person("maya@example.com", name="Maya Rivera")
    make_person("rm@example.com", name="Rae Moon", rule_manager=True)
    sign_in(client, "maya@example.com")
    iid = "recFixtureAJR17:indigenous_representation"
    client.post(f"/api/review/items/{iid}/open", headers=H)
    a = client.post(f"/api/review/items/{iid}/answer", json={"answer": "Somewhat"}, headers=H).get_json()
    r = client.post("/api/review/proposals", json={"itemId": iid, "line": "Somewhat", "text": "So is asking Tribes for recommendations.", "why": "It gives them a say.", "answerId": a["id"]}, headers=H)
    assert r.status_code == 200
    assert {m["to"] for m in review_env["sent"]} == {"rm@example.com"}  # owner hasn't signed in yet
    assert "Rule change proposed: Indigenous representation, Somewhat line" == review_env["sent"][0]["subject"]
    assert client.get("/api/review/proposals").status_code == 403  # reviewers don't see the page

    rm = client.application.test_client()
    sign_in(rm, "rm@example.com")
    q = rm.get("/api/review/proposals").get_json()
    p = q["waiting"][0]
    assert p["before"] == RULES["indigenous_representation"]["lines"]["Somewhat"]
    assert "AJR17" in p["conflict"]  # the Dec 8 change came from AJR17
    d = rm.post(f"/api/review/proposals/{p['id']}/decide", json={"decision": "approve", "note": "Good catch"}, headers=H).get_json()
    assert d["status"] == "approved"
    assert review_env["sent"][-1]["to"] == "maya@example.com" and "approved" in review_env["sent"][-1]["subject"]
    item = client.post(f"/api/review/items/{iid}/open", headers=H).get_json()
    somewhat = next(line for line in item["rule"]["lines"] if line["tier"] == "Somewhat")
    assert somewhat["text"].endswith("So is asking Tribes for recommendations.")
    from review.rules import prompt_rubric

    assert "asking Tribes for recommendations" not in prompt_rubric("indigenous_representation")


def test_approval_sends_checked_answers_back(client):
    make_person("maya@example.com")
    make_person("rm@example.com", rule_manager=True)
    sign_in(client, "maya@example.com")
    for rid in ("recFixtureAJR17", "recFixtureS336"):
        iid = f"{rid}:indigenous_representation"
        client.post(f"/api/review/items/{iid}/open", headers=H)
        client.post(f"/api/review/items/{iid}/answer", json={"answer": "No"}, headers=H)
    client.post("/api/review/proposals", json={"itemId": "recFixtureAJR17:indigenous_representation", "line": "Somewhat", "text": "So is asking Tribes for recommendations."}, headers=H)
    rm = client.application.test_client()
    sign_in(rm, "rm@example.com")
    p = rm.get("/api/review/proposals").get_json()["waiting"][0]
    assert len(p["affected"]) == 2
    first = p["affected"][0]["answerId"]
    d = rm.post(f"/api/review/proposals/{p['id']}/decide", json={"decision": "approve", "reopen": [first]}, headers=H).get_json()
    assert d["reopened"] == [first]
    states = {c["billId"]: c["state"] for c in client.get("/api/review/waves/indigenous_representation").get_json()["items"]}
    assert states["AJR17"] == "open" and states["S. 336"] == "done"
    rm.post(f"/api/review/proposals/{p['id']}/undo", headers=H)
    states = {c["billId"]: c["state"] for c in client.get("/api/review/waves/indigenous_representation").get_json()["items"]}
    assert states["AJR17"] == "done"


def test_decided_table_has_the_dec_8_history(client):
    make_person("rm@example.com", rule_manager=True)
    sign_in(client, "rm@example.com")
    q = client.get("/api/review/proposals").get_json()
    assert [d["billId"] for d in q["decided"][:3]] and {"HR136", "HB25-1036", "AJR17"} <= {d["billId"] for d in q["decided"]}


# --- people ---------------------------------------------------------------------------


def test_people_permissions(client, review_env):
    from review.db import connect

    make_person("rev@example.com")
    admin_id = make_person("admin@example.com", role="admin")
    target = make_person("sam@example.com", name="Sam Kee")
    sign_in(client, "rev@example.com")
    assert client.get("/api/review/people").status_code == 403
    a = client.application.test_client()
    sign_in(a, "admin@example.com")
    people = a.get("/api/review/people").get_json()["people"]
    assert people[0]["role"] == "owner"
    assert a.post(f"/api/review/people/{target}/role", json={"role": "admin"}, headers=H).status_code == 200
    assert a.post(f"/api/review/people/{target}/rule-manager", json={"on": True}, headers=H).status_code == 403  # owner only
    assert a.post(f"/api/review/people/{admin_id}/end", headers=H).status_code == 403  # not yourself
    assert a.post(f"/api/review/people/{target}/end", headers=H).status_code == 200
    with connect() as conn:
        assert conn.execute("SELECT status FROM people WHERE id = ?", (target,)).fetchone()[0] == "ended"
    assert sign_in(client.application.test_client(), "sam@example.com").status_code == 401


def test_water_switch_saved_as_boolean(client):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    assert client.get("/api/review/me").get_json()["me"]["waterOn"] is None  # missing means on
    assert client.post("/api/review/me/water", json={"on": "no"}, headers=H).status_code == 400
    client.post("/api/review/me/water", json={"on": False}, headers=H)
    assert client.get("/api/review/me").get_json()["me"]["waterOn"] is False


# --- parsing, emails, model -----------------------------------------------------------


def test_parse_needs_check():
    from review.waves import parse_needs_check

    text = (
        "• Indigenous Representation Required? proposed Yes (draft Yes; per-question pass No; Gemma re-check Yes)\n"
        '    per-question pass: "seat for the Tribe; appointed by the council"\n'
        '    Gemma re-check: "one representative from the Nation"\n'
        "• Summary sentence to confirm: \"x\" (no supporting text found, Qwen)\n"
        "• Mechanisms for Evaluation? proposed Somewhat (draft Somewhat; per-question pass Yes)\n"
    )
    out = parse_needs_check(text)
    assert out["indigenous_representation"]["proposed"] == "Yes"
    assert out["indigenous_representation"]["quotes"] == ["seat for the Tribe", "appointed by the council", "one representative from the Nation"]
    assert out["mechanisms"]["quotes"] == []


def test_emails_render_with_logo_size_and_escape(client):
    from review import emails

    subject, page = emails.render_invite(link="http://x/review/set-password?token=t", inviter="Jordan T.", name="<Maya>", access_ends="May 28, 2027")
    assert 'width="104"' in page and "&lt;Maya&gt;" in page and "May 28, 2027" in page
    p = {"id": 1, "line": "Somewhat", "by": "Maya R.", "waveTitle": "Indigenous representation", "before": "Old line.", "added": "New bit.", "why": "Because", "conflict": "", "affected": [{}], "source": {"billId": "AJR17", "place": "CALIFORNIA · 2019 · RESOLUTION"}}
    subject, page = emails.render_rule_change_proposed(p, link="http://x")
    assert subject == "Rule change proposed: Indigenous representation, Somewhat line"
    assert "Maya R. wants to change the Somewhat line" in page and "1 recorded answer could change." in page


def test_parse_model_reply_handles_fences_and_bad_json():
    from review.model import parse_reply

    out = parse_reply('```json\n{"message": "I\'d answer No.", "rule_line": "no", "quote": 5}\n```', "No", 2)
    assert out == {"text": "I'd answer No.", "ruleLine": "No", "quote": 2}
    assert parse_reply("plain words", "Yes", 1)["text"] == "plain words"


def test_backup_snapshot(client, review_env):
    from review.db import backup

    make_person("maya@example.com")
    dest = backup(review_env["tmp"] / "backups", keep=2)
    assert dest.exists() and dest.stat().st_size > 0


def test_review_mail_override_keeps_mail_local(client, review_env, monkeypatch):
    from review import emails

    monkeypatch.setenv("REVIEW_MAIL_PROVIDER", "log")
    emails.send_reset("maya@example.com", token="tok")
    assert review_env["sent"] == []
    assert len(list((review_env["tmp"] / "outbox").glob("*-reset-*.html"))) == 1


# --- Claude on Austin's Mac first, Qwen as the fallback -------------------------------------

RUNNER = {"Authorization": "Bearer runner-secret", "X-Review-Request": "1"}


@pytest.fixture()
def live_claude(monkeypatch):
    """Live mode, Claude primary, with Qwen replaced by a fake that records its calls."""
    from review import model

    monkeypatch.setenv("REVIEW_MODEL", "live")
    monkeypatch.setenv("REVIEW_MODEL_PRIMARY", "claude")
    monkeypatch.setenv("REVIEW_RUNNER_TOKEN", "runner-secret")
    monkeypatch.setattr(model, "maintenance_reason", lambda: "")
    model._health.update(at=__import__("time").time(), ok=True, reason="")  # Qwen's health check: up
    qwen_calls: list = []

    def fake_qwen(messages):
        qwen_calls.append(messages)
        return json.dumps({"message": "I'd answer No. (Qwen)", "rule_line": "No", "quote": 1})

    monkeypatch.setattr(model, "_call_live", fake_qwen)
    return qwen_calls


def _disagree(client, iid="recFixtureAJR17:indigenous_representation"):
    make_person("maya@example.com")
    sign_in(client, "maya@example.com")
    client.post(f"/api/review/items/{iid}/open", headers=H)
    return client.post(f"/api/review/items/{iid}/answer", json={"answer": "Somewhat", "why": "they advise"}, headers=H).get_json()


def test_runner_answers_with_claude_when_it_is_checking_in(client, live_claude):
    runner = client.application.test_client()
    assert runner.get("/api/review/runner/next", headers=RUNNER).status_code == 204  # checks in: nothing yet
    a = _disagree(client)
    assert a["offline"] is False and not live_claude  # left for the Mac, not Qwen
    work = runner.get("/api/review/runner/next", headers=RUNNER).get_json()
    assert work["model"] == "claude-opus-5-5" and work["effort"] == "high"
    assert "Reviewer's answer: Somewhat" in work["prompt"] and work["schema"]["required"] == ["message", "rule_line", "quote"]
    raw = json.dumps({"message": "I'd answer No. Asking for recommendations is consultation from outside.", "rule_line": "No", "quote": 1})
    assert runner.post(f"/api/review/runner/jobs/{work['jobId']}", json={"raw": raw}, headers=RUNNER).status_code == 200
    got = client.get(f"/api/review/answers/{a['id']}").get_json()
    assert got["exchange"][-1]["who"] == "model" and got["exchange"][-1]["text"].startswith("I'd answer No.")
    from review.db import connect

    with connect() as conn:
        stored = json.loads(conn.execute("SELECT exchange FROM answers WHERE id = ?", (a["id"],)).fetchone()[0])
    assert stored[-1]["by"] == "claude-opus-5-5"
    assert runner.post(f"/api/review/runner/jobs/{work['jobId']}", json={"raw": raw}, headers=RUNNER).status_code == 409  # once only
    assert not live_claude


def test_claude_failure_falls_back_to_qwen(client, live_claude):
    from review import model

    runner = client.application.test_client()
    runner.get("/api/review/runner/next", headers=RUNNER)
    a = _disagree(client)
    work = runner.get("/api/review/runner/next", headers=RUNNER).get_json()
    runner.post(f"/api/review/runner/jobs/{work['jobId']}", json={"error": "exit 1: OAuth session expired"}, headers=RUNNER)
    assert runner.get("/api/review/runner/next", headers=RUNNER).status_code == 204  # not handed back to Claude
    assert model.run_next() is True and len(live_claude) == 1
    got = client.get(f"/api/review/answers/{a['id']}").get_json()
    assert got["exchange"][-1]["text"].endswith("(Qwen)")


def test_qwen_answers_straight_away_when_the_mac_is_away(client, live_claude):
    a = _disagree(client)  # the runner never checked in
    assert len(live_claude) == 1
    assert client.get(f"/api/review/answers/{a['id']}").get_json()["exchange"][-1]["text"].endswith("(Qwen)")


def test_fallback_waits_while_qwen_runs_the_overnight_check(client, live_claude, monkeypatch):
    from review import model

    monkeypatch.setattr(model, "maintenance_reason", lambda: "Gemma eval")
    a = _disagree(client)  # Mac away, Qwen busy
    assert a["offline"] is True and a["offlinePlanned"] is True and not live_claude
    assert client.post(f"/api/review/answers/{a['id']}/pending", headers=H).get_json()["status"] == "pending"


def test_runner_endpoints_need_the_token_and_claude_primary(client, live_claude, monkeypatch):
    assert client.get("/api/review/runner/next", headers={"Authorization": "Bearer wrong"}).status_code == 404
    assert client.get("/api/review/runner/next").status_code == 404
    monkeypatch.setenv("REVIEW_MODEL_PRIMARY", "qwen")
    a = _disagree(client)
    assert client.get("/api/review/runner/next", headers=RUNNER).status_code == 204  # Qwen only
    assert len(live_claude) == 1 and a["offline"] is False


def test_session_cookies_skip_secure_on_plain_http_dev(client, monkeypatch):
    """Safari drops Secure cookies on http://localhost, so plain-http dev sends them without it."""
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "http://localhost:3000")
    make_person("maya@example.com")
    r = sign_in(client, "maya@example.com")
    cookies = r.headers.getlist("Set-Cookie")
    at = next(c for c in cookies if c.startswith("uic_review_at="))
    assert "HttpOnly" in at and "SameSite=Strict" in at and "Secure" not in at
