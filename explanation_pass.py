"""Explanation pass: rewrite the six public explanations for a record whose answers are
already settled (UIC, 2026-12-09).

Every explanation starts with the answer, gives the document's own evidence (named bodies,
duties, numbers, Tribes, quoted where possible) and ends with one plain closing sentence:
"It is Yes because ...", "It is No because ..." or "It is Somewhat rather than Yes
because ...", naming what this document specifically does or leaves out. Answers are never
changed here; when the text does not support the settled answer the model says so and the
record goes to a person.
"""

from __future__ import annotations

import re
from typing import Any

import eval_pipeline as ep
from release_vote import PERQ_QUESTION, PERQ_RUBRIC
from constants import PARENT_RULE

FIELDS = ep.EVAL_FIELDS

# Approved by UIC on 2026-12-09 as the house style (one per question; Yes, Somewhat and No).
EXAMPLES: list[dict[str, str]] = [
    {"question": "centering_indigenous_voices", "answer": "Somewhat", "doc": "ND HB1311",
     "text": "Somewhat. HB1311 adds 'missing and murdered indigenous people' to the North Dakota human trafficking commission's duty to 'Promote training on human trafficking investigation and prosecution,' delivered with the state's attorney's association, the peace officers standards and training board, and state and local law enforcement agencies. The bill is sponsored by Rep. Ruth Buffalo (Mandan, Hidatsa, and Arikara Nation). It is Somewhat rather than Yes because the bill names only state and local law enforcement partners for that training; no Tribe, Tribal police department or Indigenous organization has a role in shaping or delivering it."},
    {"question": "survivor_relative_input", "answer": "Somewhat", "doc": "OK HB3345 (Ida's Law)",
     "text": "Somewhat. Ida's Law creates an Office of Liaison for Missing and Murdered Indigenous Persons in the Oklahoma State Bureau of Investigation that must 'Assist families, tribal agencies and nongovernmental entities in using the National Missing and Unidentified Persons System (NamUs)' and 'Provide guidance to victims' families with navigating state and federal district court cases.' It is Somewhat rather than Yes because families are the people the office serves: the bill gives survivors and relatives no seat or advisory role, and the only consultation it requires is with 'community organizations that serve indigenous populations.'"},
    {"question": "mechanisms", "answer": "Yes", "doc": "District of Oregon MMIP report release",
     "text": "Yes. The U.S. Attorney's Office for the District of Oregon published its first annual MMIP program report, which counts 'eleven missing and eight murdered Indigenous persons connected to Oregon' and lays out the office's MMIP strategy for 2021. It is Yes because the office publicly reports its case data and plans, and describes the report as the first of an annual series."},
    {"question": "survivor_relative_input", "answer": "No", "doc": "US H.Res.411",
     "text": "No. H.Res.411 states the House's sense that there is 'the crisis of violence against Native women,' citing Justice Department and CDC statistics and the Indian Law and Order Commission's call to restore Tribal courts' authority. It is No because the resolution asks for no action, so survivors and relatives appear only in its statistics and have no role in it."},
    {"question": "prevention_efforts", "answer": "No", "doc": "SD HB1264",
     "text": "No. HB1264 appropriates $424,240 to the Attorney General for 'staffing and training a 1.0 full-time equivalent position' in the Office of Liaison for Missing and Murdered Indigenous Persons for five years. It is No because the money pays for one staff position and its training; the bill names no training topic, program or action aimed at preventing people from going missing or being harmed."},
    {"question": "gender_inclusive", "answer": "Yes", "doc": "US S.336",
     "text": "Yes. The Studying the Missing and Murdered Indian Crisis Act defines a 'missing or murdered Indian' as 'any Indian who is' reported missing or murdered, in Indian country or anywhere else. It is Yes because the report it orders covers every Indigenous person regardless of gender, not only women and girls."},
]

# Boilerplate UIC rejected as too generic (2026-12-09); an explanation built on it fails.
GENERIC_PHRASES = (
    "the bill itself does not require consulting or working with tribes or indigenous organizations",
    "the resolution itself does not require consulting or working with tribes or indigenous organizations",
    "the only indigenous involvement is an indigenous legislator as sponsor",
    "nothing in the text aims them at preventing harm before it happens",
    "these are services to families; the bill gives survivors and relatives no seat or say",
)

