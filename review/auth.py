"""People, passwords, invite and reset tokens, sessions and rate limits.

- Passwords: argon2id, at least 12 characters.
- Invite links: single use, 7 days. Reset links: single use, 1 hour. Only a SHA-256 hash
  of each token is stored.
- Session: a 15-minute JWT in an httpOnly cookie, plus a refresh cookie. Each refresh
  re-checks the person (still listed, end date not passed, roles) before a new JWT is made.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from review import config
from review.db import connect, iso, parse_iso, row, transaction, utc_now

_hasher = PasswordHasher()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
JWT_ALG = "HS256"
JWT_AUDIENCE = "mmip-review"


class AuthError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Person:
    id: int
    email: str
    name: str
    role: str
    rule_manager: bool
    is_uic: bool
    is_owner: bool
    status: str
    access_ends: str | None
    water_on: bool | None
    signs_in_with: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin" or self.is_owner

    @property
    def is_rule_manager(self) -> bool:
        return self.rule_manager or self.is_owner

    @property
    def short_name(self) -> str:
        return short_name(self.name, self.email)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "shortName": self.short_name,
            "role": "owner" if self.is_owner else self.role,
            "isAdmin": self.is_admin,
            "isRuleManager": self.is_rule_manager,
            "isOwner": self.is_owner,
            "isUic": self.is_uic,
            "accessEnds": self.access_ends,
            "waterOn": self.water_on,
        }


def normalize_email(raw: str | None) -> str:
    return (raw or "").strip().lower()


def is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email)) and len(email) <= 254


def short_name(name: str, email: str = "") -> str:
    """'Maya Rivera' -> 'Maya R.'; no name -> the part of the email before the @."""
    parts = (name or "").split()
    if len(parts) >= 2:
        return f"{parts[0]} {parts[-1][0].upper()}."
    if parts:
        return parts[0]
    return (email or "").split("@", 1)[0]


def initials(name: str, email: str = "") -> str:
    parts = (name or "").split()
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if parts:
        return parts[0][:2].upper()
    return (email or "?")[:2].upper()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    check_password_rules(password)
    return _hasher.hash(password)


def check_password_rules(password: str) -> None:
    if len(password or "") < config.MIN_PASSWORD_LENGTH:
        raise AuthError("weak_password", f"Use at least {config.MIN_PASSWORD_LENGTH} characters.")
    if len(password) > 1024:
        raise AuthError("weak_password", "That password is too long.")


def verify_password(stored: str | None, password: str) -> bool:
    if not stored:
        # Spend the same effort as a real check so timing doesn't reveal who has a password.
        try:
            _hasher.verify(_DUMMY_HASH, password or "")
        except (VerificationError, InvalidHashError):
            pass
        return False
    try:
        return _hasher.verify(stored, password or "")
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


_DUMMY_HASH = _hasher.hash("not-a-real-password-placeholder")


# --- people ---------------------------------------------------------------------------


def person_from_row(r: dict[str, Any]) -> Person:
    water = r.get("water_on")
    return Person(
        id=int(r["id"]),
        email=r["email"],
        name=r.get("name") or "",
        role=r.get("role") or "reviewer",
        rule_manager=bool(r.get("rule_manager")),
        is_uic=bool(r.get("is_uic")),
        is_owner=config.is_owner_email(r["email"]),
        status=r.get("status") or "invited",
        access_ends=r.get("access_ends"),
        water_on=None if water is None else bool(water),
        signs_in_with=r.get("signs_in_with") or "",
    )


def get_person(person_id: int, conn: sqlite3.Connection | None = None) -> Person | None:
    if conn is None:
        with connect() as c:
            return get_person(person_id, c)
    r = row(conn, "SELECT * FROM people WHERE id = ?", (person_id,))
    return person_from_row(r) if r else None


def get_person_by_email(email: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    if conn is None:
        with connect() as c:
            return get_person_by_email(email, c)
    return row(conn, "SELECT * FROM people WHERE email = ?", (normalize_email(email),))


def access_expired(access_ends: str | None, today: date | None = None) -> bool:
    """End date is the last day access works (inclusive)."""
    if not access_ends:
        return False
    try:
        end = date.fromisoformat(access_ends[:10])
    except ValueError:
        return False
    return (today or datetime.now(timezone.utc).date()) > end


def can_sign_in(r: dict[str, Any] | None) -> bool:
    if not r:
        return False
    if r.get("status") == "ended":
        return False
    return not access_expired(r.get("access_ends"))


def ensure_owner(conn: sqlite3.Connection) -> None:
    """The owner (REVIEW_OWNER_EMAIL) is always listed, an admin and a rule manager. Co-owners
    (REVIEW_CO_OWNER_EMAILS) are always listed and admins; their rule-manager flag, which is what
    sends rule-change emails, is left as it is."""
    for co in sorted(config.co_owner_emails() - {config.owner_email()}):
        existing = row(conn, "SELECT * FROM people WHERE email = ?", (co,))
        if existing is None:
            conn.execute(
                "INSERT INTO people(email, role, rule_manager, is_uic, status, created_at) VALUES (?, 'admin', 0, ?, 'invited', ?)",
                (co, 1 if co.endswith("@" + config.UIC_WORKSPACE_DOMAIN) else 0, iso()),
            )
        elif existing["role"] != "admin" or existing["status"] == "ended":
            conn.execute(
                "UPDATE people SET role = 'admin', status = CASE WHEN status = 'ended' THEN 'active' ELSE status END, ended_at = NULL WHERE id = ?",
                (existing["id"],),
            )
    owner = config.owner_email()
    if not owner:
        return
    existing = row(conn, "SELECT * FROM people WHERE email = ?", (owner,))
    if existing is None:
        conn.execute(
            "INSERT INTO people(email, role, rule_manager, is_uic, status, created_at) "
            "VALUES (?, 'admin', 1, ?, 'invited', ?)",
            (owner, 1 if owner.endswith("@" + config.UIC_WORKSPACE_DOMAIN) else 0, iso()),
        )
    elif existing["role"] != "admin" or not existing["rule_manager"] or existing["status"] == "ended":
        conn.execute(
            "UPDATE people SET role = 'admin', rule_manager = 1, "
            "status = CASE WHEN status = 'ended' THEN 'active' ELSE status END, ended_at = NULL "
            "WHERE id = ?",
            (existing["id"],),
        )


def touch_active(conn: sqlite3.Connection, person_id: int) -> None:
    conn.execute("UPDATE people SET last_active_at = ? WHERE id = ?", (iso(), person_id))


# --- tokens ---------------------------------------------------------------------------


def issue_token(conn: sqlite3.Connection, person_id: int, kind: str) -> str:
    """Return a fresh single-use token; earlier unused tokens of the same kind stop working."""
    ttl = config.INVITE_TTL_SECONDS if kind == "invite" else config.RESET_TTL_SECONDS
    now = utc_now()
    conn.execute(
        "UPDATE tokens SET used_at = ? WHERE person_id = ? AND kind = ? AND used_at IS NULL",
        (iso(now), person_id, kind),
    )
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO tokens(person_id, kind, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (person_id, kind, hash_token(token), iso(now), iso(now + timedelta(seconds=ttl))),
    )
    return token


def look_up_token(conn: sqlite3.Connection, token: str) -> tuple[str, dict[str, Any] | None]:
    """('ok' | 'expired' | 'used' | 'invalid', token row joined with its person)."""
    if not token or len(token) > 256:
        return "invalid", None
    found = row(
        conn,
        "SELECT t.id AS token_id, t.kind, t.expires_at, t.used_at, t.created_at AS token_created_at, "
        "p.* FROM tokens t JOIN people p ON p.id = t.person_id WHERE t.token_hash = ?",
        (hash_token(token),),
    )
    if not found:
        return "invalid", None
    if found["used_at"]:
        return "used", found
    expires = parse_iso(found["expires_at"])
    if expires is None or expires < utc_now():
        return "expired", found
    return "ok", found


def use_token_and_set_password(token: str, password: str, name: str = "") -> Person:
    pw_hash = hash_password(password)
    with transaction() as conn:
        state, found = look_up_token(conn, token)
        if state != "ok" or found is None:
            raise AuthError(f"token_{state}", "This link no longer works.", 410 if state != "invalid" else 400)
        if not can_sign_in(found):
            raise AuthError("access_ended", "Your access has ended.", 403)
        now = iso()
        conn.execute("UPDATE tokens SET used_at = ? WHERE id = ?", (now, found["token_id"]))
        # Using any link proves the address, so it also retires the other open links.
        conn.execute(
            "UPDATE tokens SET used_at = ? WHERE person_id = ? AND used_at IS NULL", (now, found["id"])
        )
        conn.execute(
            "UPDATE people SET password_hash = ?, status = 'active', "
            "signs_in_with = CASE WHEN signs_in_with = '' THEN 'password' ELSE signs_in_with END, "
            "name = CASE WHEN name = '' THEN ? ELSE name END WHERE id = ?",
            (pw_hash, (name or "").strip()[:120], found["id"]),
        )
        # A new password ends every other session for this person.
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE person_id = ? AND revoked_at IS NULL",
            (now, found["id"]),
        )
        person = get_person(found["id"], conn)
    assert person is not None
    return person


# --- rate limits ----------------------------------------------------------------------


def rate_limited(key: str, max_events: int, window_seconds: int) -> bool:
    """Record one event for ``key``; True when the window already had ``max_events``."""
    now = time.time()
    with transaction() as conn:
        conn.execute("DELETE FROM rate_events WHERE at < ?", (now - 24 * 3600,))
        count = conn.execute(
            "SELECT COUNT(*) FROM rate_events WHERE key = ? AND at >= ?", (key, now - window_seconds)
        ).fetchone()[0]
        if count >= max_events:
            return True
        conn.execute("INSERT INTO rate_events(key, at) VALUES (?, ?)", (key, now))
    return False


# --- sessions -------------------------------------------------------------------------


@dataclass(frozen=True)
class IssuedSession:
    access_token: str
    refresh_token: str
    session_id: str
    refresh_max_age: int


def _session_lifetimes(via: str) -> tuple[timedelta, timedelta]:
    if via == "google_uic":
        hours = config.uic_session_hours()
        return timedelta(hours=hours), timedelta(hours=hours)
    days = config.session_days()
    return timedelta(days=days), timedelta(days=max(days, 30))


def make_access_token(person: Person, session_id: str) -> str:
    now = int(time.time())
    claims = {
        "sub": str(person.id),
        "sid": session_id,
        "aud": JWT_AUDIENCE,
        "iat": now,
        "exp": now + config.ACCESS_TOKEN_TTL_SECONDS,
        "role": "owner" if person.is_owner else person.role,
        "rm": person.is_rule_manager,
    }
    return jwt.encode(claims, config.jwt_secret(), algorithm=JWT_ALG)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, config.jwt_secret(), algorithms=[JWT_ALG], audience=JWT_AUDIENCE)
    except jwt.PyJWTError:
        return None


def start_session(person: Person, via: str) -> IssuedSession:
    sliding, absolute = _session_lifetimes(via)
    now = utc_now()
    session_id = secrets.token_urlsafe(18)
    refresh = secrets.token_urlsafe(32)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO sessions(id, person_id, refresh_hash, via, created_at, last_seen_at, "
            "expires_at, absolute_expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, person.id, hash_token(refresh), via, iso(now), iso(now), iso(now + sliding), iso(now + absolute)),
        )
        touch_active(conn, person.id)
    return IssuedSession(make_access_token(person, session_id), refresh, session_id, int(sliding.total_seconds()))


def refresh_session(refresh_token: str) -> tuple[Person, IssuedSession] | None:
    """Re-check access and rotate the refresh token. None when the session can't continue."""
    if not refresh_token:
        return None
    now = utc_now()
    with transaction() as conn:
        s = row(conn, "SELECT * FROM sessions WHERE refresh_hash = ?", (hash_token(refresh_token),))
        if not s or s["revoked_at"]:
            return None
        expires, absolute = parse_iso(s["expires_at"]), parse_iso(s["absolute_expires_at"])
        if not expires or not absolute or expires < now or absolute < now:
            conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ?", (iso(now), s["id"]))
            return None
        r = row(conn, "SELECT * FROM people WHERE id = ?", (s["person_id"],))
        if not can_sign_in(r) or r["status"] != "active":
            conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ?", (iso(now), s["id"]))
            return None
        person = person_from_row(r)
        sliding, _ = _session_lifetimes(s["via"])
        new_expires = min(now + sliding, absolute)
        new_refresh = secrets.token_urlsafe(32)
        conn.execute(
            "UPDATE sessions SET refresh_hash = ?, last_seen_at = ?, expires_at = ? WHERE id = ?",
            (hash_token(new_refresh), iso(now), iso(new_expires), s["id"]),
        )
        touch_active(conn, person.id)
    max_age = max(60, int((new_expires - now).total_seconds()))
    return person, IssuedSession(make_access_token(person, s["id"]), new_refresh, s["id"], max_age)


