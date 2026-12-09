"""DOJ press-release API reader (no network: a fake session)."""

import doj_press_api as d

URL = "https://www.justice.gov/usao-edwa/pr/bree-blackhorse-sworn-assistant-united-states-attorney-dedicated-prosecuting-mmip"
REC = {"url": URL, "title": "Bree Black Horse Sworn in as Assistant United States Attorney", "subtitle": "",
       "date": "1700000000", "component": [{"name": "USAO - Washington, Eastern"}],
       "body": "<p>Today, United States Attorney Vanessa R. Waldref administered the oath.</p>"}


class FakeResponse:
    def __init__(self, results):
        self._results = results

    def raise_for_status(self):
        pass

    def json(self):
        return {"results": self._results}


class FakeSession:
    def __init__(self, results_by_query):
        self.by_query, self.queries = results_by_query, []

    def get(self, url, params=None, **kw):
        q = params["parameters[title]"]
        self.queries.append(q)
        return FakeResponse(self.by_query.get(q, []))


def test_only_justice_gov_press_releases_qualify():
    assert d.is_press_release_url(URL)
    assert d.is_press_release_url("https://www.justice.gov/archives/opa/pr/some-release-title-here")
    assert not d.is_press_release_url("https://www.justice.gov/tribal/mmip")
    assert not d.is_press_release_url("https://legiscan.com/US/bill/HR381/2025")


def test_known_title_is_searched_first():
    assert d.title_queries(URL, "Bree Black Horse Sworn in as Assistant")[0] == "Bree Black Horse Sworn in"


def test_slug_windows_skip_short_and_common_words():
    qs = d.title_queries(URL)
    assert qs and all(len(q.split()) == 3 for q in qs) and "bree blackhorse sworn" in qs


def test_matches_by_url_and_builds_text():
    s = FakeSession({"Bree Black Horse Sworn in": [dict(REC, url="https://www.justice.gov/usao-edwa/pr/other"), REC]})
    text = d.fetch_release_text(URL, title="Bree Black Horse Sworn in as Assistant", session=s)
    assert text.startswith("Bree Black Horse Sworn in")
    assert "Issued by: USAO - Washington, Eastern" in text and "administered the oath" in text


def test_returns_none_when_not_found_so_caller_falls_back():
    assert d.fetch_release_text(URL, session=FakeSession({})) is None