EXPLAIN_SYSTEM = (
    "You write the explanations shown to the public on the Urban Indigenous Collective's "
    "Missing and Murdered Indigenous People policy tracker. Each answer below is already "
    "settled by UIC; never change it and never argue for a different one. For each question "
    "write one short paragraph that: (1) starts with the answer word and a period; (2) states "
    "what this document actually does that bears on the question, naming its own bodies, "
    "offices, officials, duties, amounts, dates and Tribes, and quoting its exact words in "
    "single quotes where possible (copy quotes character for character from the document or "
    "the related context; no ellipses inside a quote); (3) ends with one closing sentence that "
    "begins exactly 'It is Yes because', 'It is No because' or 'It is Somewhat rather than "
    "Yes because' and names what this specific document does or leaves out. Never use a "
    "sentence that could describe any other document. Do not mention UIC, rules, rubrics, "
    "models or these instructions. If the text does not support the settled answer, still "
    "write your best paragraph and set supported to false for that question."
)


def schema() -> dict[str, Any]:
    return {q: {"explanation": "string", "supported": "true | false"} for q in FIELDS}


def _example_block() -> str:
    return "\n".join(
        f"- ({e['doc']}, {PERQ_QUESTION[e['question']]} {e['answer']}) {e['text']}" for e in EXAMPLES
    )


def build_user(
    *, primary: str, related: str, answers: dict[str, str], sponsors: str, title: str,
    current: dict[str, str] | None = None, primary_limit: int = 90_000, feedback: str = "",
) -> tuple[str, bool]:
    """(prompt, truncated). The document comes first so the server can reuse its cache."""
    doc = (
        f"Document title: {title}\n\nPrimary document:\n{(primary or '')[:primary_limit]}\n\n"
        f"Related context (parent laws and companion sources):\n{related or '(none)'}\n\n"
        f"Indigenous people named per UIC's database (never infer identity otherwise): {sponsors.strip() or 'none'}\n"
    )
    qs = []
    for q in FIELDS:
        line = f"- {q}: {PERQ_QUESTION[q]} Settled answer: {answers.get(q)}. UIC's rule: {PERQ_RUBRIC[q]}"
        if current and current.get(q):
            line += f"\n  Current public text (may be generic or wrong; replace it): {str(current[q])[:600]}"
        qs.append(line)
    task = (
        "\n\nWrite one explanation per question.\n" + "\n".join(qs)
        + f"\n{PARENT_RULE}\n\nApproved examples of the house style (other documents):\n{_example_block()}"
    )
    if feedback:
        task += f"\n\nYour previous attempt had these problems; fix them:\n{feedback}"
    return doc + task, len(primary or "") > primary_limit


_QUOTE = re.compile(r"(?<![A-Za-z])'([^']{12,}?)'(?![A-Za-z])")
_CLOSING = {
    "Yes": "it is yes because",
    "No": "it is no because",
    "Somewhat": "it is somewhat rather than yes because",
}


def closing_sentence(text: str) -> str:
    i = (text or "").lower().rfind("it is ")
    return (text or "")[i:].strip() if i >= 0 else ""


def check(answer: str, text: str, source: str) -> list[str]:
    """Problems with one explanation (empty when it passes)."""
    problems: list[str] = []
    t = (text or "").strip()
    low = t.lower()
    if not t.startswith(f"{answer}."):
        problems.append(f"must start with '{answer}.'")
    key = _CLOSING.get(answer)
    if key and key not in low:
        problems.append(f"needs a closing sentence beginning '{key[0].upper() + key[1:]}'")
    if not 120 <= len(t) <= 1400:
        problems.append(f"length {len(t)} outside 120-1400 characters")
    for q in _QUOTE.findall(t):
        frag = q.strip(" ,.;:")
        if len(frag) >= 12 and not ep.evidence_anchored(frag, source):
            problems.append(f"quote not found word for word in the document: '{frag[:90]}'")
    for g in GENERIC_PHRASES:
        if g in low:
            problems.append(f"generic boilerplate: '{g}'")
    return problems


def parse(raw: Any, answers: dict[str, str], source: str) -> dict[str, dict[str, Any]]:
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, dict[str, Any]] = {}
    for q in FIELDS:
        item = raw.get(q) if isinstance(raw.get(q), dict) else {"explanation": raw.get(q)}
        text = re.sub(r"\s+", " ", str(item.get("explanation") or "")).strip()
        supported = str(item.get("supported", "true")).strip().lower() not in ("false", "no", "0")
        out[q] = {"answer": answers.get(q), "explanation": text, "supported": supported,
                  "problems": check(str(answers.get(q)), text, source)}
    return out


def repeated_closings(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Closing sentences that appear on more than one record: {sentence: [record ids]}."""
    seen: dict[str, set[str]] = {}
    for r in rows:
        for q, e in (r.get("explanations") or {}).items():
            c = re.sub(r"[^a-z0-9 ]+", "", closing_sentence(e.get("explanation", "")).lower())
            if c:
                seen.setdefault(c, set()).add(r["record_id"])
    return {c: sorted(ids) for c, ids in seen.items() if len(ids) > 1}