def session_is_live(session_id: str) -> bool:
    with connect() as conn:
        s = row(conn, "SELECT revoked_at, absolute_expires_at FROM sessions WHERE id = ?", (session_id,))
    if not s or s["revoked_at"]:
        return False
    absolute = parse_iso(s["absolute_expires_at"])
    return bool(absolute and absolute > utc_now())


def end_session(session_id: str) -> None:
    with transaction() as conn:
        conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (iso(), session_id))


def revoke_person_sessions(conn: sqlite3.Connection, person_id: int) -> None:
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE person_id = ? AND revoked_at IS NULL", (iso(), person_id)
    )


# --- sign-in paths --------------------------------------------------------------------


def sign_in_with_password(email: str, password: str) -> Person:
    email = normalize_email(email)
    with connect() as conn:
        r = get_person_by_email(email, conn)
    stored = r.get("password_hash") if r else None
    ok = verify_password(stored, password)
    if not ok or not r or r["status"] != "active" or not can_sign_in(r):
        raise AuthError("bad_credentials", "That email and password don't match.", 401)
    if _hasher.check_needs_rehash(stored):
        with transaction() as conn:
            conn.execute("UPDATE people SET password_hash = ? WHERE id = ?", (_hasher.hash(password), r["id"]))
    return person_from_row(r)


