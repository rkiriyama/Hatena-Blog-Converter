"""Stage 2 tests: URL validation, page retrieval and the documented selectors.

No test touches the network. ``fetch_html`` accepts a session object, so we
pass a small fake whose ``get`` returns a prepared response or raises the
exception we want to simulate.
"""

from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup

import http_client
from scraper import FetchError, InvalidUrlError, fetch_html, validate_url

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE_URL = "https://skiri251.hatenablog.com/entry/2026/01/01/000000_1"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def make_response(status=200, body=b"", content_type="text/html; charset=utf-8"):
    """Build a real ``requests.Response`` without any network access."""
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.url = SAMPLE_URL
    response.reason = "test"
    if content_type is not None:
        response.headers["Content-Type"] = content_type
    return response


class FakeSession:
    """Stands in for ``requests.Session``; records the URLs requested."""

    def __init__(self, result):
        self.result = result
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


# --------------------------------------------------------------------------
# validate_url
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw, expected",
    [
        (SAMPLE_URL, SAMPLE_URL),
        (f"  {SAMPLE_URL}\n", SAMPLE_URL),  # whitespace from copy/paste
        (f"{SAMPLE_URL}#comments", SAMPLE_URL),  # fragment removed
        ("http://example.com/entry/my-post", "http://example.com/entry/my-post"),  # custom domain
        ("https://a.hatenablog.com/entry/x?amp=1", "https://a.hatenablog.com/entry/x?amp=1"),
    ],
)
def test_validate_url_accepts_entry_urls(raw, expected):
    assert validate_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        None,
        "skiri251.hatenablog.com/entry/2026/01/01/000000_1",  # no scheme
        "ftp://skiri251.hatenablog.com/entry/1",
        "https:///entry/1",  # no host
        "https://skiri251.hatenablog.com/",  # blog top page, not an entry
        "https://skiri251.hatenablog.com/archive/2026/01/01",
        "https://skiri251.hatenablog.com/entry/",
    ],
)
def test_validate_url_rejects_non_entry_urls(raw):
    with pytest.raises(InvalidUrlError):
        validate_url(raw)


# --------------------------------------------------------------------------
# fetch_html
# --------------------------------------------------------------------------
def test_fetch_html_returns_japanese_text_intact():
    body = "<html><title>日本語のタイトル</title></html>".encode("utf-8")
    session = FakeSession(make_response(body=body))

    html = fetch_html(SAMPLE_URL, session=session)

    assert "日本語のタイトル" in html
    assert session.requested == [SAMPLE_URL]


def test_fetch_html_assumes_utf8_when_charset_missing():
    # Without our fix, requests would decode this as ISO-8859-1 (mojibake).
    body = "<p>これが日本語の文字</p>".encode("utf-8")
    session = FakeSession(make_response(body=body, content_type="text/html"))

    assert "これが日本語の文字" in fetch_html(SAMPLE_URL, session=session)


def test_fetch_html_respects_declared_charset():
    body = "<p>日本語</p>".encode("shift_jis")
    session = FakeSession(make_response(body=body, content_type="text/html; charset=Shift_JIS"))

    assert "日本語" in fetch_html(SAMPLE_URL, session=session)


def test_fetch_html_validates_before_requesting():
    session = FakeSession(make_response())
    with pytest.raises(InvalidUrlError):
        fetch_html("not a url", session=session)
    assert session.requested == []


@pytest.mark.parametrize(
    "exception, expected_text",
    [
        (requests.exceptions.ConnectTimeout(), "did not respond"),
        (requests.exceptions.ReadTimeout(), "did not respond"),
        (requests.exceptions.ConnectionError(), "internet connection"),
        (requests.exceptions.SSLError("cert"), r"secure \(HTTPS\)"),
        (requests.exceptions.TooManyRedirects(), "Could not fetch"),
    ],
)
def test_fetch_html_wraps_network_errors(exception, expected_text):
    with pytest.raises(FetchError, match=expected_text):
        fetch_html(SAMPLE_URL, session=FakeSession(exception))


@pytest.mark.parametrize(
    "status, expected_text", [(404, "not found"), (500, "HTTP 500"), (403, "HTTP 403")]
)
def test_fetch_html_reports_http_errors(status, expected_text):
    with pytest.raises(FetchError, match=expected_text):
        fetch_html(SAMPLE_URL, session=FakeSession(make_response(status=status)))


# --------------------------------------------------------------------------
# http_client
# --------------------------------------------------------------------------
def test_session_uses_system_trust_store_and_generic_user_agent():
    session = http_client.create_session()
    assert isinstance(session.get_adapter("https://example.com"), http_client._SystemTrustAdapter)
    assert session.headers["User-Agent"] == http_client.USER_AGENT


# --------------------------------------------------------------------------
# Selectors documented in docs/html-analysis.md, checked on saved real pages
# --------------------------------------------------------------------------
def load_fixture(name):
    return BeautifulSoup((FIXTURES / name).read_text(encoding="utf-8"), "html.parser")


def test_sample_fixture_matches_documented_selectors():
    soup = load_fixture("sample_entry.html")

    assert soup.select_one("article.entry")["data-uuid"] == "14729835035344955016"
    assert soup.select_one("h1.entry-title").get_text(strip=True) == "THIS IS THE TITLE"
    assert soup.select_one(".entry-date time")["datetime"] == "2026-01-01T08:00:00Z"
    content = soup.select_one("div.entry-content")
    assert "これが日本語の文字" in content.get_text()
    assert [img["src"] for img in content.select("img.hatena-fotolife")] == [
        "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127/20261127223156.jpg",
        "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127/20261127070009.jpg",
    ]
    # The comment container exists but is empty: comments are loaded by JavaScript.
    assert soup.select_one(".comment-box ul.comment") is not None
    assert soup.select("li.entry-comment") == []


def test_embed_fixture_contains_youtube_iframes():
    content = load_fixture("entry_with_embeds.html").select_one("div.entry-content")
    sources = [iframe["src"] for iframe in content.find_all("iframe")]
    assert len(sources) == 2
    assert all(src.startswith("https://www.youtube.com/embed/") for src in sources)


def test_comments_api_fixture_matches_documented_structure():
    """The saved /api/entry/info response for entry 2026/11/03 (6 comments)."""
    import json

    data = json.loads((FIXTURES / "comments_api_response.json").read_text(encoding="utf-8"))
    entry_id = load_fixture("entry_with_comments.html").select_one("article.entry")["data-uuid"]
    assert list(data) == [entry_id]
    assert data[entry_id]["has_more"] is False

    comments = [
        BeautifulSoup(html, "html.parser").select_one("li.entry-comment")
        for html in data[entry_id]["comments"]
    ]
    assert len(comments) == 6
    kinds = ["comment-guest" in li["class"] for li in comments]
    assert kinds == [False, True, False, True, False, False]
    # Guest names are plain text; Hatena users only expose their id.
    assert comments[1].select_one(".comment-user-name").get_text(strip=True) == "ポン吉"
    assert comments[0].select_one(".comment-nickname").get_text() == "id:skiri251"
    # Every comment has a UTC timestamp and text; newest first.
    times = [li.select_one(".comment-metadata time")["datetime"] for li in comments]
    assert times == sorted(times, reverse=True)
    assert "ポン吉さん" in comments[0].select_one(".comment-content").get_text()


def test_table_fixture_contains_table_and_hr():
    content = load_fixture("entry_with_table.html").select_one("div.entry-content")
    assert content.find("table") is not None
    assert content.find("hr") is not None
