"""Overnight evaluation: staging reanalysis, dual-model scoring, gold scoring, release gates.

docs/ANALYSIS_EVAL_PLAN.md Phases 1-5. Nothing here writes to Airtable: records are read
once into a snapshot, every model output goes to ``data/eval/`` JSONL, and the release
decision is a report a person approves.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from constants import EVAL_RUBRICS, GENDER_RUBRIC, PARENT_RULE, REPRESENTATION_RUBRIC

EVAL_FIELDS: dict[str, str] = {
    "gender_inclusive": "Gender Inclusive Language?",
    "mechanisms": "Mechanisms for Evaluation?",
    "prevention_efforts": "Prevention Efforts?",
    "centering_indigenous_voices": "Centering of Indigenous Voices?",
    "survivor_relative_input": "Level of Survivor / Relative Input?",
    "indigenous_representation": "Indigenous Representation Required?",
}

# Document types a run releases. Bill runs keep the default; the press release pass sets
# EVAL_RELEASE_TYPES=press_release.
RELEASE_TYPES = tuple(
    t.strip() for t in os.getenv("EVAL_RELEASE_TYPES", "bill,resolution").split(",") if t.strip()
)

# Rushika Dias's gold bills (GOLD_SET.md #19-25, both #24 rows): her sheet values were
# applied by hand; they are scored as gold but never reanalyzed into release.
RUSHIKA_RECORD_IDS = frozenset(
    {
        "recWNKqOaK5MoqryU",
        "recTDOxInqg1GGhE5",
        "recc3gSeLmftXaC5d",
        "recUl7vHfzUQxgwXW",
        "rec68srPgbmQX3Ruj",
        "recioL037qKfpufOG",
        "recAt9YNGiWt8rJpg",
        "recNoGDVBhmokOpeH",
    }
)
NO_URL_RECORD_IDS = frozenset({"recK2wKEFWgQFfVNW"})

RELEVANCE_MIN = 0.6  # discovery's DISCOVERY_RELEVANCE_MIN_CONFIDENCE default
ACCURACY_BAR = 0.95


# --- small normalizers ---------------------------------------------------------


def normalize_answer(value: Any) -> str | None:
    text = str(value or "").strip().rstrip(".").lower()
    if text == "yes":
        return "Yes"
    if text == "no":
        return "No"
    if text == "somewhat":
        return "Somewhat"
    return None  # "TBD or TCRP Specific", blank, junk: not scorable


def answer_error_weight(model: str | None, human: str | None) -> int:
    """Plan Phase 1: a Yes<->No miss counts double a miss involving Somewhat."""
    if model is None or human is None or model == human:
        return 0
    if {model, human} == {"Yes", "No"}:
        return 2
    return 1


_TOKEN = re.compile(r"[a-z0-9]+")
_LINEAGE_STOP = {
    "the", "of", "and", "a", "an", "for", "on", "in", "to", "act", "law", "bill",
    "section", "sec", "earlier", "later", "companion", "enacted", "regular", "session",
}


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall((text or "").lower()) if t not in _LINEAGE_STOP}


_EO_CITE = re.compile(r"\b(?:executive\s+order|e\.\s?o\.|eo)\s*(?:no\.?\s*)?(\d{4,5}(?:-\d+)?)\b", re.I)
_PL_CITE = re.compile(r"\b(?:pub(?:lic)?\.?\s*l(?:aw)?\.?|p\.\s?l\.)\s*(?:no\.?\s*)?(\d{2,3})\s*[-–]\s*(\d{1,4})\b", re.I)


def instrument_keys(text: str) -> set[str]:
    """Registry ids named in ``text``; unmatched text falls back to a token key."""
    from instruments import get_instrument_registry

    blob = (text or "").strip()
    if not blob or blob.lower() in ("none", "n/a", "unresolved"):
        return set()
    # "Executive Order No. 14053" and "Executive Order 14053" are the same order.
    blob = re.sub(r"\b(executive\s+order)\s+no\.?\s*(?=\d)", r"\1 ", blob, flags=re.I)
    ids = {inst.id for inst in get_instrument_registry().find_mentions(blob)}
    if ids:
        return ids
    cites = {f"eo:{m.group(1)}" for m in _EO_CITE.finditer(blob)}
    cites |= {f"pl:{m.group(1)}-{m.group(2)}" for m in _PL_CITE.finditer(blob)}
    if cites:
        return cites
    toks = sorted(_tokens(blob))
    return {"txt:" + " ".join(toks)} if toks else set()


def law_or_eo_set(items: Iterable[Any]) -> frozenset[str]:
    keys: set[str] = set()
    for item in items or []:
        if isinstance(item, dict):
            text = f"{item.get('name') or ''} {item.get('cite') or ''}"
        else:
            text = str(item)
        keys |= instrument_keys(text)
    return frozenset(keys)


def split_lineage(text: str) -> list[str]:
    parts = re.split(r"[;,]\s*(?![^()]*\))", text or "")
    return [p.strip() for p in parts if p.strip() and p.strip().lower() not in ("none", "n/a")]


def lineage_recall(gold_items: list[str], model_items: list[str]) -> float | None:
    """Share of reviewed 'other lineage' items the model surfaced (registry id or ≥50% tokens)."""
    if not gold_items:
        return None
    model_keys = [instrument_keys(m) for m in model_items]
    model_toks = [_tokens(m) for m in model_items]
    hit = 0
    for item in gold_items:
        keys = instrument_keys(item)
        toks = _tokens(item)
        if any(keys & mk for mk in model_keys if not any(k.startswith("txt:") for k in keys)):
            hit += 1
            continue
        if toks and any(len(toks & mt) / len(toks) >= 0.5 for mt in model_toks if mt):
            hit += 1
    return hit / len(gold_items)


def category_f1(model: Iterable[str], human: Iterable[str]) -> float | None:
    m = {str(c).strip().lower() for c in model or [] if str(c).strip()}
    h = {str(c).strip().lower() for c in human or [] if str(c).strip()}
    if not m and not h:
        return 1.0
    if not m or not h:
        return 0.0
    tp = len(m & h)
    if tp == 0:
        return 0.0
    precision, recall = tp / len(m), tp / len(h)
    return 2 * precision * recall / (precision + recall)


# --- gold labels and scope -----------------------------------------------------


def load_gold_labels(path: Path | str) -> list[dict[str, Any]]:
    """Reviewed lineage labels (UTF-8 with BOM). HOLD and relevance-only rows aren't scorable."""
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    out = []
    for row in rows:
        record_id = (row.get("airtable_record") or "").strip()
        carries = (row.get("carries_out_law_or_EO") or "").strip().upper()
        split = (row.get("split") or "").strip().lower()
        out.append(
            {
                "gold_no": row.get("gold_no", "").strip(),
                "record_id": record_id if record_id.startswith("rec") else "",
                "table": (row.get("table") or "").strip(),
                "document_type": (row.get("document_type") or "").strip().lower(),
                "carries": carries,
                "law_or_eo": (row.get("law_or_EO_carried_out") or "").strip(),
                "other_lineage": split_lineage(row.get("other_lineage_instruments") or ""),
                "split": split,
                "scorable": carries in ("Y", "N")
                and split in ("dev", "test")
                and record_id.startswith("rec"),
            }
        )
    return out


