"""The analysis reads the parent law's own wording, not only our summary of it."""

from __future__ import annotations

from analysis_context import format_named_law_context
from instruments import InstrumentRegistry


def _wording(instrument_id: str) -> str:
    return " ".join(InstrumentRegistry().get(instrument_id).text_excerpts)


def test_duties_the_summaries_left_out_are_present():
    assert "Work with state, tribal and federal law enforcement agencies" in _wording("ok-sb172-idas-law")
    assert "victim advocate organization" in _wording("ut-hb41-2021-mmir-task-force")
    assert "VICTIMS OF VIOLENCE OR ARE A FAMILY MEMBER" in _wording("co-sb22-150-ommir")


def test_wording_reaches_the_analysis_context():
    inst = InstrumentRegistry().get("ok-sb172-idas-law")
    block = format_named_law_context(
        [{"name": inst.name, "summary": inst.established, "excerpts": list(inst.text_excerpts)}]
    )
    assert "Wording of this law (verbatim excerpts)" in block
    assert "Consult with community organizations that serve indigenous populations" in block
