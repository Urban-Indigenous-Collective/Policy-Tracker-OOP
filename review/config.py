"""Settings for the review panel, all from the environment (secrets live only in ``.env``)."""

from __future__ import annotations

import os
from pathlib import Path

UIC_WORKSPACE_DOMAIN = "urbanindigenouscollective.org"
DEFAULT_PUBLIC_ORIGIN = "https://policy.urbanindigenouscollective.org"

INVITE_TTL_SECONDS = 7 * 24 * 3600
RESET_TTL_SECONDS = 3600
ACCESS_TOKEN_TTL_SECONDS = 15 * 60
LOCK_IDLE_SECONDS = 10 * 60
MIN_PASSWORD_LENGTH = 12


def _int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _flag(name: str, default: str = "false") -> bool:
    return (os.getenv(name, default) or "").strip().lower() in ("1", "true", "yes", "on")


def db_path() -> Path:
    return Path(os.getenv("REVIEW_DB_PATH", "data/review.db"))


def public_origin() -> str:
    """Where reviewers open the site; used for links in emails and the Google redirect."""
    return (
        os.getenv("REVIEW_PUBLIC_ORIGIN")
        or os.getenv("NEXT_PUBLIC_SITE_URL")
        or os.getenv("PUBLIC_SITE_URL")
        or DEFAULT_PUBLIC_ORIGIN
    ).rstrip("/")


def owner_email() -> str:
    return (os.getenv("REVIEW_OWNER_EMAIL") or "").strip().lower()


def co_owner_emails() -> frozenset[str]:
    """REVIEW_CO_OWNER_EMAILS (comma-separated): owner powers (invite admins, appoint rule
    managers, decide rule changes) without the owner's rule-change emails. They get those only
    if someone also makes them a rule manager."""
    raw = os.getenv("REVIEW_CO_OWNER_EMAILS") or ""
    return frozenset(e.strip().lower() for e in raw.replace(";", ",").split(",") if e.strip())


def is_owner_email(email: str) -> bool:
    e = (email or "").strip().lower()
    return bool(e) and (e == owner_email() or e in co_owner_emails())


def jwt_secret() -> str:
    secret = (os.getenv("REVIEW_JWT_SECRET") or "").strip()
    if len(secret) < 32:
        raise RuntimeError("REVIEW_JWT_SECRET must be set to at least 32 characters")
    return secret


def google_client_id() -> str:
    return (os.getenv("REVIEW_GOOGLE_CLIENT_ID") or "").strip()


def google_client_secret() -> str:
    return (os.getenv("REVIEW_GOOGLE_CLIENT_SECRET") or "").strip()


def google_redirect_uri() -> str:
    return f"{public_origin()}/api/review/auth/google/callback"


def cookie_secure() -> bool:
    # Browsers accept Secure cookies on http://localhost, so this stays on in dev too.
    return _flag("REVIEW_COOKIE_SECURE", "true")


def session_days() -> int:
    """Sliding lifetime of a refresh session."""
    return _int("REVIEW_SESSION_DAYS", 7)


def uic_session_hours() -> int:
    """UIC Workspace sign-ins must come back through Google this often, so an account UIC
    turns off loses access within this window."""
    return _int("REVIEW_UIC_SESSION_HOURS", 24)


def sign_in_rate_limit() -> tuple[int, int]:
    return _int("REVIEW_SIGNIN_RATE_MAX", 8), _int("REVIEW_SIGNIN_RATE_WINDOW_SECONDS", 900, 30)


def reset_rate_limit() -> tuple[int, int]:
    return _int("REVIEW_RESET_RATE_MAX", 3), _int("REVIEW_RESET_RATE_WINDOW_SECONDS", 3600, 30)


def wave_source() -> str:
    """``airtable`` (Pending rows with open flags) or ``fixture`` (dev and tests)."""
    return (os.getenv("REVIEW_WAVE_SOURCE") or "airtable").strip().lower()


def model_mode() -> str:
    """``live`` calls UIC's AI model; ``stub`` answers locally (dev and tests)."""
    return (os.getenv("REVIEW_MODEL") or "live").strip().lower()


def model_sync() -> bool:
    """Run model jobs inline instead of on the worker thread (tests)."""
    return _flag("REVIEW_MODEL_SYNC")


def stub_delay_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("REVIEW_MODEL_STUB_DELAY", "1.5")))
    except ValueError:
        return 1.5


def model_timeout_seconds() -> int:
    return _int("REVIEW_MODEL_TIMEOUT_SECONDS", 180)


def airtable_answers_enabled() -> bool:
    return _flag("REVIEW_AIRTABLE_ANSWERS", "off")


def airtable_answers_table() -> str:
    return (os.getenv("REVIEW_AIRTABLE_ANSWERS_TABLE") or "Review Answers").strip()


def mail_override() -> str:
    """``log`` keeps review emails local (logged, plus the dev outbox) even when the shared
    subscription mail settings send through Gmail. ``shared`` always hands them to
    ``subscriptions.mail.send_email``. Empty: follow the shared provider."""
    return (os.getenv("REVIEW_MAIL_PROVIDER") or "").strip().lower()


def dev_outbox_dir() -> Path | None:
    """With the ``log`` mail provider, review emails are also written here as HTML files so
    links can be opened locally without printing them to the log."""
    raw = (os.getenv("REVIEW_DEV_OUTBOX") or "").strip()
    return Path(raw) if raw else None


def backup_keep() -> int:
    return _int("REVIEW_DB_BACKUP_KEEP", 14)
