"""UIC's rules as structured lines (Yes / Somewhat / No), one wave per question.

The lines are plain-language summaries of the rubrics in ``constants.py``; the full rubric
text is what UIC's AI model gets (``prompt_rubric``). Approved rule changes show to
reviewers right away (``lines_for``), but reach the model only at the next release, after a
run against the answer key, so an accuracy change can be traced to the rule change.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from constants import (
    CENTERING_RUBRIC,
    GENDER_RUBRIC,
    MECHANISMS_RUBRIC,
    PARENT_RULE,
    PREVENTION_RUBRIC,
    REPRESENTATION_RUBRIC,
    SURVIVOR_RUBRIC,
)
from eval_pipeline import EVAL_FIELDS

TIERS = ("Yes", "Somewhat", "No")

# Wave order. Waves with nothing flagged are skipped.
WAVE_ORDER = (
    "centering_indigenous_voices",
    "survivor_relative_input",
    "indigenous_representation",
    "prevention_efforts",
    "mechanisms",
    "gender_inclusive",
)

RULES: dict[str, dict[str, Any]] = {
    "centering_indigenous_voices": {
        "title": "Centering Indigenous voices",
        "short": "Centering",
        "question": "Do Indigenous people have a say?",
        "rubric": CENTERING_RUBRIC,
        "folded": [("Yes", " when the document requires consulting, cooperating with or seating Tribes, Tribal members or urban Indian organizations. "), ("Somewhat", " when that is only optional or urged.")],
        "lines": {
            "Yes": "The document requires consulting, cooperating with or seating Tribes, Tribal governments or police, Tribal members, urban Indian organizations, survivors or relatives, including a required consultation with an Indian affairs commission or a body that seats Tribes.",
            "Somewhat": "Their say is only optional, urged or requested, the only Indigenous involvement is a sponsor, or the only required voice is a broader group that merely includes Indigenous people.",
            "No": "Indigenous people are only the subject or only described. A whereas about someone else's consultation is background and doesn't count.",
        },
    },
    "survivor_relative_input": {
        "title": "Survivor and relative input",
        "short": "Survivor input",
        "question": "Do people who have lived it have a say?",
        "rubric": SURVIVOR_RUBRIC,
        "folded": [("Yes", " when survivors, relatives or directly impacted people must be members of, consulted by or heard by the body. "), ("No", " when they are only served or mentioned.")],
        "lines": {
            "Yes": "The document requires survivors, relatives or directly impacted individuals to be members of, consulted by or heard by the body or program, including through a required body whose own law seats them.",
            "Somewhat": "Their input is indirect or not guaranteed: a seat for an organization that serves victims or families, optional inclusion, outreach to learn from their experience, or a role whose job is working directly with families.",
            "No": "Survivors and relatives are only served, mourned or mentioned, or only governments, agencies or law enforcement are consulted.",
        },
    },
    "indigenous_representation": {
        "title": "Indigenous representation",
        "short": "Representation",
        "question": "Does an Indigenous voice have a seat?",
        "rubric": REPRESENTATION_RUBRIC,
        "folded": [("Yes", " when the document gives a Tribe, Tribal member or Indigenous organization a member, seat or role. Consultation from outside is "), ("No", ".")],
        "lines": {
            "Yes": "The document gives at least one member, seat or role to a Tribe, Tribal member, Indigenous person or Indigenous organization. Working with a body whose governing law seats Tribes counts too.",
            "Somewhat": "Inclusion is possible but not guaranteed: a broader group that includes Indigenous people, one optional seat among several, or Indigenous applicants only preferred.",
            "No": "Tribes are only consulted from outside, organizations are only listed as resources, the only involvement is a sponsor, or Indigenous people are only the subject.",
        },
        # Shorter wording where space is tight (design: the rule opened on a bill, and the phone
        # rule sheet). Lines not listed fall back to the full wording above.
        "bill_lines": {
            "Somewhat": "Inclusion is possible but not guaranteed: a broader group, one optional seat, or Indigenous applicants only preferred.",
        },
        "phone_lines": {
            "Yes": "The document gives a member, seat or role to a Tribe, Tribal member, Indigenous person or Indigenous organization.",
            "Somewhat": "Possible but not guaranteed: a broader group, one optional seat, or Indigenous applicants only preferred.",
        },
    },
    "prevention_efforts": {
        "title": "Prevention efforts",
        "short": "Prevention",
        "question": "Does it work to stop the violence before it happens?",
        "rubric": PREVENTION_RUBRIC,
        "folded": [("Yes", " when the document requires or funds training, outreach or intervention aimed at stopping the violence before it happens. Response tools alone are "), ("No", ".")],
        "lines": {
            "Yes": "The document requires or funds training, education, outreach or intervention aimed at stopping people going missing or being murdered, or charges a body with preventing, reducing or ending that violence. A study aimed at the causes counts.",
            "No": "Awareness days, proclamations and general calls to care are not prevention on their own. Neither is a response tool like an alert system or hotline, or training only to respond to cases that already happened.",
        },
    },
    "mechanisms": {
        "title": "Mechanisms for evaluation",
        "short": "Mechanisms",
        "question": "Can people see whether it works?",
        "rubric": MECHANISMS_RUBRIC,
        "folded": [("Yes", " when the document requires reporting, oversight, audit or published data. Collecting data without sharing it is "), ("Somewhat", ".")],
        "lines": {
            "Yes": "The document requires reporting, oversight, audit, evaluation, or sharing or publishing data or results. A resolution's request for a report counts.",
            "Somewhat": "Someone must collect, track or improve case data, but nothing requires reporting or sharing it.",
            "No": "A new unit, tool or program with no reporting or oversight, a parent law's reporting the document doesn't change, individual missing-person reports, or a whereas that only says data is lacking.",
        },
    },
    "gender_inclusive": {
        "title": "Gender-inclusive language",
        "short": "Gender language",
        "question": "Has it moved past women-only framing?",
        "rubric": GENDER_RUBRIC,
        "folded": [("Yes", " when it says MMIP, MMIR, MMIWR or includes Two-Spirit or LGBTQ people. Women-only framing is "), ("No", ".")],
        "lines": {
            "Yes": "It uses an expanded framing: Missing and Murdered Indigenous Persons or People (MMIP), Relatives (MMIR), Women and Relatives (MMIWR), or explicit Two-Spirit or LGBTQ inclusion.",
            "Somewhat": "It uses MMIW or women-only language, but its text or content extends past women, for example one line naming the LGBTQ community.",
            "No": "The framing is women-only (MMIW, MMIWG, women and girls).",
        },
    },
}

assert set(RULES) == set(EVAL_FIELDS), "every eval field needs a rule"


def choices(wave: str) -> list[str]:
    return [t for t in TIERS if t in RULES[wave]["lines"]]


def approved_changes(conn: sqlite3.Connection, wave: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM proposals WHERE status = 'approved'"
    args: tuple = ()
    if wave:
        sql += " AND wave = ?"
        args = (wave,)
    return [dict(r) for r in conn.execute(sql + " ORDER BY decided_at, id", args).fetchall()]


def lines_for(conn: sqlite3.Connection, wave: str) -> list[dict[str, Any]]:
    """The lines reviewers see now: the base lines with approved changes applied in order.
    A change's ``final_text`` replaces its line; a new line is added after the others."""
    base = RULES[wave]["lines"]
    bill = RULES[wave].get("bill_lines", {})
    phone = RULES[wave].get("phone_lines", {})
    current: dict[str, dict[str, Any]] = {}
    for t in TIERS:
        if t in base:
            short = bill.get(t, base[t])
            current[t] = {"tier": t, "text": base[t], "bill": short, "phone": phone.get(t, short), "changed": None}
    extra: list[dict[str, Any]] = []
    for ch in approved_changes(conn, wave):
        text = (ch.get("final_text") or "").strip()
        if not text:
            continue
        when = (ch.get("decided_at") or "")[:10]
        if ch["line"] == "New":
            extra.append({"tier": "New", "text": text, "bill": text, "phone": text, "changed": when})
        else:  # a changed line, or e.g. a Somewhat line added to a Yes / No question
            current[ch["line"]] = {"tier": ch["line"], "text": text, "bill": text, "phone": text, "changed": when}
    ordered = [current[t] for t in TIERS if t in current]
    return ordered + extra


def line_text(conn: sqlite3.Connection, wave: str, tier: str) -> str:
    for line in lines_for(conn, wave):
        if line["tier"] == tier:
            return line["text"]
    return ""


def rule_view(conn: sqlite3.Connection, wave: str) -> dict[str, Any]:
    rule = RULES[wave]
    return {
        "wave": wave,
        "title": rule["title"],
        "short": rule["short"],
        "question": rule["question"],
        "choices": choices(wave),
        "folded": [{"tier": t, "after": text} for t, text in rule["folded"]],
        "lines": lines_for(conn, wave),
    }


def prompt_rubric(wave: str) -> str:
    """The released rule for the model: the rubric in constants.py plus the parent-law rule.
    Approved-but-unreleased changes are deliberately left out."""
    return f"{RULES[wave]['rubric']}\n\n{PARENT_RULE}"
