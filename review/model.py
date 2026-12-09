"""Pushback from UIC's AI model, one request at a time.

llama-server runs Qwen with one slot (``-np 1``), so requests wait in line: jobs are rows in
``model_jobs`` and a single worker thread runs them in order. A reviewer sees how many are
ahead of them. When the model is offline (planned maintenance marker, or it doesn't answer),
the answer can be recorded as "pushback pending"; a sweeper re-runs pending pushback once the
model is back, and the bill comes back to the same reviewer.

``REVIEW_MODEL=stub`` answers locally without touching the model (dev and tests).

``REVIEW_MODEL_PRIMARY=claude`` (the default) hands pushback to Claude Code on Austin's Mac:
the runner in ``deploy/review-claude-runner/`` polls ``claim_for_runner`` and posts the answer
back through ``complete_from_runner``. The local worker leaves those jobs alone unless the runner
is away, a job has waited ``REVIEW_CLAUDE_WAIT_SECONDS``, or Claude failed; then Qwen answers,
or, during the overnight answer check, the answer waits as "pushback pending". ``=qwen`` uses
Qwen only. Each model message records which model wrote it ("by").
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any

import requests

from review import config
from review.db import connect, iso, parse_iso, row, rows, transaction
from review.rules import RULES, prompt_rubric

logger = logging.getLogger(__name__)

_worker_lock = threading.Lock()
_wake = threading.Event()
_worker: threading.Thread | None = None
_sweeper: threading.Thread | None = None
_health: dict[str, Any] = {"at": 0.0, "ok": None, "reason": ""}
_HEALTH_TTL = 30.0
DOC_CHARS_FOR_MODEL = 24_000


class ModelOffline(Exception):
    pass


# --- availability ---------------------------------------------------------------------


def _base_url() -> str:
    import os

    return (os.getenv("LLM_BASE_URL") or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434/v1").rstrip("/")


def _model_name() -> str:
    import os

    return os.getenv("LLM_MODEL") or os.getenv("OLLAMA_MODEL") or "qwen2.5vl:32b"


def _api_key() -> str:
    import os

    return os.getenv("LLM_API_KEY") or os.getenv("OLLAMA_API_KEY") or "ollama"


def maintenance_reason() -> str:
    try:
        from llm.maintenance import active_maintenance

        m = active_maintenance()
    except Exception:  # noqa: BLE001
        m = None
    return (m or {}).get("reason", "") if m else ""


def status(force: bool = False) -> dict[str, Any]:
    """{"online": bool, "reason": str, "planned": bool} — cached for 30 seconds. ``planned`` is
    the overnight answer check's maintenance marker (deploy/overnight_eval.sh), so reviewers
    can be told why rather than just "offline"."""
    if config.model_mode() == "stub":
        import os

        flag = (os.getenv("REVIEW_MODEL_STUB_OFFLINE") or "").lower()
        offline = flag in ("1", "true", "yes", "planned")
        return {"online": not offline, "reason": "stub offline" if offline else "", "planned": flag == "planned", "provider": config.model_primary()}
    if config.model_primary() == "claude" and runner_alive():
        # Claude on the Mac answers even while Qwen is busy with the overnight check.
        return {"online": True, "reason": "", "planned": False, "provider": "claude"}
    planned = maintenance_reason()
    if planned:
        return {"online": False, "reason": planned, "planned": True, "provider": "qwen"}
    now = time.time()
    if not force and _health["ok"] is not None and now - _health["at"] < _HEALTH_TTL:
        return {"online": bool(_health["ok"]), "reason": _health["reason"], "planned": False, "provider": "qwen"}
    ok, reason = True, ""
    try:
        resp = requests.get(f"{_base_url()}/models", headers={"Authorization": f"Bearer {_api_key()}"}, timeout=6)
        ok = resp.status_code == 200
        reason = "" if ok else f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        ok, reason = False, type(exc).__name__
    _health.update(at=now, ok=ok, reason=reason)
    return {"online": ok, "reason": reason, "planned": False, "provider": "qwen"}


# --- prompt ---------------------------------------------------------------------------


SYSTEM = (
    "You are UIC's AI model, checking one reviewer's answer for Urban Indigenous Collective's "
    "MMIP Policy Tracker. A reviewer's answer disagrees with the draft answer. Push back once, "
    "kindly and plainly: say which answer you'd give and why, using UIC's rule and the "
    "document's own words. Two to four short sentences, no lists, no headings. Never invent "
    "text the document doesn't contain. Return only JSON."
)


def build_messages(answer: dict[str, Any], item: dict[str, Any], *, reply: str | None = None) -> list[dict[str, str]]:
    wave = answer["wave"]
    rule = RULES[wave]
    quotes = "\n".join(
        f"{i + 1}. \"{(q.get('pre') or '')}{q.get('mark') or ''}{(q.get('post') or '')}\""
        for i, q in enumerate(item.get("quotes") or [])
    ) or "(none)"
    doc = (item.get("text") or "")[:DOC_CHARS_FOR_MODEL] or "(full text not saved; use the focus quotes)"
    user = (
        f"Question: {rule['title']}: {rule['question']}\n"
        f"Allowed answers: {', '.join(t for t in ('Yes', 'Somewhat', 'No') if t in rule['lines'])}\n\n"
        f"UIC's rule:\n{prompt_rubric(wave)}\n\n"
        f"Document: {item.get('billId')} ({item.get('place')}): {item.get('title')}\n"
        f"Focus quotes:\n{quotes}\n\nDocument text (may be cut short):\n{doc}\n\n"
        f"Draft answer: {answer['draft_answer']}\n"
        f"Reviewer's answer: {answer['first_answer']}\n"
        f"Reviewer's reason: {answer['why'] or '(none given)'}\n"
    )
    schema = '{"message": "your pushback", "rule_line": "Yes | Somewhat | No", "quote": 1}'
    messages = [{"role": "system", "content": SYSTEM}]
    if reply is None:
        messages.append({"role": "user", "content": user + f"\nStart with \"I'd answer {answer['draft_answer']}.\" Reply as JSON: {schema}"})
    else:
        exchange = json.loads(answer.get("exchange") or "[]")
        prior = "\n".join(f"{'Reviewer' if m['who'] == 'you' else 'You'}: {m['text']}" for m in exchange)
        messages.append(
            {
                "role": "user",
                "content": user
                + f"\nThe exchange so far:\n{prior}\n\nThe reviewer replied once more. Answer their reply directly; "
                "you may agree if they have a point under the rule as written. If they think the rule itself is wrong, "
                f"tell them they can keep their answer and propose a rule change. Reply as JSON: {schema}",
            }
        )
    return messages


def parse_reply(raw: str, draft: str, n_quotes: int) -> dict[str, Any]:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    data: dict[str, Any] = {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                data = json.loads(m.group(0))
            except json.JSONDecodeError:
                data = {}
    message = str(data.get("message") or "").strip() or re.sub(r"\s+", " ", text)[:900]
    line = str(data.get("rule_line") or draft).strip().capitalize()
    if line not in ("Yes", "Somewhat", "No"):
        line = draft
    try:
        quote = int(data.get("quote") or 1)
    except (TypeError, ValueError):
        quote = 1
    quote = min(max(1, quote), max(1, n_quotes))
    return {"text": message[:1500], "ruleLine": line, "quote": quote if n_quotes else None}


def _call_live(messages: list[dict[str, str]]) -> str:
    import os

    body: dict[str, Any] = {
        "model": _model_name(),
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 600,
        "response_format": {"type": "json_object"},
    }
    if (os.getenv("LLM_REASONING") or "").lower() == "off":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    try:
        resp = requests.post(
            f"{_base_url()}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {_api_key()}"},
            timeout=config.model_timeout_seconds(),
        )
    except requests.RequestException as exc:
        raise ModelOffline(type(exc).__name__) from exc
    if resp.status_code in (502, 503, 504) or resp.status_code == 404:
        raise ModelOffline(f"HTTP {resp.status_code}")
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"] or ""


PUSHBACK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "message": {"type": "string"},
        "rule_line": {"type": "string", "enum": ["Yes", "Somewhat", "No"]},
        "quote": {"type": "integer"},
    },
    "required": ["message", "rule_line", "quote"],
    "additionalProperties": False,
}


def _call_stub(answer: dict[str, Any], item: dict[str, Any], reply: str | None) -> str:
    delay = config.stub_delay_seconds()
    if delay and not config.model_sync():
        time.sleep(delay)
    draft = answer["draft_answer"]
    line = RULES[answer["wave"]]["lines"].get(draft, "")
    quote = (item.get("quotes") or [{}])[0].get("mark", "")
    if reply is None:
        msg = (
            f"I'd answer {draft}. The focus quote says “{quote}”, and the rule's {draft} line reads: "
            f"{line} (Stub reply: UIC's AI model isn't called in dev.)"
        )
    else:
        msg = (
            f"I still read it as {draft} under the rule as written. If you think the rule itself is wrong, "
            "keep your answer and propose a rule change. (Stub reply.)"
        )
    return json.dumps({"message": msg, "rule_line": draft, "quote": 1})


# --- Claude runner on the Mac ----------------------------------------------------------

_RUNNER_SEEN = "claude_runner_seen"


def runner_alive() -> bool:
    with connect() as conn:
        r = row(conn, "SELECT value FROM meta WHERE key = ?", (_RUNNER_SEEN,))
    try:
        return bool(r) and time.time() - float(r["value"]) < config.runner_stale_seconds()
    except ValueError:
        return False


def _reply_text(answer: dict[str, Any], kind: str) -> str | None:
    if kind != "reply":
        return None
    mine = [m for m in json.loads(answer["exchange"] or "[]") if m["who"] == "you"]
    return mine[-1]["text"] if mine else ""


def claim_for_runner() -> dict[str, Any] | None:
    """The Mac runner checks in: hand it the oldest job Claude should answer, or None."""
    from review import waves

    while True:
        with transaction() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_RUNNER_SEEN, str(time.time())),
            )
            if config.model_primary() != "claude" or config.model_mode() == "stub":
                return None
            j = row(conn, "SELECT * FROM model_jobs WHERE status = 'queued' AND fallback = 0 ORDER BY id LIMIT 1")
            if not j:
                return None
            conn.execute("UPDATE model_jobs SET status = 'running', via = 'claude', started_at = ? WHERE id = ?", (iso(), j["id"]))
            answer = row(conn, "SELECT * FROM answers WHERE id = ?", (j["answer_id"],))
        item = waves.item_by_id(answer["item_id"]) if answer else None
        if not answer or not item or answer["status"] in ("undone", "recorded"):
            _finish(j["id"], "failed", "answer or bill no longer open")
            continue
        messages = build_messages(answer, item, reply=_reply_text(answer, j["kind"]))
        return {
            "jobId": j["id"],
            "system": "\n\n".join(x["content"] for x in messages if x["role"] == "system"),
            "prompt": "\n\n".join(x["content"] for x in messages if x["role"] != "system"),
            "schema": PUSHBACK_SCHEMA,
            "model": config.claude_model(),
            "effort": config.claude_effort(),
        }


def complete_from_runner(job_id: int, raw: str | None, error: str | None) -> bool:
    """The runner's answer for a job it took. An error sends the job to Qwen. False: not its job."""
    from review import waves

    with transaction() as conn:
        j = row(conn, "SELECT * FROM model_jobs WHERE id = ?", (job_id,))
        if not j or j["status"] != "running" or j.get("via") != "claude":
            return False
        if error or not (raw or "").strip():
            conn.execute(
                "UPDATE model_jobs SET status = 'queued', fallback = 1, via = NULL, error = ? WHERE id = ?",
                (f"claude: {(error or 'empty reply')[:200]}", job_id),
            )
            _wake.set()
            return True
        answer = row(conn, "SELECT * FROM answers WHERE id = ?", (j["answer_id"],))
    item = waves.item_by_id(answer["item_id"]) if answer else None
    if not answer or not item:
        _finish(job_id, "failed", "answer or bill no longer open")
        return True
    _store(j, answer, item, raw or "", by=config.claude_model())
    return True


