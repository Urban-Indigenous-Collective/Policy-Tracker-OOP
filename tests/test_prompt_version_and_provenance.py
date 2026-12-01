"""S3: PROMPT_VERSION must change when a prompt/schema string changes, not only when
someone remembers to bump the human label. S4: per-analysis provenance (commit SHA,
prompt hash, model id, context sources used).
"""

from __future__ import annotations

import hashlib
import json
from unittest.mock import MagicMock

import bill_analyzer
from bill_analyzer import PROMPT_VERSION, PROMPT_VERSION_LABEL, _compute_prompt_hash
from bill_processor import BillProcessor
from provenance import build_analysis_provenance, git_commit_sha


def test_prompt_version_is_label_plus_hash():
    assert PROMPT_VERSION.startswith(PROMPT_VERSION_LABEL + "-")
    assert PROMPT_VERSION == f"{PROMPT_VERSION_LABEL}-{_compute_prompt_hash()}"


def test_prompt_hash_changes_when_a_prompt_string_changes(monkeypatch):
    before = bill_analyzer._compute_prompt_hash()
    monkeypatch.setattr(bill_analyzer, "ANALYSIS_SYSTEM", bill_analyzer.ANALYSIS_SYSTEM + " ")
    after = bill_analyzer._compute_prompt_hash()
    assert before != after


def test_prompt_hash_changes_when_schema_changes(monkeypatch):
    before = bill_analyzer._compute_prompt_hash()
    changed_schema = dict(bill_analyzer.ANALYSIS_SCHEMA)
    changed_schema["new_field"] = "x"
    monkeypatch.setattr(bill_analyzer, "ANALYSIS_SCHEMA", changed_schema)
    after = bill_analyzer._compute_prompt_hash()
    assert before != after


def test_git_commit_sha_env_override(monkeypatch):
    git_commit_sha.cache_clear()
    monkeypatch.setenv("GIT_COMMIT_SHA", "deadbeef")
    assert git_commit_sha() == "deadbeef"
    git_commit_sha.cache_clear()


def test_build_analysis_provenance_shape(monkeypatch):
    monkeypatch.setenv("GIT_COMMIT_SHA", "abc123")
    git_commit_sha.cache_clear()
    provenance = build_analysis_provenance(
        model_id="qwen-test", context_sources=["primary:https://example.gov/x"]
    )
    assert provenance["commit_sha"] == "abc123"
    assert provenance["prompt_version"] == PROMPT_VERSION
    assert provenance["model_id"] == "qwen-test"
    assert provenance["context_sources"] == ["primary:https://example.gov/x"]
    assert provenance["status"] == "machine-draft"
    git_commit_sha.cache_clear()


def test_collect_context_sources_includes_registry_mentions_and_url():
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    processor.compiled_bill["bill_text_url"] = "https://legiscan.com/OK/bill/HB4128/2024"
    processor.compiled_bill["related_context"] = "Creates the Office of Liaison."

    sources = processor._collect_context_sources(
        "An Act requiring implementation of Ida's Law."
    )

    assert "primary:https://legiscan.com/OK/bill/HB4128/2024" in sources
    assert any(s.startswith("registry:") and "idas-law" in s for s in sources)
    assert "related_context" in sources


def test_collect_context_sources_empty_without_url_or_related_or_mentions():
    processor = BillProcessor(MagicMock(), MagicMock(), MagicMock(), MagicMock())
    sources = processor._collect_context_sources("No named instruments here.")
    assert sources == []
