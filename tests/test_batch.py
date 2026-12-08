"""Batch Mode engine: reading the URL file and converting many entries.

All network traffic goes to a fake session that serves generated entry
pages, so the tests run offline and fast (the pause is replaced as well).
"""

from pathlib import Path

import pytest
import requests

from batch import BatchError, BatchFailure, BatchItem, convert_batch, read_url_file
from downloader import OutputError

BLOG = "https://skiri251.hatenablog.com"
JPEG = b"\xff\xd8\xff\xe0fake"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def write_urls(folder: Path, text: str, name="記事一覧 urls.txt", encoding="utf-8") -> Path:
    path = folder / name
    path.write_bytes(text.encode(encoding))
    return path


def entry_url(y, m, d, slug="050000"):
    return f"{BLOG}/entry/{y:04d}/{m:02d}/{d:02d}/{slug}"


def entry_page(title, y, m, d, images=1, uuid="1"):
    """A minimal Hatena entry page with ``images`` pictures."""
    imgs = "".join(f'<p><img src="https://cdn.example/{title}-{i}.jpg"></p>' for i in range(images))
    return (
        f'<article class="entry" data-uuid="{uuid}"><h1 class="entry-title">{title}</h1>'
        f'<div class="entry-date"><time><span class="date-year">{y}</span>'
        f'<span class="date-month">{m}</span><span class="date-day">{d}</span></time></div>'
        f'<div class="entry-content"><p>{title}の本文</p>{imgs}</div></article>'
    )


def response(body: bytes, status=200, content_type="text/html; charset=utf-8"):
    r = requests.Response()
    r.status_code = status
    r._content = body
    r._content_consumed = True
    r.reason = "test"
    r.headers["Content-Type"] = content_type
    return r


class FakeBlog:
    """Serves the given entry pages; unknown entries are 404; images are JPEGs."""

    def __init__(self, pages: dict, broken_images=()):
        self.pages = pages
        self.broken_images = set(broken_images)
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        if "/api/entry/info" in url:
            return response(b"{}", content_type="application/json")
        if "/entry/" in url:
            page = self.pages.get(url)
            if isinstance(page, Exception):
                raise page
            return response(page.encode("utf-8")) if page else response(b"", status=404)
        if url in self.broken_images:
            return response(b"", status=404)
        return response(JPEG, content_type="image/jpeg")


def run(urls, folder, blog, **kwargs):
    pauses = []
    result = convert_batch(urls, folder, session=blog, sleep=pauses.append, **kwargs)
    return result, pauses


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "アーカイブ 出力"
    folder.mkdir()
    return folder


# --------------------------------------------------------------------------
# Reading the URL file
# --------------------------------------------------------------------------
def test_url_file_ignores_blanks_spaces_and_comments(tmp_path):
    path = write_urls(tmp_path, f"\n  {entry_url(2026, 11, 2)}  \n\n# メモ: 次の記事\n"
                                f"\t{entry_url(2026, 11, 3)}\n\n")
    urls = read_url_file(path)
    assert urls.urls == [entry_url(2026, 11, 2), entry_url(2026, 11, 3)]
    assert urls.duplicates == [] and urls.invalid == []


def test_url_file_with_byte_order_mark(tmp_path):
    path = write_urls(tmp_path, f"{entry_url(2026, 11, 2)}\n", encoding="utf-8-sig")
    assert read_url_file(path).urls == [entry_url(2026, 11, 2)]


def test_duplicates_are_kept_once_and_reported(tmp_path):
    a, b = entry_url(2026, 11, 2), entry_url(2026, 11, 3)
    lines = [a, b, a.replace("https://", "http://"), a + "/", b + "#comments"]
    urls = read_url_file(write_urls(tmp_path, "\n".join(lines)))

    assert urls.urls == [a, b]
    assert [(p.line, p.text) for p in urls.duplicates] == [(3, lines[2]), (4, lines[3]),
                                                             (5, lines[4])]
    assert "Same URL as line 1" in urls.duplicates[0].reason


def test_invalid_lines_are_reported_with_line_numbers(tmp_path):
    good = entry_url(2026, 11, 2)
    urls = read_url_file(write_urls(tmp_path, f"https://example.com/about\n{good}\nnot a url\n"))
    assert urls.urls == [good]
    assert [p.line for p in urls.invalid] == [1, 3]
    assert "entry URL" in urls.invalid[0].reason


