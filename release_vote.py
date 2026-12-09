"""Release review: the per-question pass, the three-version vote, shaky-answer flags and
claim handling (UIC decisions 2026-12-06).

- Every Yes/No/Somewhat answer is given by several independent passes (by default the Qwen
  draft, the Qwen per-question pass and the Gemma 4 re-check). The majority
  answer is proposed; an answer the versions disagree on is "shaky" and is flagged for a
  person instead of holding the whole row.
- On the 40 gold documents, answers all versions agreed on were right 96% of the time;
  disagreements only 65%. So only the disagreements need a person.
- Claims (Option A): a pro or con bullet a checker could not verify is dropped; a flagged
  summary sentence is flagged for a person.
- Gemma 4 replaced the Qwen re-check as the third voter on 2026-12-07: on the 2026-12-07
  full run it matched or beat it on gold and on the 23 blind-review documents (blind: 98%
  vs 96% right where all versions agreed, 2 vs 4 wrong answers no version flagged). Both
  re-checks still check claims. RELEASE_VOTERS overrides the voter set.

Nothing here writes to Airtable.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

import eval_pipeline as ep
from constants import (
    CENTERING_RUBRIC,
    GENDER_RUBRIC,
    MECHANISMS_RUBRIC,
    PARENT_RULE,
    PREVENTION_RUBRIC,
    REPRESENTATION_RUBRIC,
    SURVIVOR_RUBRIC,
)

# --- per-question pass -------------------------------------------------------------

PERQ_RUBRIC = {
    "indigenous_representation": REPRESENTATION_RUBRIC,
    "mechanisms": MECHANISMS_RUBRIC,
    "gender_inclusive": GENDER_RUBRIC,
    "prevention_efforts": PREVENTION_RUBRIC,
    "centering_indigenous_voices": CENTERING_RUBRIC,
    "survivor_relative_input": SURVIVOR_RUBRIC,
}
PERQ_QUESTION = {
    "indigenous_representation": "Indigenous representation: does an Indigenous voice have a seat?",
    "mechanisms": "Mechanisms for evaluation?",
    "gender_inclusive": "Gender-inclusive language?",
    "prevention_efforts": "Prevention efforts?",
    "centering_indigenous_voices": "Centering Indigenous voices?",
    "survivor_relative_input": "Survivor / relative input?",
}
# Mechanisms gained a Somewhat tier (data collected but not shared) on 2026-12-08.
PERQ_CHOICES = {"prevention_efforts": "Yes | No"}
# Code hints: keyword scan hits the model must check (they may be whereas or deleted text).
PERQ_HINT = {
    "indigenous_representation": r"(member|representative|appoint|seat|director|serve on)[^.;]{0,160}(tribal|tribe|indigenous|native|indian|pueblo|nation)|(tribal|tribe|indigenous|native|indian|pueblo)[^.;]{0,160}(member|representative|appoint|seat)",
    "mechanisms": r"report|audit|oversight|evaluat|collect[^.;]{0,40}data|track",
    "gender_inclusive": r"two[- ]spirit|lgbt|transgender|queer|relatives|\bpersons\b|\bpeople\b|women and girls|mmiw",
    "prevention_efforts": r"prevent|training|educat|outreach|awareness campaign|reduce|end violence|eliminate harm|intervention",
    "centering_indigenous_voices": r"(consult|cooperat|coordinat|collaborat|in conjunction|work with|partner)[^.;]{0,160}(tribal|tribe|indigenous|native|indian|pueblo|urban)",
    "survivor_relative_input": r"survivor|directly impacted|family member|families|relatives? of|victims? of violence or their|lived experience|public input|public hearing",
}
PERQ_SYSTEM = (
    "You answer one question about a policy document for Urban Indigenous Collective (UIC). "
    "Return only valid JSON. Work in order: first copy, word for word, every phrase from the "
    "document or its Related context that matters for the question; then reason about each "
    "phrase against UIC's rule (is it operative text or only a whereas, required or optional, "
    "this document or a parent law it furthers); then answer. Follow UIC's rule and its "
    "settled examples over your own judgment."
)
PERQ_SCHEMA = {"phrases": ["verbatim phrase"], "reasoning": "string", "answer": "Yes | No | Somewhat"}
PERQ_PRIMARY_LIMIT = 90_000


def keyword_hints(question: str, text: str, limit: int = 8) -> list[str]:
    out: list[str] = []
    last = -10_000
    for m in re.finditer(PERQ_HINT[question], text or "", re.I):
        if m.start() - last < 200:
            continue
        last = m.start()
        out.append(text[max(0, m.start() - 110): m.end() + 110].replace("\n", " "))
        if len(out) >= limit:
            break
    return out


def load_examples(path: str | os.PathLike | None = None) -> dict[str, list[dict]]:
    """Settled UIC examples per question. Kept off the public repo; the path comes from
    PERQ_EXAMPLES_PATH. Missing file = no examples."""
    p = Path(path or os.getenv("PERQ_EXAMPLES_PATH") or "")
    if not str(p) or not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if isinstance(v, list)}


def examples_block(examples: dict[str, list[dict]], question: str, record_id: str) -> str:
    lines = []
    for e in examples.get(question, []):
        if e.get("rid") == record_id:  # never show a document its own answer
            continue
        where = "its parent law" if e.get("from_parent") else "the document"
        lines.append(f'- Quote from {where}: "{e.get("quote", "")}" -> {e.get("answer", "")}. {e.get("why", "")}')
    return "\n".join(lines) or "- none"


def build_perq_user(
    question: str, record_id: str, primary: str, related: str, sponsors: str,
    examples: dict[str, list[dict]], *, primary_limit: int = PERQ_PRIMARY_LIMIT,
) -> tuple[str, bool]:
    """(prompt, truncated). The document comes first so the server can reuse it across
    the six questions."""
    text = primary or ""
    doc = f"Primary document:\n{text[:primary_limit]}\n\nRelated context (parent laws and companion sources):\n{related or '(none)'}"
    hints = keyword_hints(question, f"{text}\n{related or ''}")
    task = (
        f"\n\nQUESTION: {PERQ_QUESTION[question]}\nUIC's rule: {PERQ_RUBRIC[question]} {PARENT_RULE}\n"
        f"Settled UIC examples from other documents:\n{examples_block(examples, question, record_id)}\n"
        f"Indigenous sponsors per UIC's legislator database: {sponsors.strip() or 'none'}\n"
        "Keyword scan hits to check (they may be whereas background, deleted text or irrelevant):\n"
        + ("\n".join(f"- {h}" for h in hints) or "- none")
        + f"\nAnswer with exactly one of: {PERQ_CHOICES.get(question, 'Yes | No | Somewhat')}."
    )
    return doc + task, len(text) > primary_limit


def parse_perq(raw: dict[str, Any], source: str) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    phrases = [str(p).strip() for p in raw.get("phrases") or [] if str(p).strip()]
    return {
        "answer": ep.normalize_answer(raw.get("answer")),
        "quotes": [p for p in phrases if ep.evidence_anchored(p, source)][:4],
        "reasoning": str(raw.get("reasoning") or "")[:800],
    }


def perq_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row or row.get("status") != "ok":
        return None
    answers = row.get("answers") or {}
    return {k: (answers.get(k) or {}).get("answer") for k in ep.EVAL_FIELDS}


# --- the vote ------------------------------------------------------------------------

DEFAULT_VOTERS = ("draft", "perq", "gemma")
VOTER_LABELS = {"draft": "draft", "perq": "per-question pass", "qwen": "Qwen re-check", "gemma": "Gemma re-check"}


def configured_voters() -> tuple[str, ...]:
    raw = os.getenv("RELEASE_VOTERS", "")
    voters = tuple(v.strip() for v in raw.split(",") if v.strip() in VOTER_LABELS)
    return voters or DEFAULT_VOTERS


def views_for(staged, qwen, gemma, perq) -> dict[str, dict | None]:
    return {
        "draft": ep.draft_view(staged) if staged and staged.get("status") == "ok" else None,
        "perq": perq_view(perq),
        "qwen": ep.rederive_view(qwen),
        "gemma": ep.rederive_view(gemma),
    }


def vote_fields(views: dict[str, dict | None], voters: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    """Per question: the proposed answer (strict majority of all voters, else the draft's),
    whether it is shaky (any voter missing or disagreeing) and each version's answer."""
    out = {}
    for field in ep.EVAL_FIELDS:
        versions = {v: ((views.get(v) or {}).get(field) if views.get(v) else None) for v in voters}
        given = [a for a in versions.values() if a]
        counts = Counter(given).most_common()
        if counts and counts[0][1] * 2 > len(voters):
            answer = counts[0][0]
        else:
            answer = (views.get("draft") or {}).get(field)
        out[field] = {
            "answer": answer,
            "shaky": len(given) < len(voters) or len(counts) > 1,
            "versions": versions,
        }
    return out


# --- claims (Option A) ----------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]{3,}")
_BULLET = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")


def _words(text: str) -> set[str]:
    return set(_WORD.findall((text or "").lower()))


def split_bullets(text: str) -> list[str]:
    """'1. a\\n2. b' -> ['a', 'b']; continuation lines stay with their bullet."""
    items: list[str] = []
    for line in (text or "").splitlines():
        if _BULLET.match(line):
            items.append(_BULLET.sub("", line).strip())
        elif line.strip() and items:
            items[-1] += " " + line.strip()
        elif line.strip():
            items.append(line.strip())
    return items


def join_bullets(items: list[str]) -> str:
    return "\n".join(f"{n}. {t}" for n, t in enumerate(items, 1))


def _best_bullet(claim: str, bullets: list[str]) -> int | None:
    cw = _words(claim)
    if not cw:
        return None
    best, best_cov = None, 0.0
    for i, b in enumerate(bullets):
        cov = len(cw & _words(b)) / len(cw)
        if cov > best_cov:
            best, best_cov = i, cov
    return best if best_cov >= 0.5 else None


def flagged_claims(checks: list[tuple[str, dict[str, Any] | None]]) -> list[dict[str, Any]]:
    """Unsupported or contradicted claims from every claim check that ran, as
    [(checker name, claimcheck)]."""
    out = []
    for name, check in checks:
        for c in ((check or {}).get("claims") or []):
            if c.get("verdict") in ("unsupported", "contradicted"):
                out.append({**c, "checker": name})
    return out


def apply_option_a(bill_data: dict[str, Any], flagged: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict], list[dict]]:
    """Drop pro/con bullets a checker could not verify. Returns (bill_data with bullets
    removed, dropped bullets, flags for a person). A flagged claim that cannot be matched to a
    bullet, or one from the summary, becomes a flag."""
    data = dict(bill_data or {})
    dropped: list[dict] = []
    flags: list[dict] = []
    for field, where in (("UIC Pros", "pro"), ("UIC Cons", "con")):
        bullets = split_bullets(str(data.get(field) or ""))
        remove: dict[int, dict] = {}
        for c in flagged:
            if c.get("where") != where:
                continue
            i = _best_bullet(c.get("claim", ""), bullets)
            if i is None:
                flags.append({"kind": "claim", **c})
            else:
                remove.setdefault(i, c)
        if remove:
            for i, c in sorted(remove.items()):
                dropped.append({"field": field, "text": bullets[i], "verdict": c.get("verdict"), "checker": c.get("checker")})
            data[field] = join_bullets([b for i, b in enumerate(bullets) if i not in remove])
    seen = set()
    for c in flagged:
        if c.get("where") not in ("pro", "con"):
            key = (c.get("claim") or "").strip().lower()
            if key in seen:
                continue
            seen.add(key)
            flags.append({"kind": "claim", **c})
    return data, dropped, flags