def _pick_local_job(conn) -> dict[str, Any] | None:
    """The job the server's own worker should answer now (stub or Qwen)."""
    if config.model_mode() == "stub" or config.model_primary() != "claude":
        return row(conn, "SELECT * FROM model_jobs WHERE status = 'queued' ORDER BY id LIMIT 1")
    now = time.time()
    # A job the runner took and never answered goes to Qwen.
    for j in rows(conn, "SELECT id, started_at FROM model_jobs WHERE status = 'running' AND via = 'claude'"):
        started = parse_iso(j["started_at"])
        if started and now - started.timestamp() > config.claude_job_timeout_seconds():
            conn.execute(
                "UPDATE model_jobs SET status = 'queued', fallback = 1, via = NULL, error = 'claude: no answer in time' WHERE id = ?",
                (j["id"],),
            )
    seen = row(conn, "SELECT value FROM meta WHERE key = ?", (_RUNNER_SEEN,))
    try:
        alive = bool(seen) and now - float(seen["value"]) < config.runner_stale_seconds()
    except ValueError:
        alive = False
    for j in rows(conn, "SELECT * FROM model_jobs WHERE status = 'queued' ORDER BY id"):
        created = parse_iso(j["created_at"])
        waited = now - created.timestamp() if created else 0
        if j.get("fallback") or not alive or waited > config.claude_wait_seconds():
            return j
    return None