def apply_answer_corrections(items: list[dict[str, Any]], path: Path | str) -> list[dict[str, Any]]:
    """Overlay answers UIC has corrected since the reviewers marked them (gold only)."""
    try:
        corrections = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return items
    for item in items:
        fixes = corrections.get(str(item.get("gold_no") or ""))
        if item.get("role") == "gold" and isinstance(fixes, dict):
            item["human"] = {**item.get("human", {}), **fixes}
    return items


def load_family_types(path: Path | str) -> dict[str, str]:
    try:
        rows = csv.DictReader(open(path, encoding="utf-8-sig"))
        return {r["record_id"]: (r.get("document_type") or "").strip().lower() for r in rows}
    except FileNotFoundError:
        return {}


# Resolution numbers: House/Senate/Assembly (A: CA, NV, NY, WI), with Concurrent / Joint, then
# Resolution or Memorial (HR, SCR, AJR, HJM…), and Nebraska's LR. LegiScan files US House and
# Senate resolutions as HR / SR and bills as HB / SB.
_RESOLUTION_HINT = re.compile(
    r"\b(resolution|memorial|concurrent|joint resolution)\b|\b(?:[HSA]C?J?[RM]|LR)\s?\d", re.I
)


def guess_doc_type(fields: dict[str, Any]) -> str:
    url = str(record_url(fields)).lower()
    number = re.search(r"/bill/([A-Za-z]+\d+)", url)
    title = f"{fields.get('Name') or ''} {fields.get('Bill Number') or ''} {number.group(1) if number else ''}"
    if "legiscan.com" in url:
        return "resolution" if _RESOLUTION_HINT.search(title) else "bill"
    return "other"