# --- per-record decision ----------------------------------------------------------------

# Hard-gate reasons this flow replaces with per-answer flags.
# The per-question pass asks Indigenous representation on its own, so a missing second look
# no longer holds a row; a second look that disagrees becomes a flag.
_REPLACED_REASONS = ("model disagreement", "unsupported/contradicted claim", "second look disagrees", "no second look")


def vote_confidence(staged, qwen, gemma, perq, voters: tuple[str, ...], *, n_summary_flags: int, n_dropped: int) -> ep.Confidence:
    views = views_for(staged, qwen, gemma, perq)
    votes = vote_fields(views, voters)
    disagreeing = [f for f, v in votes.items() if v["shaky"]]
    meta_views = [views[v] for v in ("draft", "qwen") + (("gemma",) if "gemma" in voters else ()) if views.get(v)]
    for f in ("document_type", "law_or_eo"):
        if len({ep._freeze(v[f]) for v in meta_views}) > 1:
            disagreeing.append(f)
    agreement = 1 - len(disagreeing) / len(ep.AGREEMENT_FIELDS)
    checks = [s["claimcheck"] for s in (qwen, gemma) if s and s.get("status") == "ok"]
    precisions = []
    for c in checks:
        n = max(0, c["n_claims"] - n_dropped)
        bad = max(0, c["n_unsupported"] - n_dropped)
        precisions.append((n - bad) / n if n else 1.0)
    precision = min(precisions, default=0.0)
    warnings = [w for w in str((staged.get("compiled") or {}).get("validation_warnings") or "").split("; ") if w]
    penalty = min(0.2, 0.05 * len(warnings))
    score = round(0.6 * agreement + 0.4 * precision - penalty, 4)
    return ep.Confidence(score, round(agreement, 4), round(precision, 4), n_summary_flags, penalty, disagreeing)


