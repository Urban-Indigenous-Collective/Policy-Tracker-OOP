"""Read the "Needs check" text the release vote writes on a Pending row (release_vote.needs_check_text).

Shared by the nightly wave (scripts/overnight_eval.py prepare-wave) and the step that writes
the flags (scripts/apply_release_batch.py). The review portal parses the same lines in
review/waves.py; this copy stays independent of the portal package.
"""

from __future__ import annotations

import re

from eval_pipeline import EVAL_FIELDS

# Same order as review.rules.WAVE_ORDER: the portal's waves, one question each.
WAVE_ORDER = (
    "centering_indigenous_voices",
    "survivor_relative_input",
    "indigenous_representation",
    "prevention_efforts",
    "mechanisms",
    "gender_inclusive",
)

_FLAG_LINE = re.compile(r"^•\s+(?P<label>.+?\?)\s+proposed\s")
_BY_LABEL = {label: key for key, label in EVAL_FIELDS.items()}


def flagged_fields(text: str) -> list[str]:
    """Field keys of the answers listed in a "Needs check" text, in wave order."""
    found = {
        _BY_LABEL[m.group("label")]
        for line in (text or "").splitlines()
        if (m := _FLAG_LINE.match(line.strip())) and m.group("label") in _BY_LABEL
    }
    return [f for f in WAVE_ORDER if f in found]
