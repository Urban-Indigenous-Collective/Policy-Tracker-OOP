"""Read justice.gov press releases through DOJ's official press-release API
(https://www.justice.gov/api/v1/press_releases.json) instead of the web page, which answers
scripted requests with a bot check. Returns plain text with the title, subheading, date and
issuing office, or None so the caller can fall back to its normal page fetch.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

API = "https://www.justice.gov/api/v1/press_releases.json"
_PR_PATH = re.compile(r"^/(?:(?:usao-[a-z0-9-]+|opa|archives/opa|archives/usao-[a-z0-9-]+)/)pr/([a-z0-9-]+)/?$", re.I)
_STOP = {"the", "and", "for", "with", "from", "into", "that", "this"}


def is_press_release_url(url: str) -> bool:
    p = urlparse(url or "")
    return "justice.gov" in (p.netloc or "").lower() and bool(_PR_PATH.match(p.path or ""))


def _norm(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", (url or "").split("?")[0].split("#")[0].rstrip("/").lower())


_COMMON = {
    "missing", "murdered", "indigenous", "persons", "people", "justice", "department", "attorney",
    "attorneys", "office", "united", "states", "district", "national", "announces", "mmip", "women",
    "girls", "native", "american", "tribal", "crisis", "address", "efforts", "awareness", "day",
}
_TITLE_HINTS: dict[str, str] = {}


def remember_title(url: str, title: str) -> None:
    """Discovery knows a release's real title; keep it so the API search can use it."""
    if url and title:
        _TITLE_HINTS[_norm(url)] = title


def title_queries(url: str, title: str = "") -> list[str]:
    """Title-search phrases, best first: the known title's opening words, then three-word
    windows of adjacent slug words, rarest first. Slugs drop short words ("in", "to") and
    apostrophes, so a window only spans words that were next to each other in the slug."""
    out: list[str] = []
    title = title or _TITLE_HINTS.get(_norm(url), "")
    if title:
        words = re.findall(r"[A-Za-z0-9']+", title)
        if len(words) >= 3:
            out.append(" ".join(words[:5]))
    m = _PR_PATH.match(urlparse(url or "").path or "")
    if not m:
        return out
    slug = m.group(1).lower().split("-")
    windows = []
    for i in range(len(slug) - 2):
        w = slug[i:i + 3]
        if all(len(x) >= 3 and x.isalpha() and x not in _STOP for x in w):
            windows.append((sum(len(x) for x in w if x not in _COMMON), " ".join(w)))
    for _score, phrase in sorted(windows, key=lambda t: -t[0]):
        if phrase not in out:
            out.append(phrase)
    return out[:5]


def _clean(fragment: str) -> str:
    text = re.sub(r"<\s*(br|/p|/li|/h[1-6])\s*/?>", "\n", fragment or "", flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _as_text(rec: dict) -> str:
    when = ""
    try:
        when = datetime.fromtimestamp(int(rec.get("date")), tz=timezone.utc).strftime("%B %d, %Y")
    except (TypeError, ValueError):
        pass
    offices = ", ".join(c.get("name", "") for c in (rec.get("component") or []) if isinstance(c, dict))
    head = [html.unescape(rec.get("title") or ""), _clean(rec.get("subtitle") or ""), when and f"Date: {when}", offices and f"Issued by: {offices}"]
    return "\n".join(h for h in head if h) + "\n\n" + _clean(rec.get("body") or "")


def fetch_release_text(url: str, *, title: str = "", timeout: int = 40, session: requests.Session | None = None) -> str | None:
    if not is_press_release_url(url):
        return None
    want = _norm(url)
    get = (session or requests).get
    for q in title_queries(url, title):
        try:
            r = get(API, params={"parameters[title]": q, "pagesize": 50},
                    headers={"User-Agent": "policy-tracker (Urban Indigenous Collective)"}, timeout=timeout)
            r.raise_for_status()
            results = (r.json() or {}).get("results") or []
        except (requests.RequestException, ValueError) as exc:
            logger.warning("DOJ press-release API failed for %s: %s", url, exc)
            return None
        for rec in results:
            if _norm(rec.get("url") or "") == want and rec.get("body"):
                return _as_text(rec)
    return None