def needs_check_text(
    votes: dict[str, dict],
    evidence: dict[str, dict[str, str]],
    flags: list[dict],
    dropped: list[dict],
    look_flag: str,
    *,
    all_answers: bool = False,
) -> str:
    """The "Needs check" text the review portal reads: the shaky answers (or, with
    ``all_answers``, every answer: a full review), then sentences to confirm and removed
    bullets. A full review is for new arrivals nothing was flagged on, so they still reach
    the portal, and for the random full-review documents in a backlog batch, an honest
    sample of the answers every version agreed on."""
    lines = []
    for field, v in votes.items():
        if not (v["shaky"] or all_answers):
            continue
        parts = [f"{VOTER_LABELS[k]} {a or 'no answer'}" for k, a in v["versions"].items()]
        lines.append(f"• {ep.EVAL_FIELDS[field]} proposed {v['answer'] or '?'} ({'; '.join(parts)})")
        for k, quote in (evidence.get(field) or {}).items():
            if quote:
                lines.append(f'    {VOTER_LABELS.get(k, k)}: "{quote[:300]}"')
    if look_flag:
        lines.append(f"• {look_flag}")
    for c in flags:
        why = "a source says otherwise" if c.get("verdict") == "contradicted" else "no supporting text found"
        lines.append(f'• {c.get("where", "summary").capitalize()} sentence to confirm: "{c.get("claim", "")[:300]}" ({why}, {c.get("checker")})')
        if c.get("evidence"):
            lines.append(f'    closest passage: "{c["evidence"][:300]}"')
    if dropped:
        lines.append("Removed automatically (not verified in the text; restore one if it is right):")
        for d in dropped:
            lines.append(f'  - {d["field"]}: "{d["text"][:300]}"')
    return "\n".join(lines)


