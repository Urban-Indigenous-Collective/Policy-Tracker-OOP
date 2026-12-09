"""Shared pytest fixtures."""

from __future__ import annotations

import os
import tempfile

import pytest

# Review panel: importing app.py registers the review blueprint, which opens its SQLite
# database. Point it at a throwaway file and keep the model, Airtable and mail local, before
# app.py's load_dotenv() can fill these from the developer's .env.
_REVIEW_TMP = tempfile.mkdtemp(prefix="review-test-")
os.environ["REVIEW_DB_PATH"] = os.path.join(_REVIEW_TMP, "review.db")
os.environ["REVIEW_MODEL"] = "stub"
os.environ["REVIEW_MODEL_SYNC"] = "1"
os.environ["REVIEW_WAVE_SOURCE"] = "fixture"
os.environ["REVIEW_AIRTABLE_ANSWERS"] = "off"
os.environ["REVIEW_DEV_OUTBOX"] = ""
os.environ["REVIEW_MAIL_PROVIDER"] = ""
os.environ["REVIEW_OWNER_EMAIL"] = "owner@urbanindigenouscollective.org"
os.environ["REVIEW_JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["REVIEW_GOOGLE_CLIENT_ID"] = ""
os.environ["REVIEW_GOOGLE_CLIENT_SECRET"] = ""
os.environ["REVIEW_PUBLIC_ORIGIN"] = "http://localhost:3000"


@pytest.fixture(autouse=True)
def isolated_discovery_data_path(tmp_path, monkeypatch):
    """Never write pending_slack_report.json or discovery.db into repo data/ or prod mounts."""
    monkeypatch.setenv("DISCOVERY_DB_PATH", str(tmp_path / "discovery.db"))
    monkeypatch.setenv("DISCOVERY_PROGRESS_PATH", str(tmp_path / "discovery_progress.json"))


@pytest.fixture(autouse=True)
def no_real_slack_or_mail(monkeypatch):
    """Never post to real Slack or send real mail from tests.

    ``app.py`` calls ``load_dotenv()`` at import time, which fills unset variables
    from the local ``.env`` (production webhooks, Gmail provider). Setting the
    variables to empty strings blocks that: python-dotenv does not override keys
    that already exist in the environment, even when they are empty.
    """
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")
    monkeypatch.setenv("SLACK_SUBSCRIBERS_WEBHOOK_URL", "")
    monkeypatch.setenv("STATE_SUBSCRIBE_MAIL_PROVIDER", "log")


@pytest.fixture(autouse=True)
def no_real_doj_api(monkeypatch):
    """Never call DOJ's press-release API from tests. This replaces ``requests.get`` for the
    whole test (the module is shared), so no test reaches the network through it; a test that
    needs a response patches it or passes a fake session."""
    import requests

    import doj_press_api

    def _blocked(*args, **kwargs):
        raise requests.ConnectionError("DOJ API blocked in tests")

    monkeypatch.setattr(doj_press_api.requests, "get", _blocked)
