"""An Airtable request that never gets a reply must fail instead of hanging forever."""

from __future__ import annotations

import socket
import threading

import pytest
import requests

from airtable_client import AirtableClient, PacedApi, airtable_retry_strategy


@pytest.fixture
def silent_server():
    """Accepts connections, reads nothing, never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    accepted: list[socket.socket] = []

    def accept():
        while True:
            try:
                accepted.append(server.accept()[0])
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}", accepted
    server.close()
    for conn in accepted:
        conn.close()


def _call(method, url, *, total):
    api = PacedApi(
        "key", timeout=(1, 0.3), endpoint_url=url,
        retry_strategy=airtable_retry_strategy(total),
    )
    outcome: list[BaseException] = []

    def go():
        try:
            api.request(method, f"{url}/v0/app/table")
        except BaseException as exc:  # noqa: BLE001
            outcome.append(exc)

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(10)
    assert not thread.is_alive(), f"{method} is still waiting on a server that never replies"
    return outcome[0]


def test_silent_server_times_out(silent_server, monkeypatch):
    monkeypatch.setenv("AIRTABLE_PACE_ENABLED", "false")
    url, accepted = silent_server
    exc = _call("GET", url, total=1)
    assert isinstance(exc, requests.exceptions.RequestException)
    assert len(accepted) == 2  # a read is retried


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_timed_out_write_is_not_sent_twice(silent_server, monkeypatch, method):
    monkeypatch.setenv("AIRTABLE_PACE_ENABLED", "false")
    url, accepted = silent_server
    _call(method, url, total=3)
    assert len(accepted) == 1


def test_client_applies_the_default_time_limit(monkeypatch):
    monkeypatch.setenv("AIRTABLE_API_KEY", "key")
    monkeypatch.setenv("AIRTABLE_BASE_ID", "app123")
    monkeypatch.setenv("AIRTABLE_PACE_ENABLED", "false")
    client = AirtableClient()
    seen = {}

    def fake_send(prepared, **kwargs):
        seen.update(kwargs)
        raise requests.exceptions.ConnectionError("stop here")

    monkeypatch.setattr(client.api.session, "send", fake_send)
    with pytest.raises(requests.exceptions.ConnectionError):
        client.api.request("GET", "https://api.airtable.com/v0/meta/whoami")
    assert seen["timeout"] == (10, 60)
