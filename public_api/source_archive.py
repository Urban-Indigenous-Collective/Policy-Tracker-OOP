"""Internet Archive links for live records whose source page is gone or blocked.

Agencies move or delete pages, and justice.gov answers some visitors with a bot
check, so a record's "Bill overview" link can stop working for readers. Each
entry in ``source_archive.json`` names such a source URL and a Wayback Machine
capture that was opened and checked by hand. Only listed captures are shown:
nothing here guesses or builds an archive link for an unlisted page.

``archivedUrl`` is the capture as the Wayback Machine shows it (with its banner,
so readers can tell it is an archive). ``originalFileUrl`` is the same capture's
raw file (the ``id_`` form), given only when the source is a PDF or other
document file, so readers can open or download the file itself.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

SOURCE_ARCHIVE_PATH = Path(__file__).resolve().parent.parent / "source_archive.json"

_WAYBACK = re.compile(r"^https://web\.archive\.org/web/(\d{14})(id_)?/(.+)$")
_DOCUMENT_EXT = (".pdf", ".doc", ".docx", ".rtf", ".odt", ".txt", ".xls", ".xlsx")


def normalize_source_url(url: str) -> str:
    """Compare URLs without scheme, ``www.``, fragment, trailing slash or host case."""
    u = (url or "").strip().split("#")[0]
    u = re.sub(r"^https?://", "", u, flags=re.I)
    host, _, rest = u.partition("/")
    host = re.sub(r"^www\.", "", host.lower())
    return f"{host}/{rest}".rstrip("/")


def is_document_file(url: str) -> bool:
    path = (url or "").split("#")[0].split("?")[0].lower()
    return path.endswith(_DOCUMENT_EXT)


def _capture_of(wayback_url: str, source_url: str, *, raw: bool) -> str | None:
    """Return the capture's timestamp when ``wayback_url`` is a capture of ``source_url``."""
    m = _WAYBACK.match(wayback_url or "")
    if not m or bool(m.group(2)) != raw:
        return None
    if normalize_source_url(m.group(3)) != normalize_source_url(source_url):
        return None
    return m.group(1)


def parse_entries(entries: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Map normalized source URL → links, keeping only entries that check out.

    An archive link must be a Wayback capture of that same source URL; an
    original-file link must be the raw form of that same capture, and only for
    a document file. Anything else is dropped rather than shown.
    """
    out: dict[str, dict[str, str]] = {}
    for entry in entries or []:
        source = str(entry.get("url") or "").strip()
        archived = str(entry.get("archived_url") or "").strip()
        if not source or not archived:
            continue
        stamp = _capture_of(archived, source, raw=False)
        if not stamp:
            continue
        links = {"archivedUrl": archived, "originalFileUrl": ""}
        original = str(entry.get("original_file_url") or "").strip()
        if original and is_document_file(source) and _capture_of(original, source, raw=True) == stamp:
            links["originalFileUrl"] = original
        out[normalize_source_url(source)] = links
    return out


@lru_cache(maxsize=1)
def _load(path: str) -> dict[str, dict[str, str]]:
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return parse_entries(entries if isinstance(entries, list) else [])


def archive_links(source_url: str, *, path: Path | None = None) -> dict[str, str]:
    """``{"archivedUrl": ..., "originalFileUrl": ...}`` for a record's source; empty strings if none."""
    table = _load(str(path or SOURCE_ARCHIVE_PATH))
    found = table.get(normalize_source_url(source_url)) if source_url else None
    return dict(found) if found else {"archivedUrl": "", "originalFileUrl": ""}