def decide(item, staged, qwen, gemma, perq, look, *, human_edited, voters: tuple[str, ...]) -> dict[str, Any]:
    """decision: release | needs check | hold, with the reasons, the flags and the
    bill_data to publish (pro/con bullets that could not be verified removed)."""
    reasons = [
        r for r in ep.hard_gate_reasons(item, staged, qwen, gemma, human_edited=human_edited, second_look=look)
        # substring, not prefix: the claim reason starts with its count ("2 unsupported/...")
        if not any(x in r for x in _REPLACED_REASONS)
    ]
    if staged and staged.get("status") == "ok" and "perq" in voters and perq_view(perq) is None:
        reasons.append("no per-question pass")
    out: dict[str, Any] = {"reasons": reasons, "flags_open": 0, "needs_check": "", "full_review": "", "full_review_flags": 0, "bill_data": (staged or {}).get("bill_data"), "votes": {}, "conf": None, "dropped": []}
    if not staged or staged.get("status") != "ok":
        out["decision"] = "hold"
        return out
    views = views_for(staged, qwen, gemma, perq)
    votes = vote_fields(views, voters)
    evidence = {
        f: {
            "draft": "",
            "perq": "; ".join(((perq or {}).get("answers", {}).get(f) or {}).get("quotes") or []),
            "qwen": (((qwen or {}).get("rederive") or {}).get(f) or {}).get("evidence", ""),
            "gemma": (((gemma or {}).get("rederive") or {}).get(f) or {}).get("evidence", ""),
        }
        for f in ep.EVAL_FIELDS
    }
    checks = [("Qwen", (qwen or {}).get("claimcheck")), ("Gemma", (gemma or {}).get("claimcheck"))]
    bill_data, dropped, claim_flags = apply_option_a(staged.get("bill_data") or {}, flagged_claims(checks))
    look_flag = ep.second_look_hold_reason(staged, look)
    look_flag = look_flag if look_flag.startswith("second look disagrees") else ""
    n_shaky = sum(1 for v in votes.values() if v["shaky"])
    flags_open = n_shaky + len(claim_flags) + (1 if look_flag and not votes["indigenous_representation"]["shaky"] else 0)
    conf = vote_confidence(staged, qwen, gemma, perq, voters, n_summary_flags=len(claim_flags), n_dropped=len(dropped))
    out.update(
        bill_data=bill_data,
        dropped=dropped,
        votes=votes,
        conf=conf,
        flags_open=flags_open,
        needs_check=needs_check_text(votes, evidence, claim_flags, dropped, look_flag) if (flags_open or dropped) else "",
        full_review=needs_check_text(votes, evidence, claim_flags, dropped, look_flag, all_answers=True),
        full_review_flags=len(votes) + len(claim_flags) + (1 if look_flag else 0),
    )
    if reasons:
        out["decision"] = "hold"
    elif flags_open:
        out["decision"] = "needs check"
    else:
        out["decision"] = "release"  # still subject to the per-type threshold in the report
    return out


