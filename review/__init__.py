"""Signed-in review panel: invited reviewers settle flagged fields, wave by wave.

Flask blueprint at ``/api/review/*``. Answers go to Airtable; people, sessions, locks,
rule-change proposals and pending pushback live in a local SQLite database next to Flask
(``REVIEW_DB_PATH``). See ``session_exports/2026-12-09/review-panel/SPEC.md`` (local).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from flask import Flask


def register_review_api(app: "Flask") -> None:
    from review.routes import register

    register(app)


__all__ = ["register_review_api"]
