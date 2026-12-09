"""Shared pytest fixtures."""

from __future__ import annotations

import pytest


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
