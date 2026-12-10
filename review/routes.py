"""Flask blueprint for ``/api/review/*``."""

from __future__ import annotations

import functools
import hmac
import logging
from typing import Any, Callable

import jwt
from flask import Blueprint, Response, g, jsonify, make_response, redirect, request

from review import airtable_answers, config, details, flags, nightly, published, google_oauth, model, people, proposals, service
from review import auth as A
from review import emails
from review.db import connect, init, transaction
from review.service import ReviewError

logger = logging.getLogger(__name__)
bp = Blueprint("review", __name__, url_prefix="/api/review")

ACCESS_COOKIE = "uic_review_at"
REFRESH_COOKIE = "uic_review_rt"
FLOW_COOKIE = "uic_review_oauth"
NOTICE_COOKIE = "uic_review_notice"
CSRF_HEADER = "X-Review-Request"


def register(app) -> None:
    app.register_blueprint(bp)
    init()
    with transaction() as conn:
        A.ensure_owner(conn)
        proposals.seed_history(conn)
    model.start_background()
    airtable_answers.start_background()


# --- helpers --------------------------------------------------------------------------


def _err(code: str, message: str, status: int) -> tuple[Response, int]:
    resp = jsonify({"error": code, "message": message})
    resp.headers["Cache-Control"] = "no-store"
    return resp, status


@bp.errorhandler(A.AuthError)
def _auth_error(exc: A.AuthError):
    return _err(exc.code, exc.message, exc.status)


@bp.errorhandler(ReviewError)
def _review_error(exc: ReviewError):
    return _err(exc.code, exc.message, exc.status)


@bp.after_request
def _no_store(resp: Response) -> Response:
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


def _client_ip() -> str:
    fwd = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return fwd or request.remote_addr or "?"


REVIEWER_HINT_COOKIE = "uic_reviewer"


def _set_session_cookies(resp: Response, issued: A.IssuedSession) -> None:
    secure = config.cookie_secure()
    resp.set_cookie(ACCESS_COOKIE, issued.access_token, max_age=config.ACCESS_TOKEN_TTL_SECONDS, httponly=True, secure=secure, samesite="Strict", path="/api/review")
    resp.set_cookie(REFRESH_COOKIE, issued.refresh_token, max_age=issued.refresh_max_age, httponly=True, secure=secure, samesite="Strict", path="/api/review")
    # A hint for the public site only (G5: a "Send back" link on bill pages). No secret in it;
    # every portal action still checks the session.
    resp.set_cookie(REVIEWER_HINT_COOKIE, "1", max_age=issued.refresh_max_age, httponly=False, secure=secure, samesite="Lax", path="/")


