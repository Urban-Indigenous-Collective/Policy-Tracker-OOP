import logging
import os
from typing import Any, Optional

from pyairtable import Api, Table
from urllib3.exceptions import ReadTimeoutError
from urllib3.util.retry import Retry

import airtable_pace
import automated_baseline
from airtable_coercion import coerce_bill_fields
from airtable_fields import (
    BILL_OVERVIEW_FIELD,
    BILL_OVERVIEW_LINK_FIELD,
    LIVE_REVIEW_STATUS_FIELD,
    REVIEW_STATUS_APPROVED,
    REVIEW_STATUS_LIVE,
    REVIEW_STATUS_PENDING,
    REVIEW_STATUS_REJECTED,
    REVIEW_STATUS_SEND_BACK,
)

logger = logging.getLogger(__name__)

# (connect, read) seconds. A request Airtable never answers must fail, not hang.
AIRTABLE_TIMEOUT = (10, 60)


def _escape_formula_value(value: str) -> str:
    return str(value).replace("'", "\\'")


class _NoResendRetry(Retry):
    """Never re-send a write whose reply timed out: Airtable may already have applied it."""

    def increment(self, method=None, url=None, response=None, error=None, *args, **kwargs):
        if isinstance(error, ReadTimeoutError) and str(method).upper() not in ("GET", "HEAD"):
            raise error
        return super().increment(method, url, response, error, *args, **kwargs)


def airtable_retry_strategy(total: int | None = None):
    """Backoff that respects Airtable's 5 req/s cap instead of hammering 429s.

    pyairtable's default is 5 retries at backoff_factor=0.1 (~3s total), which
    turns one 429 into a burst and then raises MaxRetryError.
    """
    return _NoResendRetry(
        status_forcelist=(429, 500, 502, 503, 504),
        backoff_factor=float(os.getenv("AIRTABLE_RETRY_BACKOFF", "2")),
        total=int(os.getenv("AIRTABLE_RETRY_TOTAL", "6")) if total is None else total,
        allowed_methods=None,
    )


def is_airtable_rate_limit_error(exc: BaseException | None) -> bool:
    """True when Airtable/urllib3 exhausted retries on HTTP 429."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = f"{type(current).__name__} {current}".lower()
        if (
            "429" in text
            or "too many 429" in text
            or "public_api_billing_limit_exceeded" in text
            or "billing plan limit" in text
        ):
            return True
        reason = getattr(current, "reason", None)
        if isinstance(reason, BaseException):
            current = reason
            continue
        current = current.__cause__ or current.__context__
    return False


class PacedApi(Api):
    """Api whose every HTTP call (tables, pagination, webhooks, meta) waits on the shared pace
    and gives up after ``timeout``.

    pyairtable (3.4.2) stores ``timeout`` but never passes it to the session, so it is
    applied here.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("timeout", AIRTABLE_TIMEOUT)
        super().__init__(*args, **kwargs)
        send = self.session.request

        def request_with_timeout(method, url, *a, **kw):
            if kw.get("timeout") is None:
                kw["timeout"] = self.timeout
            return send(method, url, *a, **kw)

        self.session.request = request_with_timeout

    def request(self, method: str, url: str, *args, **kwargs) -> Any:
        if airtable_pace.pace_enabled():
            airtable_pace.wait_turn()
        return super().request(method, url, *args, **kwargs)