def sign_in_with_google(*, sub: str, email: str, email_verified: bool, hd: str | None, name: str) -> tuple[Person, str]:
    """Return (person, session via). UIC Workspace accounts (``hd`` claim) are admins
    automatically; anyone else must be on the invite list."""
    email = normalize_email(email)
    if not sub or not email or not email_verified:
        raise AuthError("google_unverified", "Google didn't confirm this email address.", 403)
    is_uic = (hd or "").lower() == config.UIC_WORKSPACE_DOMAIN
    now = iso()
    with transaction() as conn:
        ensure_owner(conn)
        r = row(conn, "SELECT * FROM people WHERE google_sub = ?", (sub,)) or row(
            conn, "SELECT * FROM people WHERE email = ?", (email,)
        )
        if is_uic:
            if r is None:
                conn.execute(
                    "INSERT INTO people(email, name, role, is_uic, status, google_sub, signs_in_with, created_at) "
                    "VALUES (?, ?, 'admin', 1, 'active', ?, 'google_uic', ?)",
                    (email, name[:120], sub, now),
                )
            else:
                # A UIC Workspace account is an admin while UIC keeps it on, even if an
                # earlier invite ended (UIC turning the account off is how access ends).
                conn.execute(
                    "UPDATE people SET role = 'admin', is_uic = 1, status = 'active', ended_at = NULL, "
                    "access_ends = NULL, google_sub = ?, signs_in_with = 'google_uic', "
                    "name = CASE WHEN ? != '' THEN ? ELSE name END, email = ? WHERE id = ?",
                    (sub, name, name[:120], email, r["id"]),
                )
            via = "google_uic"
        else:
            if r is None or not can_sign_in(r):
                raise AuthError("not_invited", "This Google account isn't on the invite list.", 403)
            if r.get("google_sub") and r["google_sub"] != sub:
                raise AuthError("not_invited", "This Google account isn't on the invite list.", 403)
            conn.execute(
                "UPDATE people SET status = 'active', google_sub = ?, "
                "signs_in_with = CASE WHEN password_hash IS NULL THEN 'google' ELSE 'google+password' END, "
                "name = CASE WHEN name = '' THEN ? ELSE name END WHERE id = ?",
                (sub, name[:120], r["id"]),
            )
            # Signing in with Google proves the address; the invite link is no longer needed.
            conn.execute(
                "UPDATE tokens SET used_at = ? WHERE person_id = ? AND kind = 'invite' AND used_at IS NULL",
                (now, r["id"]),
            )
            via = "google"
        found = row(conn, "SELECT * FROM people WHERE google_sub = ?", (sub,))
    assert found is not None
    return person_from_row(found), via