def _clear_session_cookies(resp: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        resp.delete_cookie(name, path="/api/review", secure=config.cookie_secure(), samesite="Strict")
    resp.delete_cookie(REVIEWER_HINT_COOKIE, path="/", secure=config.cookie_secure(), samesite="Lax")


def _body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _current_person() -> tuple[A.Person | None, A.IssuedSession | None]:
    """The signed-in person, refreshing the short JWT from the refresh cookie when needed."""
    token = request.cookies.get(ACCESS_COOKIE, "")
    claims = A.decode_access_token(token) if token else None
    if claims and A.session_is_live(claims.get("sid", "")):
        person = A.get_person(int(claims["sub"]))
        if person and person.status == "active" and not A.access_expired(person.access_ends):
            g.session_id = claims["sid"]
            return person, None
    refreshed = A.refresh_session(request.cookies.get(REFRESH_COOKIE, ""))
    if not refreshed:
        return None, None
    person, issued = refreshed
    g.session_id = issued.session_id
    return person, issued


def signed_in(*, admin: bool = False, rule_manager: bool = False) -> Callable:
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            if request.method not in ("GET", "HEAD") and request.headers.get(CSRF_HEADER) != "1":
                return _err("csrf", "Missing request header.", 403)
            person, issued = _current_person()
            if person is None:
                resp, status = _err("signed_out", "Please sign in.", 401)
                _clear_session_cookies(resp)
                return resp, status
            if admin and not person.is_admin:
                return _err("forbidden", "Only admins can do that.", 403)
            if rule_manager and not person.is_rule_manager:
                return _err("forbidden", "Only rule managers can see rule changes.", 403)
            g.me = person
            result = fn(*args, **kwargs)
            resp = make_response(result)
            if issued:
                _set_session_cookies(resp, issued)
            return resp

        return inner

    return wrap


def _public_post(fn: Callable) -> Callable:
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        if request.headers.get(CSRF_HEADER) != "1":
            return _err("csrf", "Missing request header.", 403)
        return fn(*args, **kwargs)

    return inner


# --- auth -----------------------------------------------------------------------------


@bp.get("/auth/config")
def auth_config():
    return jsonify({"google": google_oauth.configured()})


@bp.get("/auth/google/start")
def google_start():
    try:
        url, flow = google_oauth.begin(request.args.get("next"))
    except google_oauth.GoogleError:
        return redirect("/review/sign-in?notice=google_unavailable")
    resp = redirect(url)
    # Lax: the cookie has to come back on Google's top-level redirect to the callback.
    resp.set_cookie(FLOW_COOKIE, flow, max_age=google_oauth.FLOW_TTL_SECONDS, httponly=True, secure=config.cookie_secure(), samesite="Lax", path="/api/review/auth/google")
    return resp


def _notice_redirect(kind: str, email: str = "") -> Response:
    resp = redirect(f"{config.public_origin()}/review/sign-in?notice={kind}")
    if email:
        value = jwt.encode({"k": kind, "e": email, "aud": "mmip-review-notice"}, config.jwt_secret(), algorithm="HS256")
        resp.set_cookie(NOTICE_COOKIE, value, max_age=300, httponly=True, secure=config.cookie_secure(), samesite="Lax", path="/api/review/auth")
    resp.delete_cookie(FLOW_COOKIE, path="/api/review/auth/google")
    return resp


@bp.get("/auth/google/callback")
def google_callback():
    if request.args.get("error"):
        return _notice_redirect("google_cancelled")
    try:
        flow = google_oauth.read_flow(request.cookies.get(FLOW_COOKIE, ""))
        if not request.args.get("state") or request.args.get("state") != flow.get("st"):
            raise google_oauth.GoogleError("state mismatch")
        id_token = google_oauth.exchange_code(request.args.get("code", ""), flow["cv"])
        claims = google_oauth.verify_id_token(id_token, flow["nn"])
    except google_oauth.GoogleError as exc:
        logger.info("review: Google sign-in failed: %s", exc)
        return _notice_redirect("google_failed")
    email = A.normalize_email(claims.get("email"))
    if A.rate_limited(f"google:{_client_ip()}", *config.sign_in_rate_limit()):
        return _notice_redirect("slow_down")
    try:
        person, via = A.sign_in_with_google(
            sub=str(claims.get("sub") or ""),
            email=email,
            email_verified=bool(claims.get("email_verified")),
            hd=claims.get("hd"),
            name=str(claims.get("name") or ""),
        )
    except A.AuthError as exc:
        return _notice_redirect("not_invited" if exc.code == "not_invited" else "google_failed", email)
    issued = A.start_session(person, via)
    resp = redirect(f"{config.public_origin()}{google_oauth.safe_next(flow.get('nx'))}")
    _set_session_cookies(resp, issued)
    resp.delete_cookie(FLOW_COOKIE, path="/api/review/auth/google")
    return resp


@bp.get("/auth/notice")
def auth_notice():
    raw = request.cookies.get(NOTICE_COOKIE, "")
    data: dict[str, Any] = {}
    if raw:
        try:
            data = jwt.decode(raw, config.jwt_secret(), algorithms=["HS256"], audience="mmip-review-notice")
        except jwt.PyJWTError:
            data = {}
    resp = jsonify({"kind": data.get("k"), "email": data.get("e")})
    return resp


@bp.post("/auth/password")
@_public_post
def password_sign_in():
    body = _body()
    email = A.normalize_email(body.get("email"))
    limit = config.sign_in_rate_limit()
    if A.rate_limited(f"signin-ip:{_client_ip()}", limit[0] * 3, limit[1]) or A.rate_limited(f"signin:{email}", *limit):
        return _err("slow_down", "Too many tries. Wait a few minutes and try again.", 429)
    person = A.sign_in_with_password(email, str(body.get("password") or ""))
    issued = A.start_session(person, "password")
    resp = jsonify({"me": person.public()})
    _set_session_cookies(resp, issued)
    return resp


@bp.post("/auth/reset-request")
@_public_post
def reset_request():
    """Always the same answer, so it doesn't reveal who's on the list."""
    email = A.normalize_email(_body().get("email"))
    limited = A.rate_limited(f"reset-ip:{_client_ip()}", 10, 3600) or A.rate_limited(f"reset:{email}", *config.reset_rate_limit())
    if not limited and A.is_valid_email(email):
        with transaction() as conn:
            r = A.get_person_by_email(email, conn)
            token = A.issue_token(conn, r["id"], "reset") if r and r["status"] == "active" and A.can_sign_in(r) else None
        if token:
            try:
                emails.send_reset(email, token=token)
            except Exception:  # noqa: BLE001
                logger.exception("review: reset email failed")
    return jsonify({"ok": True})


@bp.get("/auth/token")
def token_info():
    token = request.args.get("token", "")
    with connect() as conn:
        state, found = A.look_up_token(conn, token)
        inviter = None
        if found and found.get("invited_by"):
            inv = A.get_person(found["invited_by"], conn)
            inviter = inv.short_name if inv else None
    if not found:
        return jsonify({"state": "invalid"})
    return jsonify(
        {
            "state": state,
            "kind": found["kind"],
            "email": found["email"],
            "name": found["name"] or "",
            "invitedBy": inviter,
            "accessEnds": found.get("access_ends"),
            "ended": not A.can_sign_in(found),
        }
    )


@bp.post("/auth/token")
@_public_post
def token_set_password():
    body = _body()
    if A.rate_limited(f"token-ip:{_client_ip()}", 20, 3600):
        return _err("slow_down", "Too many tries. Wait a while and try again.", 429)
    person = A.use_token_and_set_password(str(body.get("token") or ""), str(body.get("password") or ""), str(body.get("name") or ""))
    issued = A.start_session(person, "password")
    resp = jsonify({"me": person.public()})
    _set_session_cookies(resp, issued)
    return resp


@bp.post("/auth/sign-out")
def sign_out():
    token = request.cookies.get(ACCESS_COOKIE, "")
    claims = A.decode_access_token(token) if token else None
    if claims:
        A.end_session(claims.get("sid", ""))
    else:
        refreshed = A.refresh_session(request.cookies.get(REFRESH_COOKIE, ""))
        if refreshed:
            A.end_session(refreshed[1].session_id)
    resp = jsonify({"ok": True})
    _clear_session_cookies(resp)
    return resp


# --- me -------------------------------------------------------------------------------


# --- Claude runner on Austin's Mac (deploy/review-claude-runner/) ------------------------


def _runner_ok() -> bool:
    token = config.runner_token()
    sent = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    return bool(token) and hmac.compare_digest(sent.encode(), token.encode())


@bp.get("/runner/next")
def runner_next():
    """The runner checks in every few seconds; 204 when there's nothing for Claude."""
    if not _runner_ok():
        return _err("not_found", "Not found.", 404)
    work = model.claim_for_runner()
    if not work:
        return Response(status=204)
    return jsonify(work)


@bp.post("/runner/jobs/<int:job_id>")
def runner_result(job_id: int):
    if not _runner_ok():
        return _err("not_found", "Not found.", 404)
    body = _body()
    ok = model.complete_from_runner(job_id, body.get("raw"), body.get("error"))
    return (jsonify({"ok": True}), 200) if ok else _err("gone", "That job isn't waiting for this runner.", 409)


@bp.get("/me")
@signed_in()
def me():
    # primary: which model the panel is set to use (the model note and privacy wording follow it).
    return jsonify({"me": g.me.public(), "model": {**model.status(), "primary": config.model_primary()}})


@bp.post("/me/water")
@signed_in()
def me_water():
    on = _body().get("on")
    if not isinstance(on, bool):
        return _err("bad_value", "Send true or false.", 400)
    with transaction() as conn:
        conn.execute("UPDATE people SET water_on = ? WHERE id = ?", (1 if on else 0, g.me.id))
    return jsonify({"waterOn": on})


# --- waves ----------------------------------------------------------------------------


@bp.get("/waves")
@signed_in()
def waves_overview():
    return jsonify(service.overview(g.me))


@bp.get("/waves/<wave>")
@signed_in()
def wave(wave: str):
    skip = [s for s in (request.args.get("skip") or "").split(",") if s]
    return jsonify(service.wave_detail(g.me, wave, skip=skip, again=request.args.get("again") == "1"))


@bp.get("/waves/<wave>/summary")
@signed_in()
def wave_summary(wave: str):
    return jsonify(service.wave_summary(g.me, wave))


@bp.post("/items/<path:item_id>/open")
@signed_in()
def item_open(item_id: str):
    return jsonify(service.item_detail(g.me, item_id))


@bp.post("/items/<path:item_id>/heartbeat")
@signed_in()
def item_heartbeat(item_id: str):
    out = service.take_lock(item_id, g.me)
    out["setAside"] = flags.set_aside_view(item_id.split(":")[0], g.me)
    return jsonify(out)


@bp.post("/items/<path:item_id>/leave")
@signed_in()
def item_leave(item_id: str):
    service.release_lock(item_id, g.me)
    return jsonify({"ok": True})


@bp.post("/items/<path:item_id>/answer")
@signed_in()
def item_answer(item_id: str):
    body = _body()
    return jsonify(service.record_answer(g.me, item_id, str(body.get("answer") or ""), str(body.get("why") or "")))


@bp.get("/answers/<int:answer_id>")
@signed_in()
def answer_get(answer_id: int):
    return jsonify(service.get_answer(g.me, answer_id))


@bp.post("/answers/<int:answer_id>/reply")
@signed_in()
def answer_reply(answer_id: int):
    return jsonify(service.reply(g.me, answer_id, str(_body().get("text") or "")))


@bp.post("/answers/<int:answer_id>/retry")
@signed_in()
def answer_retry(answer_id: int):
    return jsonify(service.retry_pushback(g.me, answer_id))


@bp.post("/answers/<int:answer_id>/settle")
@signed_in()
def answer_settle(answer_id: int):
    return jsonify(service.settle(g.me, answer_id, str(_body().get("choice") or "")))


@bp.post("/answers/<int:answer_id>/pending")
@signed_in()
def answer_pending(answer_id: int):
    return jsonify(service.record_pending(g.me, answer_id))


@bp.post("/answers/<int:answer_id>/undo")
@signed_in()
def answer_undo(answer_id: int):
    out = service.undo(g.me, answer_id)
    airtable_answers.mark_changed(answer_id)
    return jsonify(out)


# --- details (G2) ----------------------------------------------------------------------


@bp.get("/items/<path:item_id>/details")
@signed_in()
def item_details(item_id: str):
    return jsonify(details.get(g.me, item_id))


@bp.post("/items/<path:item_id>/details")
@signed_in()
def item_details_save(item_id: str):
    return jsonify(details.save(g.me, item_id, _body()))


# --- nightly: needs a person (G3) ------------------------------------------------------


@bp.get("/nightly")
@signed_in()
def nightly_view():
    return jsonify(nightly.needs_person(g.me))


@bp.post("/nightly/<record_id>/recheck")
@signed_in()
def nightly_recheck(record_id: str):
    return jsonify(nightly.recheck(g.me, record_id, _body()))


@bp.post("/nightly/<record_id>/approve")
@signed_in()
def nightly_approve(record_id: str):
    return jsonify(nightly.approve(g.me, record_id, _body()))


@bp.post("/nightly/<record_id>/try-again")
@signed_in()
def nightly_try_again(record_id: str):
    return jsonify(nightly.try_again(g.me, record_id))


@bp.get("/published")
@signed_in()
def published_view():
    return jsonify(published.published(g.me))


@bp.post("/published/<key>/looks-right")
@signed_in()
def published_looks_right(key: str):
    return jsonify(published.mark_looked_right(g.me, key, bool(_body().get("on", True))))


@bp.get("/live/search")
@signed_in()
def live_search():
    return jsonify(published.search(g.me, request.args.get("q") or ""))


@bp.post("/live/<live_id>/send-back")
@signed_in()
def live_send_back(live_id: str):
    body = _body()
    return jsonify(published.send_back(g.me, live_id, str(body.get("note") or ""), key=str(body.get("key") or "")))


@bp.post("/live/<live_id>/send-back/undo")
@signed_in()
def live_send_back_undo(live_id: str):
    return jsonify(published.undo_send_back(g.me, live_id))


@bp.get("/nightly/bar")
@signed_in()
def nightly_bar():
    return jsonify(nightly.bar(g.me))


@bp.get("/nightly/holding")
@signed_in()
def nightly_holding():
    return jsonify(nightly.holding(g.me))


@bp.post("/nightly/<record_id>/review-now")
@signed_in()
def nightly_review_now(record_id: str):
    return jsonify(nightly.review_now(g.me, record_id))


@bp.post("/nightly/<record_id>/review-now/undo")
@signed_in()
def nightly_review_now_undo(record_id: str):
    return jsonify(nightly.undo_review_now(g.me, record_id))


@bp.post("/nightly/<record_id>/try-again/undo")
@signed_in()
def nightly_try_again_undo(record_id: str):
    return jsonify(nightly.undo_try_again(g.me, record_id))


# --- doesn't belong (G1) ---------------------------------------------------------------


@bp.post("/items/<path:item_id>/flag")
@signed_in()
def item_flag(item_id: str):
    body = _body()
    return jsonify(
        flags.flag(g.me, item_id, reason=str(body.get("reason") or ""), keep=str(body.get("keep") or ""), note=str(body.get("note") or ""))
    )


@bp.get("/flags")
@signed_in(rule_manager=True)
def flag_queue():
    return jsonify(flags.queue(g.me))


@bp.post("/flags/<int:fid>/decide")
@signed_in(rule_manager=True)
def flag_decide(fid: int):
    return jsonify(flags.decide(g.me, fid, str(_body().get("decision") or "")))


@bp.post("/flags/<int:fid>/undo")
@signed_in()
def flag_undo(fid: int):
    return jsonify(flags.undo(g.me, fid))


# --- rule changes ---------------------------------------------------------------------


@bp.post("/proposals")
@signed_in()
def proposal_create():
    body = _body()
    answer_id = body.get("answerId")
    return jsonify(
        proposals.create(
            g.me,
            item_id=str(body.get("itemId") or ""),
            line=str(body.get("line") or ""),
            text=str(body.get("text") or ""),
            why=str(body.get("why") or ""),
            answer_id=int(answer_id) if isinstance(answer_id, int) else None,
        )
    )


@bp.get("/proposals")
@signed_in(rule_manager=True)
def proposal_queue():
    return jsonify(proposals.queue())


@bp.post("/proposals/<int:pid>/decide")
@signed_in(rule_manager=True)
def proposal_decide(pid: int):
    body = _body()
    reopen = [int(x) for x in body.get("reopen") or [] if isinstance(x, int)]
    result = proposals.decide(
        g.me, pid, decision=str(body.get("decision") or ""), final_text=body.get("finalText"), note=str(body.get("note") or ""), reopen=reopen
    )
    for aid in result.get("reopened") or []:
        airtable_answers.mark_changed(aid)
    return jsonify(result)


@bp.post("/proposals/<int:pid>/undo")
@signed_in(rule_manager=True)
def proposal_undo(pid: int):
    return jsonify(proposals.undo(g.me, pid))


# --- people ---------------------------------------------------------------------------


@bp.get("/people")
@signed_in(admin=True)
def people_list():
    return jsonify(people.listing(g.me))


@bp.post("/people/invite")
@signed_in(admin=True)
def people_invite():
    body = _body()
    return jsonify(
        people.invite(
            g.me,
            email=str(body.get("email") or ""),
            name=str(body.get("name") or ""),
            role=str(body.get("role") or "reviewer"),
            access_ends=(str(body.get("accessEnds")) if body.get("accessEnds") else None),
        )
    )


@bp.post("/people/<int:pid>/role")
@signed_in(admin=True)
def people_role(pid: int):
    people.set_role(g.me, pid, str(_body().get("role") or ""))
    return jsonify({"ok": True})


@bp.post("/people/<int:pid>/rule-manager")
@signed_in(admin=True)
def people_rule_manager(pid: int):
    people.set_rule_manager(g.me, pid, bool(_body().get("on")))
    return jsonify({"ok": True})


@bp.post("/people/<int:pid>/owner")
@signed_in(admin=True)
def people_owner(pid: int):
    people.set_owner(g.me, pid, bool(_body().get("on")))
    return jsonify({"ok": True})


@bp.post("/people/<int:pid>/end")
@signed_in(admin=True)
def people_end(pid: int):
    people.end_access(g.me, pid)
    return jsonify({"ok": True})


@bp.post("/people/<int:pid>/cancel-invite")
@signed_in(admin=True)
def people_cancel(pid: int):
    people.cancel_invite(g.me, pid)
    return jsonify({"ok": True})


@bp.post("/people/<int:pid>/resend")
@signed_in(admin=True)
def people_resend(pid: int):
    people.resend_invite(g.me, pid)
    return jsonify({"ok": True})