@pytest.mark.parametrize(
    "content, message",
    [
        ("", "empty"),
        ("\n   \n# only a comment\n", "empty"),
        ("not a url\nhttps://example.com/\n", "no valid entry URL"),
    ],
)
def test_url_file_without_usable_urls(tmp_path, content, message):
    with pytest.raises(BatchError, match=message):
        read_url_file(write_urls(tmp_path, content))


def test_missing_url_file(tmp_path):
    with pytest.raises(BatchError, match="does not exist"):
        read_url_file(tmp_path / "ない.txt")


def test_folder_instead_of_url_file(tmp_path):
    with pytest.raises(BatchError):
        read_url_file(tmp_path)


def test_url_file_not_in_utf8(tmp_path):
    path = write_urls(tmp_path, f"# 記事\n{entry_url(2026, 11, 2)}\n", encoding="cp932")
    with pytest.raises(BatchError, match="UTF-8"):
        read_url_file(path)


# --------------------------------------------------------------------------
# Converting
# --------------------------------------------------------------------------
def test_batch_converts_in_order_into_one_folder(out):
    urls = [entry_url(2026, 10, 30), entry_url(2026, 10, 31), entry_url(2026, 11, 1)]
    blog = FakeBlog({u: entry_page(f"記事{i}", 2026, int(u[-15:-13]), int(u[-12:-10]), images=2)
                     for i, u in enumerate(urls)})
    progress, results, images = [], [], []

    result, pauses = run(urls, out, blog, h2="ツーリング", h3="2026年",
                         progress=lambda *a: progress.append(a), on_result=results.append,
                         image_progress=lambda *a: images.append(a))

    assert result.failed == []
    assert [i.html_path.name for i in result.succeeded] == [
        "index10-30.html", "index10-31.html", "index11-01.html"]
    assert [i.title for i in result.succeeded] == ["記事0", "記事1", "記事2"]
    assert all(i.html_path.parent == out for i in result.succeeded)  # no year folder (Q2)
    assert not (out / "2026").exists()
    first = result.succeeded[0]
    assert first.images_dir == out / "10-30_files" and len(list(first.images_dir.iterdir())) == 2
    assert (first.images_saved, first.images_total) == (2, 2)
    html = first.html_path.read_text(encoding="utf-8")
    assert "<h2>ツーリング</h2>" in html and "<h3>2026年</h3>" in html
    assert 'src="./10-30_files/' in html
    assert progress == [(0, 3, urls[0]), (1, 3, urls[1]), (2, 3, urls[2]), (3, 3, None)]
    assert [type(r) for r in results] == [BatchItem] * 3
    assert images == [(0, 2), (1, 2), (2, 2)] * 3  # each entry's images
    assert pauses == [1.0, 1.0]  # between entries only


def test_one_failure_does_not_stop_the_batch(out):
    ok1, missing, broken, ok2 = (entry_url(2026, 11, d) for d in (1, 2, 3, 4))
    blog = FakeBlog({ok1: entry_page("A", 2026, 11, 1), broken: requests.exceptions.ConnectionError(),
                     ok2: entry_page("B", 2026, 11, 4)})

    result, _ = run([ok1, missing, broken, ok2], out, blog)

    assert [i.url for i in result.succeeded] == [ok1, ok2]
    assert [f.url for f in result.failed] == [missing, broken]
    assert "404" in result.failed[0].message
    assert "Could not connect" in result.failed[1].message


def test_unexpected_error_is_recorded_not_raised(out, monkeypatch):
    import batch

    def broken_save(*args, **kwargs):
        raise ZeroDivisionError("bug")

    monkeypatch.setattr(batch, "save_entry", broken_save)
    url = entry_url(2026, 11, 1)
    result, _ = run([url], out, FakeBlog({url: entry_page("A", 2026, 11, 1)}))

    assert result.succeeded == []
    assert isinstance(result.failed[0], BatchFailure)
    assert "Unexpected error" in result.failed[0].message


def test_failed_image_is_a_warning_not_a_failure(out):
    url = entry_url(2026, 11, 1)
    blog = FakeBlog({url: entry_page("A", 2026, 11, 1, images=2)},
                    broken_images=["https://cdn.example/A-1.jpg"])

    result, _ = run([url], out, blog)

    item = result.succeeded[0]
    assert (item.images_saved, item.images_total) == (1, 2)
    assert len(item.warnings) == 1 and "HTTP 404" in item.warnings[0]