# --- gold: how each voter set would do ---------------------------------------------------

VOTER_SETS_TO_COMPARE = (
    ("draft", "perq", "gemma"),
    ("draft", "perq", "qwen"),
    ("draft", "perq", "qwen", "gemma"),
    ("draft", "qwen", "gemma"),
)


def compare_voter_sets(gold_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """gold_records: [{"human": {...}, "views": {...}}]. For each voter set: accuracy of the
    proposed answers, how often all versions agree and how right they are then, how many
    answers and documents a person would check, and accuracy once those are checked."""
    results = []
    for voters in VOTER_SETS_TO_COMPARE:
        n = right = agree = agree_right = shaky = docs = clean_docs = 0
        for rec in gold_records:
            views = rec["views"]
            if any(views.get(v) is None for v in voters):
                continue
            docs += 1
            votes = vote_fields(views, voters)
            doc_shaky = 0
            for f, v in votes.items():
                h = rec["human"].get(f)
                if h is None:
                    continue
                n += 1
                ok = v["answer"] == h
                right += ok
                if v["shaky"]:
                    shaky += 1
                    doc_shaky += 1
                else:
                    agree += 1
                    agree_right += ok
            clean_docs += doc_shaky == 0
        results.append(
            {
                "voters": "+".join(voters),
                "documents": docs,
                "answers": n,
                "accuracy": round(right / n, 3) if n else None,
                "all_agree_answers": agree,
                "all_agree_accuracy": round(agree_right / agree, 3) if agree else None,
                "shaky_answers": shaky,
                "documents_without_flags": clean_docs,
                "accuracy_after_check": round((agree_right + shaky) / n, 3) if n else None,
            }
        )
    return results
