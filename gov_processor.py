import requests
from urllib.parse import urlparse

from discovery.browser_fetcher import looks_like_bot_wall
from discovery.fetchers import (
    ANALYSIS_DOCUMENT_TEXT_CHARS,
    BROWSER_UA,
    HttpFetcher,
    extract_document_text,
    fetch_html_via_browser,
    fetch_justice_gov_content,
    is_browser_gated_url,
)
from federal_register_client import FederalRegisterAPI


def archived_copy_url(url):
    """Raw-bytes URL of the Internet Archive's latest good capture of a page, or None.

    Agencies move or delete pages (Alaska's MMIP proclamations all 404 now), but
    the archive usually kept them. The "id_" form returns the original page
    without the archive's toolbar, so text extraction sees the same HTML.
    """
    try:
        r = requests.get(
            "https://archive.org/wayback/available", params={"url": url}, timeout=30
        )
        snap = (r.json().get("archived_snapshots") or {}).get("closest") or {}
        if not snap.get("available") or str(snap.get("status")) != "200":
            return None
        return f"https://web.archive.org/web/{snap['timestamp']}id_/{url}"
    except Exception:
        return None


class GovProcessor:
    def __init__(self, document_processor, indigenous_db):
        self.document_processor = document_processor
        self.indigenous_db = indigenous_db
        self.federal_register_api = FederalRegisterAPI()

    def is_gov_url(self, url):
        """
        Checks if the given URL is a .gov URL.
        """
        parsed_url = urlparse(url)
        domain = parsed_url.netloc
        return ".gov" in domain

    def get_gov_document_text(self, url):
        """
        Retrieves and processes the document text from a .gov URL or the Federal Register API.
        """
        try:
            print(f"Processing URL: {url}")

            # Check if the URL belongs to the Federal Register
            if self.federal_register_api.is_federal_register_url(url):
                print("URL identified as Federal Register. Fetching via API.")
                decoded_text, error = self.federal_register_api.fetch_document(url)
                if error:
                    return None, error
                return decoded_text, None

            # justice.gov press releases: read DOJ's official press-release API first (UIC,
            # 2026-12-09), so a bot check on the web page never comes into it.
            from doj_press_api import fetch_release_text, is_press_release_url

            if is_press_release_url(url):
                api_text = fetch_release_text(url)
                if api_text:
                    print("Read via DOJ's press-release API.")
                    return api_text, None
                print("Not found in DOJ's press-release API; using the web page.")

            # justice.gov / mass.gov: plain HTTP often returns an Akamai interstitial
            # shell (~2.5KB, empty title). Use the same HTTP→Playwright path as
            # discovery relevance so analysis sees the real press-release body.
            if is_browser_gated_url(url):
                print("URL is browser-gated; fetching via HTTP then Playwright.")
                http = HttpFetcher(BROWSER_UA)
                body, _content_hash, content_type = fetch_justice_gov_content(
                    http,
                    url,
                    user_agent=BROWSER_UA,
                )
                if not body:
                    error_msg = (
                        "Failed to retrieve browser-gated .gov URL "
                        "(bot wall or empty body after Playwright)"
                    )
                    print(error_msg)
                    return None, error_msg
                html = body.decode("utf-8", errors="replace")
                if looks_like_bot_wall(html):
                    error_msg = "Failed to retrieve browser-gated .gov URL: bot wall HTML"
                    print(error_msg)
                    return None, error_msg
                decoded_text = extract_document_text(
                    body, url, content_type or "text/html", max_chars=ANALYSIS_DOCUMENT_TEXT_CHARS
                )
                if "justice.gov" in url.lower() and decoded_text:
                    decoded_text = decoded_text.split("Related Content")[0]
                if not (decoded_text or "").strip():
                    error_msg = "Browser-gated .gov URL returned no extractable text"
                    print(error_msg)
                    return None, error_msg
                print("Document text retrieved successfully.")
                return decoded_text, None

            # Process other .gov URLs. Use a browser User-Agent so Akamai/Cloudflare
            # edges (michigan.gov, dojmt.gov, etc.) do not 403 the analysis fetch
            # after crawl relevance already succeeded with BROWSER_UA.
            response = requests.get(
                url,
                headers={"User-Agent": BROWSER_UA},
                timeout=60,
                allow_redirects=True,
            )
            print(f"Response status code: {response.status_code}")
            content_type = response.headers.get("Content-Type", "")
            raw = response.content
            lowered = url.lower().split("#")[0]
            is_pdf = lowered.endswith(".pdf") or ".pdf?" in lowered
            if response.status_code in (404, 410) and not is_pdf:
                archived = archived_copy_url(url)
                if archived:
                    print(f"HTTP {response.status_code}; using the Internet Archive copy {archived}")
                    try:
                        copy = requests.get(
                            archived,
                            headers={"User-Agent": BROWSER_UA},
                            timeout=90,
                            allow_redirects=True,
                        )
                    except requests.RequestException as e:
                        print(f"Internet Archive fetch failed: {e}")
                        copy = None
                    if copy is not None and copy.status_code == 200:
                        response = copy
                        content_type = response.headers.get("Content-Type", "")
                        raw = response.content
            blocked = response.status_code != 200 or looks_like_bot_wall(
                raw.decode("utf-8", errors="replace")
            )
            if blocked:
                if response.status_code in (404, 410) or is_pdf:
                    error_msg = f"Failed to retrieve .gov URL: HTTP {response.status_code}"
                    print(error_msg)
                    return None, error_msg
                # WAFs (Cloudflare on nysenate.gov, Heroku 406 on leg.colorado.gov)
                # refuse plain HTTP but serve a real browser; retry headless.
                print(f"HTTP {response.status_code} or bot wall; retrying in headless browser.")
                html = fetch_html_via_browser(url, BROWSER_UA)
                if not html or looks_like_bot_wall(html):
                    error_msg = (
                        f"Failed to retrieve .gov URL: HTTP {response.status_code}, "
                        "and the headless browser was blocked too"
                    )
                    print(error_msg)
                    return None, error_msg
                raw = html.encode("utf-8", errors="replace")
                content_type = "text/html"

            if "text/html" in content_type:
                print("Processing HTML content.")
                decoded_text = self.document_processor.strip_html_tags(raw)
            elif "application/pdf" in content_type:
                print("Processing PDF content.")
                decoded_text = self.document_processor.extract_text_from_pdf(raw)
            else:
                if url.endswith(".pdf"):
                    print("URL ends with .pdf, processing as PDF.")
                    decoded_text = self.document_processor.extract_text_from_pdf(raw)
                else:
                    print("Defaulting to processing as HTML.")
                    decoded_text = self.document_processor.strip_html_tags(raw)

            print("Document text retrieved successfully.")
            return decoded_text, None

        except Exception as e:
            error_msg = f"Error retrieving document text: {str(e)}"
            print(error_msg)
            return None, error_msg
