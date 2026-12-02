"""Stage 3 tests: extracting a structured BlogEntry from pages and comments.

The real-page tests use the saved fixtures in tests/fixtures/. The sanitizer
tests use tiny hand-written HTML so each rule is checked in isolation.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup

from scraper import (
    BlogEntry,
    FetchError,
    ImageBlock,
    ParseError,
    TextBlock,
    parse_comments,
    parse_entry,
    sanitize,
    scrape_entry,
)

FIXTURES = Path(__file__).parent / "fixtures"
BLOG = "https://skiri251.hatenablog.com"
SAMPLE_URL = f"{BLOG}/entry/2026/01/01/000000_1"
EMBEDS_URL = f"{BLOG}/entry/2026/11/22/050000"
TABLE_URL = f"{BLOG}/entry/2026/11/02/050000"
COMMENTS_URL = f"{BLOG}/entry/2026/11/03/050000"
COMMENTS_ENTRY_ID = "14729835035333281930"


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def all_html(entry: BlogEntry) -> str:
    return "\n".join(b.html for b in entry.blocks if isinstance(b, TextBlock))


def clean(html: str, base_url: str = SAMPLE_URL) -> str:
    """Run the sanitizer on a fragment and return the resulting HTML."""
    soup = BeautifulSoup(f"<div>{html}</div>", "html.parser")
    root = soup.div
    sanitize(root, base_url)
    return root.decode_contents()


# --------------------------------------------------------------------------
# parse_entry on real pages
# --------------------------------------------------------------------------
def test_sample_entry_basic_fields():
    entry = parse_entry(read("sample_entry.html"), SAMPLE_URL)

    assert entry.title == "THIS IS THE TITLE"
    assert entry.published == date(2026, 1, 1)
    assert entry.entry_id == "14729835035344955016"
    assert entry.slug == "000000_1"
    assert entry.same_day_suffix == 1
    assert entry.comments == [] and entry.warnings == []


def test_sample_entry_keeps_order_of_text_and_images():
    entry = parse_entry(read("sample_entry.html"), SAMPLE_URL)

    # Three paragraphs, then the two images; the trailing &nbsp; paragraph is dropped.
    assert [type(b) for b in entry.blocks] == [TextBlock, ImageBlock, ImageBlock]
    assert entry.blocks[0].html == (
        "<p>THIS IS THE MAIN ENTRY.</p>\n"
        "<p>THIS IS JAPANESE CHARACTERS （これが日本語の文字）</p>\n"
        "<p>THESE ARE SAMPLE IMAGES.</p>"
    )
    assert entry.image_urls == [
        "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127/20261127223156.jpg",
        "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127/20261127070009.jpg",
    ]


def test_embeds_become_plain_links_and_styled_text_is_kept():
    entry = parse_entry(read("entry_with_embeds.html"), EMBEDS_URL)
    html = all_html(entry)

    assert "<iframe" not in html
    assert '<a href="https://www.youtube.com/watch?v=yGVX3eo0-Bw">' in html
    assert "<p><p>" not in html  # the link replaced the iframe inside its paragraph
    assert '<span style="color: rgb(211, 47, 47); font-size: 200%">素晴らしい～™</span>' in html
    assert len(entry.image_urls) == 10


def test_table_and_hr_are_kept_without_layout_styles():
    entry = parse_entry(read("entry_with_table.html"), TABLE_URL)
    html = all_html(entry)

    assert '<table border="1">' in html and "<td>Mojave</td>" in html
    assert "<hr>" in html
    assert "style=" not in html.split('<table border="1">')[1].split("</table>")[0]
    assert len(entry.image_urls) == 13


@pytest.mark.parametrize(
    "fixture, url",
    [
        ("sample_entry.html", SAMPLE_URL),
        ("entry_with_embeds.html", EMBEDS_URL),
        ("entry_with_table.html", TABLE_URL),
        ("entry_with_comments.html", COMMENTS_URL),
    ],
)
def test_no_page_clutter_or_unsafe_markup_in_any_fixture(fixture, url):
    entry = parse_entry(read(fixture), url)
    html = all_html(entry)

    for unwanted in ("<script", "<iframe", "<div", "class=", "onclick", "loading=", "<!--"):
        assert unwanted not in html
    # Images alternate with text; there are never two text blocks in a row.
    kinds = [type(b) for b in entry.blocks]
    assert all(not (a is TextBlock and b is TextBlock) for a, b in zip(kinds, kinds[1:]))


def test_non_entry_page_raises_parse_error():
    with pytest.raises(ParseError):
        parse_entry("<html><body><h1>Not a blog</h1></body></html>", SAMPLE_URL)


# --------------------------------------------------------------------------
# Dates and slugs
# --------------------------------------------------------------------------
def test_date_falls_back_to_url_when_page_has_no_date():
    html = read("sample_entry.html").replace('class="date entry-date first"', 'class="x"')
    entry = parse_entry(html, f"{BLOG}/entry/2025/12/31/000000")
    assert entry.published == date(2025, 12, 31)


def test_custom_slug_has_no_same_day_suffix():
    entry = parse_entry(read("sample_entry.html"), f"{BLOG}/entry/my-custom-title")
    assert entry.slug == "my-custom-title"
    assert entry.same_day_suffix is None
    assert entry.published == date(2026, 1, 1)  # still found on the page


# --------------------------------------------------------------------------
# Sanitizer rules
# --------------------------------------------------------------------------
def test_scripts_event_handlers_and_comments_are_removed():
    html = clean('<p onclick="x()">Hi<script>alert(1)</script><!-- note --></p>')
    assert html == "<p>Hi</p>"


def test_dangerous_links_are_unwrapped_and_relative_links_made_absolute():
    html = clean('<a href="javascript:alert(1)">bad</a> <a href="/about">ok</a>')
    assert html == f'bad <a href="{BLOG}/about">ok</a>'


def test_only_colour_and_size_styles_survive():
    html = clean(
        '<span style="color: red; font-size: 150%; background: url(x.png); position: fixed">A</span>'
        '<span style="margin: 0">B</span>'
    )
    assert html == '<span style="color: red; font-size: 150%">A</span>B'


def test_hatena_keyword_links_and_image_links_are_unwrapped():
    html = clean(
        '<a class="keyword" href="https://d.hatena.ne.jp/keyword/x">バイク</a>'
        '<a href="https://f.hatena.ne.jp/x"><img src="https://cdn/x.jpg" width="9"></a>'
    )
    assert html == 'バイク<img src="https://cdn/x.jpg"/>'


def test_hatena_blog_card_becomes_link_to_target():
    html = clean(
        '<iframe class="embed-card" title="記事タイトル" '
        'src="https://hatenablog-parts.com/embed?url=https%3A%2F%2Fexample.com%2Fpost"></iframe>'
    )
    assert html == '<p><a href="https://example.com/post">[記事タイトル] https://example.com/post</a></p>'


def test_image_in_middle_of_paragraph_splits_text_in_order():
    page = (
        '<article class="entry" data-uuid="1"><h1 class="entry-title">T</h1>'
        '<div class="entry-content"><p>before<br><img src="/a.jpg"><br>after</p></div></article>'
    )
    entry = parse_entry(page, f"{BLOG}/entry/2026/01/02/000000")
    assert entry.blocks == [
        TextBlock("<p>before<br></p>"),
        ImageBlock(f"{BLOG}/a.jpg"),
        TextBlock("<p>after</p>"),
    ]


# --------------------------------------------------------------------------
# Comments
# --------------------------------------------------------------------------
def load_comment_data():
    return json.loads(read("comments_api_response.json"))


def test_comments_are_parsed_oldest_first_with_authors():
    comments, has_more = parse_comments(load_comment_data(), COMMENTS_ENTRY_ID, COMMENTS_URL)

    assert has_more is False
    assert [c.author for c in comments] == [
        "id:kurousagigaiden", "id:skiri251", "川崎鉄馬", "id:skiri251", "ポン吉", "id:skiri251",
    ]
    assert comments[0].posted_at == datetime(2026, 11, 3, 23, 51, 30, tzinfo=timezone.utc)
    assert [c.posted_at for c in comments] == sorted(c.posted_at for c in comments)


def test_comment_text_keeps_line_breaks_and_drops_markup_noise():
    comments, _ = parse_comments(load_comment_data(), COMMENTS_ENTRY_ID, COMMENTS_URL)
    first = comments[0].html

    assert first.startswith("<p>今回もいっぱい宿題が出ましたね（笑）<br>")
    assert "hatena-star" not in first and "class=" not in first


def test_unknown_entry_id_gives_no_comments():
    assert parse_comments(load_comment_data(), "999", COMMENTS_URL) == ([], False)


# --------------------------------------------------------------------------
# scrape_entry: page + comments, with a fake network
# --------------------------------------------------------------------------
def make_response(body: bytes, content_type="text/html; charset=utf-8", status=200):
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.reason = "test"
    response.headers["Content-Type"] = content_type
    return response


class RoutingSession:
    """Fake session: returns the page for entry URLs and ``api`` for the API."""

    def __init__(self, page: str, api):
        self.page, self.api = page, api
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "/api/entry/info" in url:
            if isinstance(self.api, Exception):
                raise self.api
            return self.api
        return make_response(self.page.encode("utf-8"))


def test_scrape_entry_combines_page_and_comments():
    api = make_response(read("comments_api_response.json").encode("utf-8"))
    session = RoutingSession(read("entry_with_comments.html"), api)

    entry = scrape_entry(COMMENTS_URL, session=session)

    assert entry.title == "（火）宿題（？）"
    assert len(entry.comments) == 6
    assert entry.warnings == []
    api_url, api_kwargs = session.calls[1]
    assert api_url == f"{BLOG}/api/entry/info"
    assert api_kwargs["params"]["e[]"] == COMMENTS_ENTRY_ID
    assert api_kwargs["headers"] == {"X-Requested-With": "XMLHttpRequest"}


@pytest.mark.parametrize(
    "api",
    [
        requests.exceptions.ConnectionError(),
        make_response(b"Forbidden", status=403),
        make_response(b"not json"),
    ],
)
def test_comment_failure_keeps_entry_and_adds_warning(api):
    entry = scrape_entry(COMMENTS_URL, session=RoutingSession(read("entry_with_comments.html"), api))

    assert entry.title == "（火）宿題（？）"
    assert entry.comments == []
    assert len(entry.warnings) == 1 and "コメント" in entry.warnings[0]


def test_page_failure_is_still_an_error():
    class DownSession:
        def get(self, url, **kwargs):
            raise requests.exceptions.ConnectionError()

    with pytest.raises(FetchError):
        scrape_entry(SAMPLE_URL, session=DownSession())
