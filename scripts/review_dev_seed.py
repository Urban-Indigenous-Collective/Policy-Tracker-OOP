#!/usr/bin/env python3
"""Create local dev accounts for the review panel (never run this against production).

Writes generated passwords to data/review_dev_accounts.txt (git-ignored, chmod 600) rather
than printing them. Refuses to run unless REVIEW_WAVE_SOURCE=fixture, so it can't touch a
database that serves real reviewers.

    python scripts/review_dev_seed.py
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from review import config  # noqa: E402
from review.auth import ensure_owner, hash_password  # noqa: E402
from review.db import iso, transaction  # noqa: E402

ACCOUNTS = [
    ("dev-reviewer@example.com", "Maya Rivera", "reviewer", 0),
    ("dev-admin@example.com", "Jordan Tso", "admin", 0),
    ("dev-rulemanager@example.com", "Rae Moon", "admin", 1),
]


def main() -> int:
    if config.wave_source() != "fixture":
        print("Refusing: set REVIEW_WAVE_SOURCE=fixture (dev only).")
        return 1
    out = Path("data/review_dev_accounts.txt")
    lines = []
    with transaction() as conn:
        ensure_owner(conn)
        for email, name, role, rm in ACCOUNTS:
            password = secrets.token_urlsafe(12)
            conn.execute(
                "INSERT INTO people(email, name, role, rule_manager, status, password_hash, signs_in_with, created_at) "
                "VALUES (?, ?, ?, ?, 'active', ?, 'password', ?) "
                "ON CONFLICT(email) DO UPDATE SET name = excluded.name, role = excluded.role, rule_manager = excluded.rule_manager, "
                "status = 'active', password_hash = excluded.password_hash",
                (email, name, role, rm, hash_password(password), iso()),
            )
            lines.append(f"{email}\t{password}\t{role}{' + rule manager' if rm else ''}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    os.chmod(out, 0o600)
    print(f"Seeded {len(ACCOUNTS)} dev accounts in {config.db_path()}; passwords are in {out}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