class AirtableClient:
    """Read/write client for Main v3 (live) and Pending review tables."""

    def __init__(self, *, retry_total: int | None = None):
        """``retry_total`` overrides ``AIRTABLE_RETRY_TOTAL`` (request paths that must fail fast)."""
        api_key = os.getenv("AIRTABLE_API_KEY")
        base_id = os.getenv("AIRTABLE_BASE_ID")
        live_table_name = os.getenv("AIRTABLE_TABLE", "Main v3")
        pending_table_name = os.getenv("AIRTABLE_PENDING_TABLE", "Pending")

        if not api_key or not base_id:
            raise ValueError("AIRTABLE_API_KEY and AIRTABLE_BASE_ID must be set")

        # One Api/session for both tables so retries share backoff instead of
        # two independent clients doubling 429 traffic.
        self.api = PacedApi(
            api_key,
            timeout=AIRTABLE_TIMEOUT,
            retry_strategy=airtable_retry_strategy(retry_total),
        )
        self.live_table = self.api.table(base_id, live_table_name)
        self.pending_table = self.api.table(base_id, pending_table_name)
        self.live_table_name = live_table_name
        self.pending_table_name = pending_table_name

    # --- Legacy duplicate check (Main v3) ---

    def check_url_in_airtable(self, url, category=BILL_OVERVIEW_LINK_FIELD):
        formula = f"{{{category}}} = '{_escape_formula_value(url)}'"
        records = self.live_table.all(formula=formula)
        if records:
            return True, records[0]["fields"]
        return False, None

    def url_exists_anywhere(self, url: str) -> bool:
        """Check Pending and Main v3 for a bill overview URL."""
        escaped = _escape_formula_value(url)
        checks = [
            (self.live_table, BILL_OVERVIEW_LINK_FIELD),
            (self.pending_table, BILL_OVERVIEW_LINK_FIELD),
            (self.live_table, BILL_OVERVIEW_FIELD),
        ]
        for table, field in checks:
            formula = f"{{{field}}} = '{escaped}'"
            try:
                if table.all(formula=formula):
                    return True
            except Exception as exc:
                logger.warning("Airtable lookup failed for field %s: %s", field, exc)
        return False

    def find_by_url(self, table: Table, url: str, field: str = BILL_OVERVIEW_LINK_FIELD) -> Optional[dict]:
        escaped = _escape_formula_value(url)
        formula = f"{{{field}}} = '{escaped}'"
        try:
            records = table.all(formula=formula)
        except Exception as exc:
            logger.warning("Airtable find_by_url failed for field %s: %s", field, exc)
            return None
        return records[0] if records else None

    def find_by_named_law(
        self,
        law_name: str,
        *,
        state: str | None = None,
    ) -> list[dict]:
        """Find Live rows whose Name or Summary mentions a named law.

        G6: Pending rows are never searched here. Reading an unreviewed AI draft's
        summary back in as if it were the authoritative text of the law it merely
        mentions was the poisoning loop this fixes — only the (human-reviewed) Live
        table is queried.

        G5: when ``state`` is given, also match ``National``/``US`` rows so a state
        bill citing a federal law (e.g. a state bill citing Savanna's Act) still finds
        the national record instead of being filtered out by its own state code.
        """
        name = (law_name or "").strip()
        if not name:
            return []
        escaped = _escape_formula_value(name)
        name_sum = f"OR(FIND('{escaped}', {{Name}}&''), FIND('{escaped}', {{Summary}}&''))"
        state_code = (state or "").strip().upper()
        if state_code:
            state_values = sorted({state_code, "NATIONAL", "US"})
            state_or = "OR(" + ", ".join(
                f"{{State}}='{_escape_formula_value(v)}'" for v in state_values
            ) + ")"
            formula = f"AND({state_or}, {name_sum})"
        else:
            formula = name_sum
        try:
            rows = self.live_table.all(formula=formula)
        except Exception as exc:
            logger.warning("Airtable find_by_named_law failed for %s: %s", name, exc)
            return []
        out: list[dict] = []
        seen: set[str] = set()
        for row in rows:
            rid = row.get("id") or ""
            if rid in seen:
                continue
            seen.add(rid)
            out.append(row)
        return out

    # --- CRUD ---

    def create_record(self, table: Table, fields: dict[str, Any]) -> dict:
        return table.create(fields)

    def update_record(self, table: Table, record_id: str, fields: dict[str, Any]) -> dict:
        return table.update(record_id, fields)

    def delete_record(self, table: Table, record_id: str) -> None:
        table.delete(record_id)

    def list_by_status(self, table: Table, status_field: str, status_value: str) -> list[dict]:
        formula = f"{{{status_field}}} = '{_escape_formula_value(status_value)}'"
        return table.all(formula=formula)

    # --- Pending workflow helpers ---

    def list_pending_approved(self) -> list[dict]:
        return self.list_by_status(self.pending_table, "Review Status", REVIEW_STATUS_APPROVED)

    def list_pending_rejected(self) -> list[dict]:
        return self.list_by_status(self.pending_table, "Review Status", REVIEW_STATUS_REJECTED)

    def list_pending_for_refresh(self) -> list[dict]:
        """Pending rows eligible for legislative status refresh (excludes Rejected)."""
        records = self.pending_table.all()
        return [
            record
            for record in records
            if (record.get("fields") or {}).get("Review Status") != REVIEW_STATUS_REJECTED
        ]

    def list_live_send_back(self) -> list[dict]:
        return self.list_by_status(self.live_table, LIVE_REVIEW_STATUS_FIELD, REVIEW_STATUS_SEND_BACK)

    def create_pending_record(
        self,
        bill_data: dict[str, Any],
        source: str,
        relevance_confidence: float,
        relevance_rationale: str,
        discovered_on: str,
    ) -> dict:
        # Pending mirrors Main v3 (Name, Bill Overview (Link), …). parse_bill_object
        # already emits those; coerce also remaps any legacy Title/Bill Overview keys
        # and turns Categories into a multiple-select list (string values 422).
        fields = coerce_bill_fields(bill_data)
        if not fields.get("Categories"):
            fields.pop("Categories", None)
        fields.update(
            {
                "Review Status": REVIEW_STATUS_PENDING,
                "Source": source,
                "Relevance Confidence": relevance_confidence,
                "Relevance Rationale": relevance_rationale,
                "Discovered On": discovered_on,
            }
        )
        # Keep discovery metadata that coerce_bill_fields intentionally omits from
        # the mirrored bill column set when present on bill_data.
        if "Validation Warnings" in bill_data and "Validation Warnings" not in fields:
            fields["Validation Warnings"] = bill_data.get("Validation Warnings") or ""
        created = self.create_record(self.pending_table, fields)
        # Freeze the automated output before a reviewer can edit it (never raises).
        automated_baseline.record_pending_creation(
            created,
            fields,
            source=source,
            relevance_confidence=relevance_confidence,
            discovered_on=discovered_on,
        )
        return created

    def create_live_record(self, fields: dict[str, Any]) -> dict:
        """Create a Main v3 row. Caller must already map Pending→Live names (Title→Name)."""
        # Do not re-filter through legacy Pending Title fields — that reintroduces Title and 422s.
        live_fields = {
            key: value
            for key, value in fields.items()
            if key not in ("Source", "Discovered On", "Title", "Bill Overview", "Sponsors", "Gender Inclusive Explanation")
            and value not in (None,)
        }
        live_fields[LIVE_REVIEW_STATUS_FIELD] = REVIEW_STATUS_LIVE
        return self.create_record(self.live_table, live_fields)

    def pending_record_url(self, record: dict) -> str:
        fields = record.get("fields") or {}
        return fields.get(BILL_OVERVIEW_LINK_FIELD) or fields.get(BILL_OVERVIEW_FIELD) or ""

    def record_to_fields(self, record: dict) -> dict[str, Any]:
        return dict(record.get("fields") or {})

    def all_live_records(self) -> list[dict]:
        return self.live_table.all()

    def rest(self, method: str, path: str, json_body: dict | None = None) -> Any:
        """Call a non-table Airtable URL (webhooks, metadata) with the shared session."""
        url = f"https://api.airtable.com/v0/{path.lstrip('/')}"
        kwargs: dict[str, Any] = {}
        if json_body is not None:
            kwargs["json"] = json_body
        return self.api.request(method.upper(), url, **kwargs)

    def pending_record_url(self, record_id: str) -> str:
        """Link that opens a Pending row in Airtable ('' when it can't be built)."""
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        if not (base_id and record_id):
            return ""
        try:
            table_id = self.pending_table.id  # one schema read, then cached by pyairtable
        except Exception:  # noqa: BLE001 - a missing link must never stop the nightly run
            logger.warning("Couldn't read the Pending table id for record links", exc_info=True)
            return ""
        return f"https://airtable.com/{base_id}/{table_id}/{record_id}"

    def get_base_schema(self) -> dict:
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        return self.rest("GET", f"meta/bases/{base_id}/tables")

    def list_webhooks(self) -> list[dict]:
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        data = self.rest("GET", f"bases/{base_id}/webhooks")
        return list(data.get("webhooks") or [])

    def create_webhook(self, notification_url: str, specification: dict) -> dict:
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        return self.rest(
            "POST",
            f"bases/{base_id}/webhooks",
            {"notificationUrl": notification_url, "specification": specification},
        )

    def refresh_webhook(self, webhook_id: str) -> dict:
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        return self.rest("POST", f"bases/{base_id}/webhooks/{webhook_id}/refresh")

    def delete_webhook(self, webhook_id: str) -> None:
        base_id = os.getenv("AIRTABLE_BASE_ID", "")
        self.rest("DELETE", f"bases/{base_id}/webhooks/{webhook_id}")