def test_same_day_entries_get_separate_files(out):
    morning = entry_url(2026, 11, 3, "050000")
    evening = entry_url(2026, 11, 3, "190000")
    blog = FakeBlog({morning: entry_page("朝", 2026, 11, 3), evening: entry_page("夜", 2026, 11, 3)})

    result, _ = run([morning, evening], out, blog)

    assert [i.html_path.name for i in result.succeeded] == ["index11-03.html", "index11-03-2.html"]
    assert [i.images_dir.name for i in result.succeeded] == ["11-03_files", "11-03-2_files"]


def test_entries_from_different_years_share_the_folder(out):
    last_year, this_year = entry_url(2025, 11, 3), entry_url(2026, 11, 3)
    blog = FakeBlog({last_year: entry_page("2025年", 2025, 11, 3),
                     this_year: entry_page("2026年", 2026, 11, 3)})

    result, _ = run([last_year, this_year], out, blog)

    assert [i.html_path.name for i in result.succeeded] == ["index11-03.html", "index11-03-2.html"]
    assert [i.title for i in result.succeeded] == ["2025年", "2026年"]


def test_running_the_same_batch_again_updates_the_same_files(out):
    urls = [entry_url(2026, 11, 3, "050000"), entry_url(2026, 11, 3, "190000")]
    pages = {urls[0]: entry_page("朝", 2026, 11, 3), urls[1]: entry_page("夜", 2026, 11, 3)}
    first, _ = run(urls, out, FakeBlog(pages))

    pages[urls[0]] = entry_page("朝（修正）", 2026, 11, 3)
    second, _ = run(urls, out, FakeBlog(pages))

    assert [i.html_path for i in second.succeeded] == [i.html_path for i in first.succeeded]
    assert "朝（修正）" in second.succeeded[0].html_path.read_text(encoding="utf-8")
    assert sorted(p.name for p in out.iterdir()) == [
        "11-03-2_files", "11-03_files", "index11-03-2.html", "index11-03.html", "list.html"]


def test_hand_made_page_is_never_overwritten(out):
    (out / "index11-03.html").write_text("<html>手作りのページ</html>", encoding="utf-8")
    url = entry_url(2026, 11, 3)

    result, _ = run([url], out, FakeBlog({url: entry_page("A", 2026, 11, 3)}))

    assert result.succeeded[0].html_path.name == "index11-03-2.html"
    assert (out / "index11-03.html").read_text(encoding="utf-8") == "<html>手作りのページ</html>"


def test_unusable_output_folder_stops_before_any_request(tmp_path):
    blog = FakeBlog({})
    with pytest.raises(OutputError, match="does not exist"):
        convert_batch([entry_url(2026, 11, 1)], tmp_path / "missing", session=blog,
                      sleep=lambda s: None)
    assert blog.requested == []


# --------------------------------------------------------------------------
# Prev/Next navigation (pass 2)
# --------------------------------------------------------------------------
GREY_PREV = '<a ><font color="grey">前へ</font></a>'
GREY_NEXT = '<a ><font color="grey">次へ</font></a>'


def prev_link(name):
    return f'<a href="{name}">前へ</a>'


def next_link(name):
    return f'<a href="{name}">次へ</a>'


def nav_of(item):
    """(prev, next) of a page, checking that both navigation bars agree."""
    html = item.html_path.read_text(encoding="utf-8")
    prev = GREY_PREV if GREY_PREV in html else next(
        (prev_link(n) for n in _names(html) if prev_link(n) in html), None)
    nxt = GREY_NEXT if GREY_NEXT in html else next(
        (next_link(n) for n in _names(html) if next_link(n) in html), None)
    assert html.count(prev) == 2 and html.count(nxt) == 2  # top and bottom bars
    return prev, nxt


def _names(html):
    import re
    return re.findall(r'<a href="(index[^"]+\.html)">', html)


def pages(out, *days, missing=()):
    urls = [entry_url(2026, 11, d) for d in days]
    blog = FakeBlog({u: entry_page(f"記事{d}", 2026, 11, d) for u, d in zip(urls, days)
                     if d not in missing})
    return urls, blog


def test_pages_link_to_their_neighbours_in_file_order(out):
    urls, blog = pages(out, 5, 1, 3)  # file order, not date order

    result, _ = run(urls, out, blog)

    first, middle, last = result.succeeded
    assert [i.html_path.name for i in result.succeeded] == [
        "index11-05.html", "index11-01.html", "index11-03.html"]
    assert nav_of(first) == (GREY_PREV, next_link("index11-01.html"))
    assert nav_of(middle) == (prev_link("index11-05.html"), next_link("index11-03.html"))
    assert nav_of(last) == (prev_link("index11-01.html"), GREY_NEXT)


