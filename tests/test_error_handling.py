"""Stage 8 tests: failure paths and unusual input.

Each test checks that a problem ends in a clear, bilingual message (or a
warning) and that no half-written output is left behind.
"""

from datetime import date
from pathlib import Path

import pytest
import requests

import downloader
from converter import render_page, save_entry, write_page
from downloader import (
    InvalidNameError,
    OutputError,
    check_path_length,
    download_images,
    image_stem_budget,
    plan_for_name,
    plan_output,
)
from scraper import (
    BlogEntry,
    FetchError,
    ImageBlock,
    ParseError,
    TextBlock,
    parse_entry,
    scrape_entry,
)

BLOG = "https://skiri251.hatenablog.com"
URL = f"{BLOG}/entry/2026/11/03/050000"
JPEG = b"\xff\xd8\xff\xe0fake"


def response(body: bytes = b"", status=200, content_type="text/html; charset=utf-8"):
    r = requests.Response()
    r.status_code = status
    r._content = body
    r._content_consumed = True
    r.reason = "test"
    r.headers["Content-Type"] = content_type
    return r


def entry_page(date_html="", body="<p>本文</p>", uuid="1"):
    return (f'<article class="entry" data-uuid="{uuid}"><h1 class="entry-title">T</h1>'
            f'{date_html}<div class="entry-content">{body}</div></article>')


def date_spans(year, month, day):
    return (f'<div class="entry-date"><time><span class="date-year">{year}</span>'
            f'<span class="date-month">{month}</span><span class="date-day">{day}</span>'
            "</time></div>")


class Session:
    """Fake session: the entry page, an API response, or images."""

    def __init__(self, page="", api=None, images=None):
        self.page, self.api, self.images = page, api, images or {}

    def get(self, url, **kwargs):
        if "/api/entry/info" in url:
            return self.api
        if "/entry/" in url:
            return response(self.page.encode("utf-8"))
        result = self.images.get(url, response(JPEG, content_type="image/jpeg"))
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def output_root(tmp_path):
    root = tmp_path / "out"
    root.mkdir()
    return root


def make_entry(*blocks, url=URL):
    return BlogEntry(url=url, entry_id="1", title="T", published=date(2026, 11, 3),
                     slug="050000", blocks=list(blocks))


# --------------------------------------------------------------------------
# Fetching: every HTTP problem gets an explanation
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "status, english",
    [
        (404, "may have been deleted"),
        (410, "may have been deleted"),
        (403, "may be private"),
        (401, "may be private"),
        (429, "Too many requests"),
        (503, "try again later"),
        (418, "HTTP 418"),
    ],
)
def test_http_errors_are_explained(status, english):
    session = Session()
    session.get = lambda url, **kw: response(status=status)
    with pytest.raises(FetchError, match=english) as info:
        scrape_entry(URL, session=session)
    assert f"HTTP {status}" in str(info.value)


def test_timeout_is_explained():
    session = Session()

    def slow(url, **kwargs):
        raise requests.exceptions.ReadTimeout()

    session.get = slow
    with pytest.raises(FetchError, match="did not respond in time"):
        scrape_entry(URL, session=session)


def test_login_or_top_page_instead_of_entry():
    # e.g. a private blog shows a login page with HTTP 200
    session = Session(page="<html><body><form>ログイン</form></body></html>")
    with pytest.raises(ParseError, match="may be private or deleted"):
        scrape_entry(URL, session=session)


# --------------------------------------------------------------------------
# Parsing: malformed pages never crash with a raw Python error
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "spans, url, expected",
    [
        (date_spans("20x6", 1, 1), URL, date(2026, 11, 3)),  # garbage -> URL date
        (date_spans(2026, 2, 31), URL, date(2026, 11, 3)),  # impossible -> URL date
        (date_spans(2026, 2, 31), f"{BLOG}/entry/2026/13/45/000000", None),  # both bad
        ('<div class="entry-date"><time datetime="yesterday"></time></div>',
         f"{BLOG}/entry/custom-slug", None),
    ],
)
def test_malformed_dates(spans, url, expected):
    if expected is None:
        with pytest.raises(ParseError, match="entry date"):
            parse_entry(entry_page(spans), url)
    else:
        assert parse_entry(entry_page(spans), url).published == expected


@pytest.mark.parametrize(
    "api_json",
    [
        b'{"1": "not an object"}',
        b'{"1": {"comments": 5}}',
        b'{"1": {"comments": ["<li class=\\"entry-comment\\"><span class=\\"comment-metadata\\">'
        b'<time datetime=\\"zz\\"></time></span></li>"]}}',
    ],
)
def test_malformed_comment_data_becomes_a_warning(api_json):
    session = Session(page=entry_page(date_spans(2026, 11, 3)),
                      api=response(api_json, content_type="application/json"))

    entry = scrape_entry(URL, session=session)

    assert entry.title == "T" and entry.comments == []
    assert len(entry.warnings) == 1 and "Unexpected comment data" in entry.warnings[0]


