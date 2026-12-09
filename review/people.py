"""People: invites, roles, rule managers, ending access."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from review import config, emails
from review.auth import (
    AuthError,
    Person,
    access_expired,
    ensure_owner,
    is_valid_email,
    issue_token,
    normalize_email,
    person_from_row,
    revoke_person_sessions,
    short_name,
)
from review.db import connect, iso, parse_iso, row, rows, transaction

logger = logging.getLogger(__name__)


def _require_admin(me: Person) -> None:
    if not me.is_admin:
        raise AuthError("forbidden", "Only admins can manage people.", 403)


def _signs_in_label(r: dict[str, Any]) -> str:
    via = r.get("signs_in_with") or ""
    if r["status"] == "invited":
        return "Not signed in yet"
    if via == "google_uic" or r.get("is_uic"):
        return "Google · UIC"
    if via == "google":
        return "Google"
    if via == "google+password":
        return "Google, or email and password"
    return "Email and password"


def _pretty(d: str | None) -> str:
    if not d:
        return ""
    try:
        x = date.fromisoformat(d[:10])
    except ValueError:
        return d
    return f"{x.strftime('%b')} {x.day}, {x.year}"


def _short(dt_raw: str | None) -> str:
    dt = parse_iso(dt_raw)
    return f"{dt.strftime('%b')} {dt.day}" if dt else ""


def listing(me: Person) -> dict[str, Any]:
    _require_admin(me)
    with transaction() as conn:
        ensure_owner(conn)
    with connect() as conn:
        people = rows(conn, "SELECT * FROM people WHERE status != 'ended' ORDER BY is_owner DESC, is_uic DESC, role, COALESCE(name, email)")
        invites = {
            r["person_id"]: r
            for r in rows(conn, "SELECT person_id, MAX(created_at) AS created_at, MAX(expires_at) AS expires_at FROM tokens WHERE kind = 'invite' GROUP BY person_id")
        }
    out = []
    for r in people:
        p = person_from_row(r)
        if access_expired(r.get("access_ends")):
            access = f"Ended {_pretty(r['access_ends'])}"
        elif p.is_owner:
            access = "Always"
        elif p.is_uic:
            access = "While their UIC account is on"
        elif r["status"] == "invited":
            inv = invites.get(p.id)
            access = f"Invited {_short(inv['created_at'])}" if inv else "Invited"
        else:
            access = f"Until {_pretty(r['access_ends'])}" if r.get("access_ends") else "No end date"
        inv = invites.get(p.id)
        link_note = ""
        if r["status"] == "invited" and inv:
            exp = parse_iso(inv["expires_at"])
            link_note = (f"Link expires {_short(inv['expires_at'])}" if exp and exp > parse_iso(iso()) else "Link expired")
        out.append(
            {
                "id": p.id,
                "name": r["name"] or "",
                "shortName": short_name(r["name"] or "", r["email"]),
                "email": r["email"],
                "signsInWith": _signs_in_label(r),
                "role": "owner" if p.is_owner else r["role"],
                "automatic": bool(p.is_uic and not p.is_owner),
                "ruleManager": bool(r["rule_manager"]),
                "status": r["status"],
                "access": access,
                "linkNote": link_note,
                "accessEnds": r.get("access_ends"),
                "lastActive": r.get("last_active_at"),
                "isMe": p.id == me.id,
            }
        )
    return {"people": out, "canAppointRuleManagers": me.is_owner, "canManageOwners": me.is_owner}


def invite(me: Person, *, email: str, name: str, role: str, access_ends: str | None) -> dict[str, Any]:
    _require_admin(me)
    email = normalize_email(email)
    if not is_valid_email(email):
        raise AuthError("bad_email", "Enter a full email address.")
    if role not in ("reviewer", "admin"):
        raise AuthError("bad_role", "Pick Reviewer or Admin.")
    if access_ends:
        try:
            if date.fromisoformat(access_ends) < date.today():
                raise AuthError("bad_date", "The end date has already passed.")
        except ValueError as exc:
            raise AuthError("bad_date", "Use a real date.") from exc
    if email.endswith("@" + config.UIC_WORKSPACE_DOMAIN):
        # Still invite them (they may prefer a password), but they're admins anyway via Google.
        role = "admin"
    with transaction() as conn:
        existing = row(conn, "SELECT * FROM people WHERE email = ?", (email,))
        if existing and existing["status"] == "active" and not access_expired(existing.get("access_ends")):
            raise AuthError("exists", "That person already has access.", 409)
        now = iso()
        if existing:
            conn.execute(
                "UPDATE people SET name = CASE WHEN ? != '' THEN ? ELSE name END, role = ?, status = 'invited', "
                "access_ends = ?, invited_by = ?, invited_at = ?, ended_at = NULL WHERE id = ?",
                (name.strip(), name.strip()[:120], role, access_ends or None, me.id, now, existing["id"]),
            )
            pid = existing["id"]
        else:
            cur = conn.execute(
                "INSERT INTO people(email, name, role, status, access_ends, invited_by, invited_at, created_at) "
                "VALUES (?, ?, ?, 'invited', ?, ?, ?, ?)",
                (email, name.strip()[:120], role, access_ends or None, me.id, now, now),
            )
            pid = int(cur.lastrowid)
        token = issue_token(conn, pid, "invite")
    emails.send_invite(email, token=token, inviter=short_name(me.name, me.email), name=name.strip(), access_ends=access_ends)
    return {"ok": True, "email": email}


def _target(conn, me: Person, person_id: int) -> dict[str, Any]:
    r = row(conn, "SELECT * FROM people WHERE id = ?", (person_id,))
    if not r:
        raise AuthError("not_found", "No such person.", 404)
    p = person_from_row(r)
    if p.is_owner and not me.is_owner:
        raise AuthError("owner", "Only an owner admin can change an owner admin.", 403)
    return r


def _other_live_owners(conn, person_id: int) -> int:
    return int(row(conn, "SELECT COUNT(*) AS n FROM people WHERE is_owner = 1 AND status = 'active' AND id != ?", (person_id,))["n"])


def set_role(me: Person, person_id: int, role: str) -> None:
    _require_admin(me)
    if role not in ("reviewer", "admin"):
        raise AuthError("bad_role", "Pick Reviewer or Admin.")
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["is_uic"] and role != "admin":
            raise AuthError("automatic", "UIC accounts are admins automatically.", 403)
        if r["is_owner"] and role != "admin":
            raise AuthError("owner", "Remove them as owner admin first.", 409)
        conn.execute("UPDATE people SET role = ? WHERE id = ?", (role, person_id))


def set_rule_manager(me: Person, person_id: int, on: bool) -> None:
    if not me.is_owner:
        raise AuthError("forbidden", "Only an owner admin can make someone a rule manager.", 403)
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["status"] == "ended":
            raise AuthError("ended", "Their access has ended.", 409)
        conn.execute("UPDATE people SET rule_manager = ? WHERE id = ?", (1 if on else 0, person_id))


def set_owner(me: Person, person_id: int, on: bool) -> None:
    """Owner admins make or remove other owner admins (themselves too), never the last one."""
    if not me.is_owner:
        raise AuthError("forbidden", "Only an owner admin can change who's an owner admin.", 403)
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["status"] == "ended":
            raise AuthError("ended", "Their access has ended.", 409)
        if on:
            conn.execute("UPDATE people SET is_owner = 1, role = 'admin' WHERE id = ?", (person_id,))
        else:
            if r["is_owner"] and _other_live_owners(conn, person_id) == 0:
                raise AuthError("last_owner", "Make someone else an owner admin first, so the panel always has one.", 409)
            conn.execute("UPDATE people SET is_owner = 0 WHERE id = ?", (person_id,))


def end_access(me: Person, person_id: int) -> None:
    _require_admin(me)
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["id"] == me.id:
            raise AuthError("self", "You can't end your own access.", 403)
        if r["is_uic"]:
            raise AuthError("automatic", "UIC accounts end when UIC turns the Google account off.", 403)
        if r["is_owner"] and _other_live_owners(conn, person_id) == 0:
            raise AuthError("last_owner", "Make someone else an owner admin first, so the panel always has one.", 409)
        now = iso()
        conn.execute("UPDATE people SET status = 'ended', ended_at = ?, rule_manager = 0, is_owner = 0 WHERE id = ?", (now, person_id))
        conn.execute("UPDATE tokens SET used_at = ? WHERE person_id = ? AND used_at IS NULL", (now, person_id))
        conn.execute("DELETE FROM locks WHERE person_id = ?", (person_id,))
        revoke_person_sessions(conn, person_id)


def cancel_invite(me: Person, person_id: int) -> None:
    _require_admin(me)
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["status"] != "invited":
            raise AuthError("not_invited", "They've already signed in; end their access instead.", 409)
        now = iso()
        conn.execute("UPDATE tokens SET used_at = ? WHERE person_id = ? AND used_at IS NULL", (now, person_id))
        conn.execute("UPDATE people SET status = 'ended', ended_at = ? WHERE id = ?", (now, person_id))


def resend_invite(me: Person, person_id: int) -> None:
    _require_admin(me)
    with transaction() as conn:
        r = _target(conn, me, person_id)
        if r["status"] != "invited":
            raise AuthError("not_invited", "They've already signed in.", 409)
        token = issue_token(conn, person_id, "invite")
    emails.send_invite(r["email"], token=token, inviter=short_name(me.name, me.email), name=r["name"] or "", access_ends=r.get("access_ends"))