def test_failed_entries_are_skipped_in_the_navigation(out):
    urls, blog = pages(out, 1, 2, 3, 4, missing=(2, 4))

    result, _ = run(urls, out, blog)

    a, b = result.succeeded
    assert len(result.failed) == 2
    assert nav_of(a) == (GREY_PREV, next_link("index11-03.html"))
    assert nav_of(b) == (prev_link("index11-01.html"), GREY_NEXT)


def test_a_single_page_has_both_links_greyed_out(out):
    urls, blog = pages(out, 1)
    result, _ = run(urls, out, blog)
    assert nav_of(result.succeeded[0]) == (GREY_PREV, GREY_NEXT)


def test_same_day_pages_link_to_their_numbered_names(out):
    morning, evening = entry_url(2026, 11, 3, "050000"), entry_url(2026, 11, 3, "190000")
    blog = FakeBlog({morning: entry_page("朝", 2026, 11, 3), evening: entry_page("夜", 2026, 11, 3)})

    result, _ = run([morning, evening], out, blog)

    assert nav_of(result.succeeded[0]) == (GREY_PREV, next_link("index11-03-2.html"))
    assert nav_of(result.succeeded[1]) == (prev_link("index11-03.html"), GREY_NEXT)


def test_navigation_pass_downloads_nothing_again(out):
    urls, blog = pages(out, 1, 2)
    after_pass_1 = []
    result, _ = run(urls, out, blog, on_result=lambda _: after_pass_1.append(len(blog.requested)))

    assert len(blog.requested) == after_pass_1[-1]  # pass 2 made no request
    assert sum(1 for r in blog.requested if r in urls) == 2  # each page fetched once
    html = result.succeeded[0].html_path.read_text(encoding="utf-8")
    assert 'src="./11-01_files/' in html  # images still point at the local copies
    assert "<h2>" in html


def test_headings_survive_the_navigation_pass(out):
    urls, blog = pages(out, 1, 2)
    result, _ = run(urls, out, blog, h2="ツーリング <記録>", h3="2026年")
    html = result.succeeded[1].html_path.read_text(encoding="utf-8")
    assert "<h2>ツーリング &lt;記録&gt;</h2>" in html and "<h3>2026年</h3>" in html


def test_pages_are_greyed_out_until_every_entry_is_tried(out):
    urls, blog = pages(out, 1, 2)
    seen = []
    run(urls, out, blog, on_result=lambda item: seen.append(
        item.html_path.read_text(encoding="utf-8")))
    # When the first page is reported, its Next neighbour is not known yet.
    assert seen[0].count(GREY_NEXT) == 2


def test_page_that_cannot_be_relinked_keeps_working(out, monkeypatch):
    import batch

    urls, blog = pages(out, 1, 2)

    real_write = batch.write_page

    def fail_for_first_page(html, path):  # only pass 2 goes through batch.write_page
        if path.name == "index11-01.html":
            raise OutputError("ディスクがいっぱいです / disk full")
        real_write(html, path)

    monkeypatch.setattr(batch, "write_page", fail_for_first_page)
    result, _ = run(urls, out, blog)

    first, second = result.succeeded
    assert nav_of(first) == (GREY_PREV, GREY_NEXT)  # pass-1 page left intact
    assert any("Prev/Next" in w and "disk full" in w for w in first.warnings)
    assert nav_of(second) == (prev_link("index11-01.html"), GREY_NEXT)
    assert second.warnings == []


# --------------------------------------------------------------------------
# list.html
# --------------------------------------------------------------------------
from batch import LIST_NAME, list_needs_confirmation, list_title  # noqa: E402

HAND_MADE = "<html><body>手作りの一覧</body></html>"


def list_html(out):
    return (out / LIST_NAME).read_text(encoding="utf-8")


def list_links(html):
    import re
    return re.findall(r'<a href="(index[^"]+)">([^<]*)</a>', html)