def test_data_uri_images_are_not_downloaded():
    body = '<p>a</p><p><img src="data:image/png;base64,AAAA"></p><p><img src="/x.jpg"></p>'
    entry = parse_entry(entry_page(date_spans(2026, 11, 3), body), URL)
    assert entry.image_urls == [f"{BLOG}/x.jpg"]


def test_unusual_title_characters_are_safe():
    entry = make_entry(TextBlock("<p>x</p>"))
    entry.title = 'バイク🏍️ <旅> & "テスト" \\ ／'
    html = render_page(entry)
    assert "<title>バイク🏍️ &lt;旅&gt; &amp; &#34;テスト&#34; \\ ／</title>" in html


# --------------------------------------------------------------------------
# Long Windows paths
# --------------------------------------------------------------------------
def deep_folder(tmp_path, total_length):
    """A real folder whose path is about ``total_length`` characters long."""
    folder = tmp_path
    while len(str(folder)) < total_length - 30:
        folder = folder / ("d" * 25)
    folder = folder / ("e" * max(1, total_length - len(str(folder)) - 1))
    folder.mkdir(parents=True)
    return folder


def test_too_long_path_is_refused_with_advice(tmp_path):
    root = deep_folder(tmp_path, 230)
    with pytest.raises(InvalidNameError, match="too long"):
        plan_for_name(make_entry(), root, "index11-03")


def test_suggested_plan_is_also_checked_before_downloading(tmp_path):
    root = deep_folder(tmp_path, 230)
    entry = make_entry(ImageBlock("https://cdn/x.jpg"))
    plan = plan_output(entry, root)  # the suggestion itself is not checked...
    with pytest.raises(InvalidNameError, match="too long"):
        download_images(entry, plan, session=Session())  # ...but nothing is written
    assert not (root / "2026").exists()


def test_image_names_are_shortened_to_fit(tmp_path):
    root = deep_folder(tmp_path, 180)
    long_url = "https://cdn/" + "画" * 90 + ".jpg"
    entry = make_entry(ImageBlock(long_url))
    plan = plan_for_name(entry, root, "p")
    budget = image_stem_budget(plan)
    assert 20 <= budget < 90

    mapping = download_images(entry, plan, session=Session())

    saved = next(plan.images_dir.iterdir())
    assert saved.name == "画" * budget + ".jpg"
    assert len(str(saved)) <= downloader.MAX_PATH_LENGTH
    assert mapping[long_url] == f"./p_files/{saved.name}"


def test_normal_paths_pass(output_root):
    check_path_length(plan_output(make_entry(), output_root))  # no exception


# --------------------------------------------------------------------------
# Disk problems: clear error, no half-written output
# --------------------------------------------------------------------------
def test_disk_full_while_saving_an_image(output_root, monkeypatch):
    entry = make_entry(ImageBlock("https://cdn/a.jpg"), ImageBlock("https://cdn/b.jpg"))
    plan = plan_output(entry, output_root)
    old = plan.images_dir
    old.mkdir(parents=True)
    (old / "old.jpg").write_bytes(b"old")

    real_open = open

    def full_disk(path, mode="r", *args, **kwargs):
        if "w" in mode and str(path).endswith("b.jpg"):
            raise OSError(28, "No space left on device")
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", full_disk)

    with pytest.raises(OutputError, match="Could not save an image"):
        download_images(entry, plan, session=Session(), overwrite=True)

    assert [p.name for p in old.iterdir()] == ["old.jpg"]  # previous images untouched
    assert sorted(p.name for p in old.parent.iterdir()) == ["11-03_files"]  # no .partial


def test_page_write_failure_keeps_old_page(tmp_path, monkeypatch):
    page = tmp_path / "index.html"
    page.write_text("old page", encoding="utf-8")

    def fail(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr("converter.os.replace", fail)

    with pytest.raises(OutputError, match="Could not save the page"):
        write_page("new page", page)
    assert page.read_text(encoding="utf-8") == "old page"
    assert [p.name for p in tmp_path.iterdir()] == ["index.html"]  # temp file removed


def test_output_folder_deleted_before_saving(output_root):
    entry = make_entry()
    plan = plan_output(entry, output_root)
    output_root.rmdir()
    # mkdir(parents=True) would silently recreate it; the GUI re-checks the
    # folder via plan_for_name, which reports it clearly:
    with pytest.raises(OutputError, match="does not exist"):
        plan_for_name(entry, output_root, plan.html_path.name)


def test_all_images_failing_still_produces_a_page(output_root):
    urls = ["https://cdn/a.jpg", "https://cdn/b.jpg"]
    entry = make_entry(TextBlock("<p>x</p>"), *(ImageBlock(u) for u in urls))
    offline = {u: requests.exceptions.ConnectionError() for u in urls}

    result = save_entry(entry, plan_output(entry, output_root), session=Session(images=offline))

    assert (result.images_saved, result.images_total) == (0, 2)
    assert len(result.warnings) == 2
    html = result.html_path.read_text(encoding="utf-8")
    assert 'src="https://cdn/a.jpg"' in html  # online address kept
    assert not (output_root / "2026" / "11-03_files").exists()  # no empty folder