# --- jobs -----------------------------------------------------------------------------


def enqueue(answer_id: int, kind: str) -> int:
    with transaction() as conn:
        cur = conn.execute(
            "INSERT INTO model_jobs(answer_id, kind, status, created_at) VALUES (?, ?, 'queued', ?)",
            (answer_id, kind, iso()),
        )
        job_id = int(cur.lastrowid)
    if config.model_sync():
        run_next()
    else:
        _ensure_worker()
        _wake.set()
    return job_id


def queue_position(job_id: int) -> int:
    """How many jobs are ahead of this one (running or queued earlier)."""
    with connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM model_jobs WHERE id < ? AND status IN ('queued', 'running')", (job_id,)
            ).fetchone()[0]
        )


def job(job_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return row(conn, "SELECT * FROM model_jobs WHERE id = ?", (job_id,))


def latest_job(answer_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return row(conn, "SELECT * FROM model_jobs WHERE answer_id = ? ORDER BY id DESC LIMIT 1", (answer_id,))


def run_next() -> bool:
    """Answer the next job this server should answer itself (stub or Qwen). False: nothing to do."""
    from review import waves

    with transaction() as conn:
        j = _pick_local_job(conn)
        if not j:
            return False
        conn.execute("UPDATE model_jobs SET status = 'running', via = NULL, started_at = ? WHERE id = ?", (iso(), j["id"]))
        answer = row(conn, "SELECT * FROM answers WHERE id = ?", (j["answer_id"],))
    item = waves.item_by_id(answer["item_id"]) if answer else None
    if not answer or not item or answer["status"] in ("undone", "recorded"):
        _finish(j["id"], "failed", "answer or bill no longer open")
        return True
    reply = _reply_text(answer, j["kind"])
    try:
        if config.model_mode() == "stub":
            if not status()["online"]:
                raise ModelOffline("stub offline")
            raw, by = _call_stub(answer, item, reply), "stub"
        else:
            if config.model_primary() == "claude":
                planned = maintenance_reason()
                if planned:
                    # Qwen is busy with the overnight answer check: wait rather than jump its queue.
                    raise ModelOffline(planned)
            raw, by = _call_live(build_messages(answer, item, reply=reply)), _model_name()
    except ModelOffline as exc:
        _health.update(at=time.time(), ok=False, reason=str(exc))
        _finish(j["id"], "offline", str(exc))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception("review: model job %s failed", j["id"])
        _finish(j["id"], "failed", type(exc).__name__)
        return True
    _store(j, answer, item, raw, by=by)
    return True


def _store(j: dict[str, Any], answer: dict[str, Any], item: dict[str, Any], raw: str, *, by: str) -> None:
    """Add the model's message to the exchange and close the job."""
    parsed = parse_reply(raw, answer["draft_answer"], len(item.get("quotes") or []))
    with transaction() as conn:
        current = row(conn, "SELECT status, exchange FROM answers WHERE id = ?", (answer["id"],))
        exchange = json.loads((current or {}).get("exchange") or "[]")
        exchange.append({"who": "model", "text": parsed["text"], "ruleLine": parsed["ruleLine"], "quote": parsed["quote"], "by": by, "at": iso()})
        new_status = "ready" if current and current["status"] == "pending" else (current or {}).get("status", "open")
        conn.execute(
            "UPDATE answers SET exchange = ?, status = ?, updated_at = ? WHERE id = ?",
            (json.dumps(exchange), new_status, iso(), answer["id"]),
        )
        conn.execute("UPDATE model_jobs SET status = 'done', finished_at = ? WHERE id = ?", (iso(), j["id"]))


def _finish(job_id: int, status_: str, error: str) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE model_jobs SET status = ?, error = ?, finished_at = ? WHERE id = ?", (status_, error[:300], iso(), job_id)
        )


def _worker_loop() -> None:
    while True:
        try:
            while run_next():
                pass
        except Exception:  # noqa: BLE001
            logger.exception("review: model worker error")
        _wake.wait(timeout=5)
        _wake.clear()


def sweep_pending() -> int:
    """Queue pushback for answers recorded while the model was offline. Returns how many."""
    if not status()["online"]:
        return 0
    queued = 0
    with connect() as conn:
        pending = rows(
            conn,
            "SELECT a.id FROM answers a WHERE a.status = 'pending' AND NOT EXISTS ("
            "SELECT 1 FROM model_jobs j WHERE j.answer_id = a.id AND j.status IN ('queued', 'running'))",
        )
    for p in pending:
        enqueue(p["id"], "pushback")
        queued += 1
    return queued


def _sweeper_loop() -> None:
    while True:
        time.sleep(60)
        try:
            sweep_pending()
        except Exception:  # noqa: BLE001
            logger.exception("review: pending pushback sweep failed")


def _ensure_worker() -> None:
    global _worker, _sweeper
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            # Jobs left 'running' by a restart go back in line.
            with transaction() as conn:
                conn.execute("UPDATE model_jobs SET status = 'queued', via = NULL WHERE status = 'running'")
            _worker = threading.Thread(target=_worker_loop, name="review-model", daemon=True)
            _worker.start()
        if _sweeper is None or not _sweeper.is_alive():
            _sweeper = threading.Thread(target=_sweeper_loop, name="review-pending", daemon=True)
            _sweeper.start()


def start_background() -> None:
    if not config.model_sync():
        _ensure_worker()