def record_url(fields: dict[str, Any]) -> str:
    for name in ("Bill Overview (Link)", "Bill Overview", "Bill Text"):
        value = fields.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def human_answers(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {key: normalize_answer(fields.get(col)) for key, col in EVAL_FIELDS.items()}
    cats = fields.get("Categories") or []
    out["categories"] = cats if isinstance(cats, list) else [c.strip() for c in str(cats).split(",")]
    return out


def select_work_items(
    pending: list[dict[str, Any]],
    live: list[dict[str, Any]],
    gold: list[dict[str, Any]],
    family_types: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Gold rows (scored, never released) + Pending Review bills/resolutions (release pool)."""
    by_id = {r["id"]: ("Pending", r) for r in pending}
    by_id.update({r["id"]: ("Live", r) for r in live})
    items: list[dict[str, Any]] = []
    counts = {"gold": 0, "gold_unscorable": 0, "backlog": 0, "excluded": 0, "out_of_scope_type": 0}
    gold_ids = set()
    for g in gold:
        if not g["record_id"] or g["record_id"] not in by_id:
            counts["gold_unscorable"] += 1
            continue
        if g["record_id"] in gold_ids:
            continue
        gold_ids.add(g["record_id"])
        table, rec = by_id[g["record_id"]]
        fields = rec.get("fields") or {}
        items.append(
            {
                "record_id": rec["id"],
                "table": table,
                "role": "gold",
                "gold_no": g["gold_no"],
                "split": g["split"] if g["scorable"] else "excluded",
                "doc_type": g["document_type"],
                "url": record_url(fields),
                "state": fields.get("State") or "",
                "title": fields.get("Name") or "",
                "human": human_answers(fields),
                "gold_law_or_eo": g["law_or_eo"],
                "gold_other_lineage": g["other_lineage"],
                "relevance_confidence": fields.get("Relevance Confidence"),
            }
        )
        counts["gold"] += 1
    for rec in pending:
        fields = rec.get("fields") or {}
        if fields.get("Review Status") != "Pending Review" or rec["id"] in gold_ids:
            continue
        if rec["id"] in RUSHIKA_RECORD_IDS or rec["id"] in NO_URL_RECORD_IDS:
            counts["excluded"] += 1
            continue
        doc_type = family_types.get(rec["id"]) or guess_doc_type(fields)
        if doc_type not in RELEASE_TYPES:
            counts["out_of_scope_type"] += 1
            continue
        items.append(
            {
                "record_id": rec["id"],
                "table": "Pending",
                "role": "backlog",
                "gold_no": "",
                "split": "",
                "doc_type": doc_type,
                "url": record_url(fields),
                "state": fields.get("State") or "",
                "title": fields.get("Name") or "",
                "human": {},
                "relevance_confidence": fields.get("Relevance Confidence"),
            }
        )
        counts["backlog"] += 1
    return items, counts


# --- blind-review documents as gold (UIC, 2026-12-07) -------------------------------------
# UIC answered these documents blind (without seeing the AI's answers). The answers stay on
# the server (the repo is public); only the record ids and split live in the gold file there.

NOT_IN_TRACKER = "Doesn't belong"


def build_blind_gold(
    answer_rows: Iterable[dict[str, str]], doc_types: dict[str, str], example_uses: dict[str, int] | None = None
) -> dict[str, Any]:
    """UIC's blind-review answers -> fixed gold entries with a dev/test split, plus the
    documents UIC ruled don't belong in the tracker.

    Within each document type the test half takes the documents least used as per-question
    examples (ties broken by a hash of the record id), so the examples can come from the dev
    half without losing most of them. The split never looks at model output."""
    docs: dict[str, dict[str, Any]] = {}
    for row in answer_rows:
        d = docs.setdefault(row["record_id"], {"record_id": row["record_id"], "document": row["document"], "human": {}})
        d["human"][row["question"]] = row["answer"]
    uses = example_uses or {}
    entries: list[dict[str, Any]] = []
    excluded: list[str] = []
    for n, d in enumerate(docs.values(), 1):
        if NOT_IN_TRACKER in d["human"].values():
            excluded.append(d["record_id"])
            continue
        entries.append({**d, "gold_no": f"B{n}", "doc_type": doc_types.get(d["record_id"], "")})
    for doc_type in sorted({e["doc_type"] for e in entries}):
        group = sorted(
            (e for e in entries if e["doc_type"] == doc_type),
            key=lambda e: (uses.get(e["record_id"], 0), hashlib.sha256(e["record_id"].encode()).hexdigest()),
        )
        n_test = len(group) // 2
        for k, e in enumerate(group):
            e["split"] = "test" if k < n_test else "dev"
    return {"entries": entries, "excluded": excluded}


def merge_blind_gold(
    items: list[dict[str, Any]], blind: dict[str, Any], snapshot: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Make the blind-review documents gold (scored, never released) and drop the ones UIC
    ruled don't belong. A document already published to Live is found in the snapshot. They
    have no lineage labels, so lineage metrics skip them (lineage_labels False)."""
    excluded = set(blind.get("excluded") or [])
    out = []
    for item in items:
        item = dict(item)
        if item["record_id"] in excluded:
            item.update(role="excluded", split="excluded")
        out.append(item)
    by_id = {i["record_id"]: i for i in out}
    records: dict[str, tuple[str, dict[str, Any]]] = {}
    for key, table in (("pending", "Pending"), ("live", "Live")):
        for rec in (snapshot or {}).get(key) or []:
            records[rec["id"]] = (table, rec)
    for e in blind.get("entries") or []:
        gold = {
            "role": "gold",
            "gold_no": e["gold_no"],
            "split": e["split"],
            "doc_type": e["doc_type"],
            "human": dict(e["human"]),
            "gold_law_or_eo": "",
            "gold_other_lineage": [],
            "lineage_labels": False,
        }
        if e["record_id"] in by_id:
            by_id[e["record_id"]].update(gold)
        elif e["record_id"] in records:
            table, rec = records[e["record_id"]]
            fields = rec.get("fields") or {}
            out.append(
                {
                    "record_id": rec["id"],
                    "table": table,
                    "url": record_url(fields),
                    "state": fields.get("State") or "",
                    "title": fields.get("Name") or "",
                    "relevance_confidence": fields.get("Relevance Confidence"),
                    **gold,
                }
            )
    return out


# --- JSONL helpers -------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def latest_by_record(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        out[row["record_id"]] = row
    return out


# --- scoring prompts (independent re-derivation + strict claim check) ------------

REDERIVE_SYSTEM = (
    "You are an independent reviewer for Urban Indigenous Collective's MMIP policy tracker. "
    "Read the primary document yourself and answer from it, together with the parent law "
    "the Related context describes when the document furthers one. The record metadata "
    "lists Indigenous legislators who sponsored it, from UIC's roster. Return only valid "
    "JSON. Rubric for gender_inclusive: " + GENDER_RUBRIC + " " + EVAL_RUBRICS + " "
    "For every answer give evidence: a verbatim span copied from the primary document or, "
    "when the answer rests on the parent law, from the Related context (empty string when "
    "the answer is No because nothing applies, or rests only on a sponsor). "
    "law_or_eo_carried_out lists ONLY statutes or executive orders this document carries "
    "out (implements, funds, reports implementation of); a bill creating its own program "
    "carries out nothing. other_lineage lists everything else it names: initiatives, "
    "plans, memorials, statutes it amends, companion or earlier bills. Copy names from "
    "the text; never invent."
)

REDERIVE_SCHEMA = {
    "gender_inclusive": {"answer": "Yes | No | Somewhat", "evidence": "verbatim span or ''"},
    "mechanisms": {"answer": "Yes | No", "evidence": "verbatim span or ''"},
    "prevention_efforts": {"answer": "Yes | No", "evidence": "verbatim span or ''"},
    "centering_indigenous_voices": {"answer": "Yes | No | Somewhat", "evidence": "verbatim span or ''"},
    "survivor_relative_input": {"answer": "Yes | No | Somewhat", "evidence": "verbatim span or ''"},
    "indigenous_representation": {"answer": "Yes | No | Somewhat", "evidence": "verbatim span or ''"},
    "categories": ["Taskforce | Day of Recognition | US Law Enforcement | Tribal Law Enforcement | Data Collection | MMIP Relatives"],
    "document_type": "bill | resolution | executive_order | proclamation | press_release | resource_page | plan | report | other",
    "law_or_eo_carried_out": [{"name": "string", "cite": "string", "evidence": "verbatim span"}],
    "other_lineage": ["string"],
}

CLAIMCHECK_SYSTEM = (
    "You fact-check a draft analysis against its sources: the primary document, the "
    "related context, and the record metadata (bill number, session, status and sponsor "
    "details from LegiScan and the tracker's Indigenous sponsor list). All three are "
    "valid sources. Split the draft summary, pros and cons into atomic claims and give "
    "each a type. 'fact': it states something about the document, its sponsors, its "
    "status or a parent law. 'absence': it says the document does not contain, require "
    "or fund something. 'judgment': an opinion or evaluation with nothing to look up "
    "(for example 'this is a strong step' or 'this may limit community guidance'). A "
    "claim that says what the document or a parent law requires, creates, funds, "
    "implements, amends or mandates, who sponsored it, or that gives a number or date "
    "is a fact even when it also draws a conclusion ('ensures', 'centers', 'limits'): "
    "check it as a fact, never as a judgment. Verdicts. For a fact: supported (stated in a source; copy a verbatim span), "
    "unsupported (in no source) or contradicted (a source says otherwise). For an "
    "absence: read the whole primary document; supported if the thing really is not "
    "there (evidence is ''), contradicted if it is there (copy the passage that shows "
    "it). For a judgment: verdict opinion. Be strict about facts: a plausible fact no "
    "source states is unsupported. Copy evidence exactly, with no commentary of your "
    "own. Return only valid JSON."
)

CLAIMCHECK_SCHEMA = {
    "claims": [
        {
            "where": "summary | pro | con",
            "claim": "string",
            "type": "fact | absence | judgment",
            "verdict": "supported | unsupported | contradicted | opinion",
            "evidence": "verbatim span or ''",
        }
    ]
}


# Record facts the drafter was given besides the document text. LegiScan fields are
# deterministic; for other URLs they were read off the page by a model, so only the
# roster-based Indigenous sponsorship counts as a source there.
_METADATA_FIELDS = (
    "State",
    "Name",
    "Bill Number",
    "Session",
    "Status",
    "Progression",
    "Chamber",
    "Chamber Details",
    "Last Update",
    "Sponsors of the Legislation",
    "Indigenous Sponsorship",
)


def record_metadata(staged: dict[str, Any]) -> str:
    data = staged.get("bill_data") or {}
    from_legiscan = "legiscan.com" in str(staged.get("url") or "").lower()
    fields = _METADATA_FIELDS if from_legiscan else ("Indigenous Sponsorship",)
    return "\n".join(f"{name}: {data[name]}" for name in fields if str(data.get(name) or "").strip())


def _clip(text: str, limit: int) -> tuple[str, bool]:
    text = text or ""
    if len(text) <= limit:
        return text, False
    return text[:limit] + "\n[... truncated for context window ...]", True


_STAFF_PATTERNS: list[tuple[re.Pattern, str]] | None = None


def _staff_patterns() -> list[tuple[re.Pattern, str]]:
    """UIC's Indigenous database as name patterns (first name, optional middle initials, last)."""
    global _STAFF_PATTERNS
    if _STAFF_PATTERNS is None:
        records: list[dict] = []
        try:
            from indigenous_database import IndigenousDatabase

            db = IndigenousDatabase()
            if db.load_from_disk():
                records = db.database
        except Exception:  # noqa: BLE001 - no database means no note, never a failed record
            records = []
        out = []
        for rec in records:
            parts = str(rec.get("name") or "").split()
            if len(parts) < 2:
                continue
            last = re.sub(r"^(?:[A-Z]\.\s+)+", "", " ".join(parts[1:]))
            pat = re.compile(rf"\b{re.escape(parts[0])}\s+(?:[A-Z]\.?\s+)*{re.escape(last)}\b")
            eth = str(rec.get("ethnicity") or "").strip()
            label = f"{rec['name']} ({eth})" if eth and eth.upper() != "N/A" else str(rec["name"])
            out.append((pat, label))
        _STAFF_PATTERNS = out
    return _STAFF_PATTERNS


def named_indigenous_people(text: str) -> str:
    hits = [label for pat, label in _staff_patterns() if pat.search(text or "")]
    return "; ".join(dict.fromkeys(hits))


def sponsor_note(staged: dict[str, Any], primary: str = "") -> str:
    """Indigenous sponsors for bills; for other documents (press releases), the people the
    text names who are in UIC's Indigenous database, so identity is never guessed."""
    note = str((staged.get("bill_data") or {}).get("Indigenous Sponsorship") or "").strip()
    if note or not primary or "legiscan.com" in str(staged.get("url") or ""):
        return note
    staff = named_indigenous_people(primary)
    return f"named in the document and listed in UIC's Indigenous database: {staff}" if staff else ""


def build_rederive_user(
    primary: str, related: str, *, primary_limit: int, related_limit: int = 24000, sponsors: str = ""
):
    p, p_cut = _clip(primary, primary_limit)
    r, _ = _clip(related, related_limit)
    user = f"Primary document:\n{p}\n"
    if r.strip():
        user += f"\nRelated context (the parent law or program, if any):\n{r}\n"
    user += f"\nRecord metadata:\nIndigenous sponsors: {sponsors.strip() or 'None identified'}\n"
    return user, p_cut


def build_claimcheck_user(staged: dict[str, Any], primary: str, related: str, *, primary_limit: int):
    p, p_cut = _clip(primary, primary_limit)
    r, _ = _clip(related, 24000)
    compiled = staged.get("compiled") or {}
    draft = (
        f"Summary:\n{compiled.get('chat_summary') or ''}\n\n"
        f"Pros:\n{compiled.get('uic_pros') or ''}\n\nCons:\n{compiled.get('uic_cons') or ''}"
    )
    user = f"Primary document:\n{p}\n"
    if r.strip():
        user += f"\nRelated context:\n{r}\n"
    meta = record_metadata(staged)
    if meta:
        user += f"\nRecord metadata:\n{meta}\n"
    user += f"\nDraft analysis to check:\n{draft}\n"
    return user, p_cut


def parse_rederive(raw: dict[str, Any], source: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in EVAL_FIELDS:
        cell = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(cell, dict):
            answer, evidence = cell.get("answer"), str(cell.get("evidence") or "")
        else:
            answer, evidence = cell, ""
        out[key] = {
            "answer": normalize_answer(answer),
            "evidence": evidence,
            "evidence_anchored": evidence_anchored(evidence, source),
        }
    cats = raw.get("categories") if isinstance(raw, dict) else []
    out["categories"] = [str(c).strip() for c in cats or [] if str(c).strip()] if isinstance(cats, list) else []
    out["document_type"] = str((raw or {}).get("document_type") or "other").strip().lower()
    laws = (raw or {}).get("law_or_eo_carried_out") or []
    out["law_or_eo_carried_out"] = [l for l in laws if isinstance(l, (dict, str))]
    other = (raw or {}).get("other_lineage") or []
    out["other_lineage"] = [str(o) for o in other if str(o).strip()] if isinstance(other, list) else []
    return out


_ABSENCE = re.compile(
    r"\b(does not|do not|doesn't|did not|is not|are not|no|not|never|neither|nor|lacks?|lacking|"
    r"without|absent|omits?|fails? to)\b",
    re.I,
)


_PLAIN_ABSENCE = re.compile(
    r"\b(does not|do not|doesn't|did not|is not|are not|lacks?|contains no|includes no|there is no)\b",
    re.I,
)


def _words(text: str) -> str:
    """Words only, space-padded, so punctuation differences don't break a real quote."""
    from quote_repair import normalize_for_match

    return " " + " ".join(re.findall(r"[^\W_]+", normalize_for_match(text))) + " "


def evidence_anchored(evidence: str, source: str) -> bool:
    """Evidence often stitches several quotes with '...'; every fragment must be in the source."""
    from analysis_validator import quote_in_source

    fragments = [f.strip(" .;,\"'") for f in re.split(r"\s*(?:\.\.\.|…)\s*", evidence or "")]
    source_words = _words(source)
    long = [f for f in fragments if len(f) >= 12]
    if long:
        return all(_words(f) in source_words or quote_in_source(f, source) for f in long)
    # Only short quotes (a bill number, say): exact words, and more than one of them.
    short = [_words(f) for f in fragments if len(_words(f).split()) >= 2]
    return bool(short) and all(f in source_words for f in short)


_CITATIONS = (
    re.compile(r"Executive Order\s+(?:No\.\s*)?\d+", re.I),
    re.compile(r"Pub(?:lic)?\.?\s*L(?:aw)?\.?\s*(?:No\.\s*)?\d+[-–]\d+", re.I),
    re.compile(r"§+\s*\d[\w.\-]*"),
    re.compile(r"\b\d+[A-Z]?(?:-\d+[A-Z]?(?:\.\d+)?){2,}\b"),
    re.compile(r"\b(?:[A-Z][\w'’]+\s+){1,6}Act\b"),
)
# Only verbs a citation alone can prove; "implements" or "funds" need more than a name.
_REFERENCE_VERB = re.compile(r"\b(referenc|cites?\b|citing|amend|names?\b|mention)\w*", re.I)


def citation_found(claim: str, source: str) -> bool:
    """A claim that only says the document references, cites or amends a named law,
    order or code section is supported when that citation appears in a source, even if the
    checker quoted it badly (2026-12-06: Savanna's Act, EO 14053 and 'AMENDS: 63I-2-236'
    were flagged though the text has them)."""
    if not _REFERENCE_VERB.search(claim or ""):
        return False
    cites = [m.group(0) for p in _CITATIONS for m in p.finditer(claim or "")]
    if not cites:
        return False
    src = _words(source)
    return all(_words(c).strip() and _words(c) in src for c in cites)


def parse_claimcheck(raw: dict[str, Any], source: str, *, truncated: bool = False) -> dict[str, Any]:
    """Apply the code-side rules to the model's verdicts.

    - A fact marked supported needs evidence that is really in a source.
    - An absence claim has nothing to quote; the model's check stands unless it only
      saw part of the document. The wording must actually be negative, so a positive
      claim cannot skip the quote requirement by calling itself an absence.
    - Opinions are recorded but not counted for or against the draft.
    """
    claims = []
    for c in (raw or {}).get("claims") or []:
        if not isinstance(c, dict):
            continue
        claim = str(c.get("claim") or "")
        evidence = str(c.get("evidence") or "")
        model_verdict = str(c.get("verdict") or "").strip().lower()
        negative = bool(_ABSENCE.search(claim))
        kind = str(c.get("type") or "").strip().lower()
        if kind not in ("fact", "absence", "judgment"):
            kind = "absence" if negative and not evidence.strip() else "fact"
        if kind == "absence" and not negative:
            kind = "fact"
        # "It does not ..." labelled as a fact still has nothing to quote.
        if kind == "fact" and not evidence.strip() and _PLAIN_ABSENCE.search(claim):
            kind = "absence"
        anchored = evidence_anchored(evidence, source)

        if model_verdict == "contradicted":
            verdict = "contradicted"
        elif kind == "judgment":
            verdict = "opinion"
        elif model_verdict != "supported":
            verdict = "unsupported"
        elif kind == "absence":
            verdict = "unsupported" if truncated else "supported"
        else:
            verdict = "supported" if anchored else "unsupported"
        cited = False
        if verdict == "unsupported" and kind == "fact" and citation_found(claim, source):
            verdict, cited = "supported", True
        claims.append(
            {
                "where": str(c.get("where") or ""),
                "claim": claim,
                "type": kind,
                "model_verdict": model_verdict,
                "verdict": verdict,
                "evidence": evidence,
                "evidence_anchored": anchored,
                "citation_found": cited,
            }
        )
    checked = [c for c in claims if c["verdict"] != "opinion"]
    supported = sum(1 for c in checked if c["verdict"] == "supported")
    return {
        "claims": claims,
        "n_claims": len(checked),
        "n_opinions": len(claims) - len(checked),
        "n_unsupported": len(checked) - supported,
        # A check that returned nothing at all is not a pass.
        "precision": (supported / len(checked)) if checked else (1.0 if claims else 0.0),
    }


# --- comparing draft / Qwen / Gemma --------------------------------------------


def draft_view(staged: dict[str, Any]) -> dict[str, Any]:
    c = staged.get("compiled") or {}
    instruments = c.get("authorizing_instruments") or []
    return {
        **{k: normalize_answer(c.get(f"{k}_eval")) for k in EVAL_FIELDS},
        "categories": [x.strip() for x in str(c.get("categories_eval") or "").split(",") if x.strip()],
        "document_type": str(c.get("document_type") or "other"),
        "law_or_eo": law_or_eo_set(i for i in instruments if i.get("kind") == "law_or_eo"),
        "other_lineage": [i.get("name", "") for i in instruments if i.get("kind") != "law_or_eo"],
    }


def rederive_view(score: dict[str, Any] | None) -> dict[str, Any] | None:
    if not score or score.get("status") != "ok":
        return None
    r = score["rederive"]
    return {
        **{k: r[k]["answer"] for k in EVAL_FIELDS},
        "categories": r.get("categories") or [],
        "document_type": r.get("document_type") or "other",
        "law_or_eo": law_or_eo_set(r.get("law_or_eo_carried_out") or []),
        "other_lineage": r.get("other_lineage") or [],
    }


AGREEMENT_FIELDS = (*EVAL_FIELDS, "document_type", "law_or_eo")


def discrepancies(
    staged: dict[str, Any], qwen: dict[str, Any] | None, gemma: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Every field where the Qwen re-derivation and Gemma disagree, with each side's evidence."""
    q, g = rederive_view(qwen), rederive_view(gemma)
    if q is None or g is None:
        return []
    out = []
    for field in AGREEMENT_FIELDS:
        qa, ga = q[field], g[field]
        if qa == ga:
            continue
        row = {"field": field, "qwen": _jsonable(qa), "gemma": _jsonable(ga), "draft": _jsonable(draft_view(staged)[field])}
        if field in EVAL_FIELDS:
            row["qwen_evidence"] = qwen["rederive"][field]["evidence"]
            row["gemma_evidence"] = gemma["rederive"][field]["evidence"]
        elif field == "law_or_eo":
            row["qwen_evidence"] = [l.get("evidence", "") if isinstance(l, dict) else "" for l in qwen["rederive"]["law_or_eo_carried_out"]]
            row["gemma_evidence"] = [l.get("evidence", "") if isinstance(l, dict) else "" for l in gemma["rederive"]["law_or_eo_carried_out"]]
        out.append(row)
    return out


def _jsonable(value: Any) -> Any:
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return value


# --- confidence and release gates ------------------------------------------------


@dataclass
class Confidence:
    score: float
    agreement: float
    claim_precision: float
    n_unsupported: int
    warning_penalty: float
    disagreeing_fields: list[str]


def record_confidence(
    staged: dict[str, Any], qwen: dict[str, Any] | None, gemma: dict[str, Any] | None
) -> Confidence:
    views = [draft_view(staged)] + [v for v in (rederive_view(qwen), rederive_view(gemma)) if v]
    disagreeing = [f for f in AGREEMENT_FIELDS if len({_freeze(v[f]) for v in views}) > 1]
    agreement = 1 - len(disagreeing) / len(AGREEMENT_FIELDS)
    checks = [s["claimcheck"] for s in (qwen, gemma) if s and s.get("status") == "ok"]
    precision = min((c["precision"] for c in checks), default=0.0)
    unsupported = max((c["n_unsupported"] for c in checks), default=0)
    warnings = [w for w in str((staged.get("compiled") or {}).get("validation_warnings") or "").split("; ") if w]
    penalty = min(0.2, 0.05 * len(warnings))
    score = round(0.6 * agreement + 0.4 * precision - penalty, 4)
    return Confidence(score, round(agreement, 4), round(precision, 4), unsupported, penalty, disagreeing)


def _freeze(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(sorted(str(v).lower() for v in value))
    return value


# --- second look: Indigenous representation asked on its own, quotes first --------

SECOND_LOOK_SYSTEM = (
    "You answer one question about a policy document. Return only valid JSON. Work in order: "
    "first copy every phrase from the document or Related context that could give a Tribe or "
    "Indigenous person or organization a seat, member, role or position; then say for each "
    "whether the document furthers it; then answer. " + REPRESENTATION_RUBRIC + " " + PARENT_RULE
)
SECOND_LOOK_SCHEMA = {"phrases": ["verbatim phrase"], "reasoning": "string", "answer": "Yes | No | Somewhat"}
SECOND_LOOK_PRIMARY_LIMIT = 90_000


def build_second_look_user(primary: str, related: str, *, primary_limit: int = SECOND_LOOK_PRIMARY_LIMIT):
    """(prompt, truncated)."""
    text = primary or ""
    return (
        f"Primary document:\n{text[:primary_limit]}\n\nRelated context:\n{related or '(none)'}",
        len(text) > primary_limit,
    )


def parse_second_look(raw: dict[str, Any], source: str) -> dict[str, Any]:
    """Only quotes really found in a source are shown to a reviewer."""
    raw = raw if isinstance(raw, dict) else {}
    phrases = [str(p).strip() for p in raw.get("phrases") or [] if str(p).strip()]
    quotes = [p for p in phrases if evidence_anchored(p, source)]
    return {
        "answer": normalize_answer(raw.get("answer")),
        "quotes": quotes[:5],
        "unverified_quotes": len(phrases) - len(quotes),
        "reasoning": str(raw.get("reasoning") or "")[:1500],
    }


def second_look_hold_reason(staged: dict[str, Any], second_look: dict[str, Any] | None) -> str:
    """"" when the draft's representation answer survives the second look."""
    draft = normalize_answer((staged.get("compiled") or {}).get("indigenous_representation_eval"))
    if draft is None:
        return ""
    look = (second_look or {}).get("second_look") or {}
    if (second_look or {}).get("status") != "ok" or not look.get("answer"):
        return "no second look on Indigenous representation"
    if look["answer"] != draft:
        return f"second look disagrees on Indigenous representation: draft {draft}, second look {look['answer']}"
    return ""


def eval_match_counts(staged: dict[str, Any], human: dict[str, Any]) -> tuple[int, int]:
    """(matches, scorable) for the draft's five Yes/No answers vs the human answers."""
    draft = draft_view(staged)
    matches = total = 0
    for key in EVAL_FIELDS:
        h = human.get(key)
        if h is None:
            continue
        total += 1
        matches += int(draft[key] == h)
    return matches, total


def hard_gate_reasons(
    item: dict[str, Any],
    staged: dict[str, Any] | None,
    qwen: dict[str, Any] | None,
    gemma: dict[str, Any] | None,
    *,
    human_edited: bool | None,
    second_look: dict[str, Any] | None = None,
) -> list[str]:
    """Phase 4 never-release rules. Any reason here holds the record for a person."""
    reasons: list[str] = []
    if item["record_id"] in RUSHIKA_RECORD_IDS | NO_URL_RECORD_IDS or item["role"] != "backlog":
        reasons.append("not in release pool (gold or excluded record)")
    if not staged or staged.get("status") != "ok":
        reasons.append(f"reanalysis failed: {(staged or {}).get('status', 'missing')}")
        return reasons
    compiled = staged.get("compiled") or {}
    warnings = str(compiled.get("validation_warnings") or "")
    if "quote not found" in warnings or "could not be anchored" in warnings:
        reasons.append("unanchored quote")
    if "verify_representation" in warnings:
        reasons.append("seat wording but Indigenous representation answered No")
    look_reason = second_look_hold_reason(staged, second_look)
    if look_reason:
        reasons.append(look_reason)
    if "narrative_conflict" in warnings:
        reasons.append("narrative conflict between pros/cons and evals")
    if any(f.get("status") == "not_identified" for f in compiled.get("parent_requirement_findings") or []):
        reasons.append("parent-law requirement not identified")
    if gemma is None or gemma.get("status") != "ok":
        reasons.append("no Gemma second-model check")
    if qwen is None or qwen.get("status") != "ok":
        reasons.append("no Qwen independent check")
    conf = record_confidence(staged, qwen, gemma)
    if conf.disagreeing_fields:
        reasons.append("model disagreement: " + ", ".join(conf.disagreeing_fields))
    if conf.n_unsupported:
        reasons.append(f"{conf.n_unsupported} unsupported/contradicted claim(s)")
    views = [v for v in (rederive_view(qwen), rederive_view(gemma)) if v]
    if any(v["document_type"] not in RELEASE_TYPES for v in views) or draft_view(staged)["document_type"] not in RELEASE_TYPES:
        reasons.append("document type not bill/resolution")
    rc = item.get("relevance_confidence")
    if rc is None or rc == "":
        reasons.append("relevance confidence missing")
    elif float(rc) < RELEVANCE_MIN:
        reasons.append(f"relevance confidence {float(rc):.2f} < {RELEVANCE_MIN}")
    if human_edited:
        reasons.append("human edit detected since automated draft")
    return reasons


def choose_threshold(records: list[dict[str, Any]]) -> float | None:
    """Lowest score t where every record scoring >= t meets the bar together:
    draft Yes/No answers match the human ≥95% and zero unsupported claims."""
    best = None
    for t in sorted({r["score"] for r in records}):
        above = [r for r in records if r["score"] >= t]
        if meets_bar(above):
            best = t if best is None else min(best, t)
    return best


def meets_bar(records: list[dict[str, Any]]) -> bool:
    if not records:
        return False
    matches = sum(r["eval_matches"] for r in records)
    total = sum(r["eval_total"] for r in records)
    if total == 0:
        return False
    return matches / total >= ACCURACY_BAR and sum(r["n_unsupported"] for r in records) == 0


# --- suggestions from gold disagreements ------------------------------------------


def suggest_fixes(gold_rows: list[dict[str, Any]]) -> list[str]:
    """Turn recurring model-vs-human misses on gold into concrete prompt/rule suggestions."""
    tallies: dict[tuple[str, str, str, str], int] = {}
    for row in gold_rows:
        human = row["human"]
        for model in ("draft", "qwen", "gemma"):
            view = row.get(model)
            if not view:
                continue
            for key in EVAL_FIELDS:
                h, m = human.get(key), view.get(key)
                if h is None or m is None or h == m:
                    continue
                tallies[(model, key, m, h)] = tallies.get((model, key, m, h), 0) + 1
    out = []
    for (model, key, said, human), n in sorted(tallies.items(), key=lambda kv: -kv[1]):
        if n < 2:
            continue
        label = {"draft": "Qwen draft", "qwen": "Qwen re-check", "gemma": "Gemma"}[model]
        out.append(
            f"{label} answered {key} = {said} where reviewers said {human} on {n} gold records: "
            + _FIX_HINT.get((key, said, human), "add a rubric example for this case to the prompt.")
        )
    return out


_FIX_HINT = {
    ("gender_inclusive", "Yes", "No"): "framing is still women-only; a passing mention of other people does not expand it.",
    ("gender_inclusive", "No", "Yes"): "Persons, People, Relatives and Two-Spirit framing all count as inclusive.",
    ("mechanisms", "Yes", "No"): "require a reporting, oversight or evaluation duty, or a report a resolution asks for; a parent law counts only under the parent rule.",
    ("mechanisms", "No", "Yes"): "list reporting-to-legislature and data-collection duties as mechanisms explicitly.",
    ("prevention_efforts", "Yes", "No"): "awareness days and general statements are not prevention; require training, a prevention charge or a concrete requested action.",
    ("prevention_efforts", "No", "Yes"): "count training and education mandates, prevention charges and concrete requested actions as prevention.",
}
