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
    progress, results = [], []

    result, pauses = run(urls, out, blog, h2="ツーリング", h3="2026年",
                         progress=lambda *a: progress.append(a), on_result=results.append)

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
        "11-03-2_files", "11-03_files", "index11-03-2.html", "index11-03.html"]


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


def test_batch_pages_start_with_greyed_out_navigation(out):
    url = entry_url(2026, 11, 1)
    result, _ = run([url], out, FakeBlog({url: entry_page("A", 2026, 11, 1)}))
    html = result.succeeded[0].html_path.read_text(encoding="utf-8")
    # Stage B-3 replaces these with the real neighbours once all entries are done.
    assert html.count('<a ><font color="grey">Prev 前へ</font></a>') == 2
    assert html.count('<a ><font color="grey">Next 次へ</font></a>') == 2
