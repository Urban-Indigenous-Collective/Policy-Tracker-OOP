"""Morning release step: writes the scored analysis + Approved, skips edited or moved rows."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_release_batch  # noqa: E402


def _setup(tmp_path, current_fields):
    snap_fields = {"Review Status": "Pending Review", "Summary": "old text"}
    (tmp_path / "snapshot.json").write_text(json.dumps({"pending": [{"id": "recA", "fields": snap_fields}]}))
    report = tmp_path / "release-2026-12-01.json"
    report.write_text(json.dumps({"sha": "abc", "records": [
        {"record_id": "recA", "decision": "release", "state": "NM", "title": "A bill",
         "bill_data": {"Summary": "new scored text", "Gender Inclusive Language?": "No"}},
        {"record_id": "recB", "decision": "hold", "state": "NM", "title": "B", "bill_data": {}},
    ]}))
    client = MagicMock()
    client.pending_table_name = "Pending"
    client.get_base_schema.return_value = {"tables": [{"name": "Pending", "fields": [{"name": "Summary"}]}]}
    client.pending_table.get.return_value = {"fields": current_fields}
    return report, client


def _run(monkeypatch, report, client, *flags):
    monkeypatch.setattr("airtable_client.AirtableClient", lambda: client)
    monkeypatch.setattr(sys, "argv", ["x", "--report", str(report), *flags])
    return apply_release_batch.main()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "old text"})
    _run(monkeypatch, report, client)
    client.pending_table.update.assert_not_called()


def test_apply_writes_scored_fields_and_approved(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "old text"})
    _run(monkeypatch, report, client, "--apply")
    rid, fields = client.pending_table.update.call_args.args
    assert rid == "recA"
    assert fields["Summary"] == "new scored text"
    assert fields["Review Status"] == "Approved"
    assert "Analysis Provenance" not in fields  # column doesn't exist yet
    assert (tmp_path / "auto_released.jsonl").read_text().count("recA") == 1


def test_apply_skips_row_edited_since_snapshot(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "a reviewer changed this"})
    _run(monkeypatch, report, client, "--apply")
    client.pending_table.update.assert_not_called()