def test_list_links_every_converted_page_in_file_order(out):
    urls, blog = pages(out, 5, 1, 3)

    result, _ = run(urls, out, blog, h2="ツーリング", h3="2026年", title="秋のツーリング")

    assert result.list_path == out / "list.html" and result.list_error is None
    html = list_html(out)
    assert list_links(html) == [("index11-05.html", "2026/11/05 記事5"),
                                ("index11-01.html", "2026/11/01 記事1"),
                                ("index11-03.html", "2026/11/03 記事3")]
    assert "<title>秋のツーリング</title>" in html
    assert "<h2>ツーリング</h2>" in html and "<h3>2026年</h3>" in html
    assert 'charset=UTF-8' in html and "Shift_JIS" not in html
    assert '<a href="../../../index.html">戻る</a>' in html  # as in the sample
    assert html.startswith("<!DOCTYPE HTML")


def test_list_skips_failed_entries(out):
    urls, blog = pages(out, 1, 2, 3, missing=(2,))
    run(urls, out, blog)
    assert [href for href, _ in list_links(list_html(out))] == ["index11-01.html",
                                                                  "index11-03.html"]


def test_the_pages_list_link_finds_the_list(out):
    urls, blog = pages(out, 1)
    result, _ = run(urls, out, blog)
    page = result.succeeded[0].html_path
    assert '<a href="list.html">一覧へ</a>' in page.read_text(encoding="utf-8")
    assert (page.parent / "list.html").is_file()


@pytest.mark.parametrize(
    "title, h2, h3, expected",
    [
        ("題名", "H2", "H3", "題名"),
        ("  ", "H2", "H3", "H2"),
        ("", "", "H3", "H3"),
        ("", " ", "", "一覧"),
    ],
)
def test_list_title_default(title, h2, h3, expected):
    assert list_title(title, h2, h3) == expected


def test_list_text_is_escaped(out):
    url = entry_url(2026, 11, 1)
    blog = FakeBlog({url: entry_page("A &amp; B &lt;script&gt;", 2026, 11, 1)})
    run([url], out, blog, h2="<b>太字</b>")
    html = list_html(out)
    assert "<script>" not in html and "<b>太字</b>" not in html
    assert "A &amp; B &lt;script&gt;</a>" in html and "&lt;b&gt;太字&lt;/b&gt;" in html


def test_list_made_by_the_tool_is_replaced_with_only_this_batch(out):
    urls, blog = pages(out, 1, 2)
    run(urls, out, blog)
    assert not list_needs_confirmation(out)

    urls, blog = pages(out, 3)
    result, _ = run(urls, out, blog)

    assert result.list_error is None
    assert [href for href, _ in list_links(list_html(out))] == ["index11-03.html"]


def test_hand_made_list_needs_confirmation(out):
    assert not list_needs_confirmation(out)  # no list.html yet
    (out / "list.html").write_text(HAND_MADE, encoding="utf-8")
    assert list_needs_confirmation(out)


def test_hand_made_list_is_kept_without_permission(out):
    (out / "list.html").write_text(HAND_MADE, encoding="utf-8")
    urls, blog = pages(out, 1)

    result, _ = run(urls, out, blog)

    assert list_html(out) == HAND_MADE
    assert result.list_path is None and "not made by this tool" in result.list_error
    assert len(result.succeeded) == 1  # the pages themselves were still converted


def test_hand_made_list_is_replaced_with_permission(out):
    (out / "list.html").write_text(HAND_MADE, encoding="utf-8")
    urls, blog = pages(out, 1)

    result, _ = run(urls, out, blog, replace_list=True)

    assert result.list_error is None and list_links(list_html(out))
    assert not list_needs_confirmation(out)  # it is now the tool's own list


def test_list_is_untouched_when_every_entry_fails(out):
    urls, blog = pages(out, 1, 2, missing=(1, 2))
    (out / "list.html").write_text(HAND_MADE, encoding="utf-8")

    result, _ = run(urls, out, blog, replace_list=True)

    assert result.succeeded == [] and result.list_path is None and result.list_error is None
    assert list_html(out) == HAND_MADE


def test_no_list_is_created_when_every_entry_fails(out):
    urls, blog = pages(out, 1, missing=(1,))
    run(urls, out, blog)
    assert not (out / "list.html").exists()


def test_list_write_error_is_reported_not_raised(out, monkeypatch):
    import batch

    real_write = batch.write_page

    def fail_for_list(html, path):
        if path.name == "list.html":
            raise OutputError("ディスクがいっぱいです / disk full")
        real_write(html, path)

    monkeypatch.setattr(batch, "write_page", fail_for_list)
    urls, blog = pages(out, 1)
    result, _ = run(urls, out, blog)

    assert result.list_path is None and "disk full" in result.list_error
    assert result.succeeded[0].html_path.is_file()
