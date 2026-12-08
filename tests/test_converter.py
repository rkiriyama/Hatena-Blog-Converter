"""Rendering the page template and saving a converted entry.

Rendering tests use the saved fixtures; saving tests write into pytest's
``tmp_path`` and use a fake session, so nothing touches the network.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from converter import PageOptions, render_page, save_entry, write_page
from downloader import OutputExistsError, plan_for_name, plan_output, read_source_url
from scraper import (
    BlogEntry,
    Comment,
    ImageBlock,
    TextBlock,
    parse_comments,
    parse_entry,
    scrape_entry,
)

FIXTURES = Path(__file__).parent / "fixtures"
BLOG = "https://skiri251.hatenablog.com"
SAMPLE_URL = f"{BLOG}/entry/2026/01/01/000000_1"
TABLE_URL = f"{BLOG}/entry/2026/11/02/050000"
COMMENTS_URL = f"{BLOG}/entry/2026/11/03/050000"
COMMENTS_ENTRY_ID = "14729835035333281930"
CDN = "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261127"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-data"
PACIFIC = timezone(timedelta(hours=-8))


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def sample_entry() -> BlogEntry:
    return parse_entry(read("sample_entry.html"), SAMPLE_URL)


def make_entry(blocks=None, comments=None, title="T", url=f"{BLOG}/entry/2026/11/03/050000"):
    return BlogEntry(url=url, entry_id="1", title=title, published=date(2026, 11, 3),
                     slug="050000", blocks=blocks or [], comments=comments or [])


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------
def test_page_keeps_sample_layout_and_fixed_links():
    html = render_page(sample_entry())

    assert html.startswith('<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN"')
    assert '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">' in html
    assert '<link href="../res/styles.css" rel=stylesheet>' in html
    assert "<title>THIS IS THE TITLE</title>" in html
    # Navigation: prev/next are placeholders, list/back keep the sample's links.
    assert html.count('<a href="#">前へ</a>') == 2
    assert html.count('<a href="#">次へ</a>') == 2
    assert html.count('<a href="list.html">一覧へ</a>') == 2
    assert '<a href="../../../index.html">戻る</a>' in html


def test_single_mode_has_empty_headings():
    html = render_page(sample_entry())
    assert "\t\t\t<h2></h2>\n\t\t\t<h3></h3>\n" in html


def test_batch_options_fill_headings_and_both_navigation_bars():
    options = PageOptions(h2="ツーリング記録", h3="2026 <秋> & 冬",
                          prev_href="index10-30.html", next_href="index11-01.html")
    html = render_page(sample_entry(), options=options)

    assert "<h2>ツーリング記録</h2>" in html
    assert "<h3>2026 &lt;秋&gt; &amp; 冬</h3>" in html  # escaped like the title
    assert html.count('<a href="index10-30.html">前へ</a>') == 2
    assert html.count('<a href="index11-01.html">次へ</a>') == 2
    assert html.count('<a href="list.html">一覧へ</a>') == 2
    assert 'href="#"' not in html


@pytest.mark.parametrize(
    "prev_href, next_href, grey_prev, grey_next",
    [(None, "b.html", 2, 0), ("a.html", None, 0, 2), (None, None, 2, 2)],
)
def test_missing_neighbour_is_greyed_out_as_in_the_spec(prev_href, next_href,
                                                         grey_prev, grey_next):
    html = render_page(sample_entry(),
                       options=PageOptions(prev_href=prev_href, next_href=next_href))
    assert html.count('<a ><font color="grey">前へ</font></a>') == grey_prev
    assert html.count('<a ><font color="grey">次へ</font></a>') == grey_next


def test_save_entry_passes_page_options(output_root):
    entry = sample_entry()
    options = PageOptions(h2="見出し", prev_href=None, next_href=None)

    result = save_entry(entry, plan_output(entry, output_root), session=FakeSession(),
                        options=options)

    html = result.html_path.read_text(encoding="utf-8")
    assert "<h2>見出し</h2>" in html and html.count('color="grey"') == 4


def test_page_has_no_template_notes_or_jinja_leftovers():
    html = render_page(sample_entry())
    for leftover in ("<--", "THIS IS HOW", "COMMNET", "THIS IS THE AUTHOR", "{{", "{%", "{#"):
        assert leftover not in html


def test_page_records_its_source_url(tmp_path):
    url = f"{BLOG}/entry/2026/11/03/050000?a=1&b=2"  # '&' must survive escaping
    page = tmp_path / "page.html"
    page.write_text(render_page(make_entry(url=url)), encoding="utf-8")
    assert read_source_url(page) == url


def test_title_and_first_text_share_the_first_cell():
    entry = sample_entry()
    html = render_page(entry)
    assert (
        f"<h3>{entry.published:%Y/%m/%d} THIS IS THE TITLE</h3>\n"
        "<p>THIS IS THE MAIN ENTRY.</p>\n"
    ) in html


def test_images_use_the_spec_tag():
    entry = sample_entry()
    entry.blocks[1].local_src = "./01-01_1_files/20261127223156.jpg"

    html = render_page(entry)

    assert '<p><img class="image" src="./01-01_1_files/20261127223156.jpg" border=1><br>' in html
    # A failed download keeps the online address.
    assert f'<img class="image" src="{CDN}/20261127070009.jpg" border=1>' in html


def test_date_goes_before_the_heading_but_not_the_head_title():
    html = render_page(make_entry(title="秋 <旅> & 冬"))
    assert "<h3>2026/11/03 秋 &lt;旅&gt; &amp; 冬</h3>" in html
    assert "<title>秋 &lt;旅&gt; &amp; 冬</title>" in html


def test_entry_starting_with_an_image():
    html = render_page(make_entry(blocks=[ImageBlock("./x_files/a.jpg"), TextBlock("<p>後</p>")]))
    assert "<h3>2026/11/03 T</h3>\n\t\t</td>" in html  # title alone in its cell
    assert html.index('src="./x_files/a.jpg"') < html.index("<p>後</p>")


def test_plain_text_is_escaped_but_article_html_is_not():
    entry = make_entry(
        title="<b>A&B</b>",
        blocks=[TextBlock("<p><strong>太字</strong></p>")],
        comments=[Comment("<script>", datetime(2026, 1, 1, tzinfo=timezone.utc), "<p>x</p>")],
    )
    html = render_page(entry)

    assert "<title>&lt;b&gt;A&amp;B&lt;/b&gt;</title>" in html
    assert "<strong>太字</strong>" in html
    assert "&lt;script&gt;" in html and "<script>" not in html


def test_table_entry_keeps_its_table():
    html = render_page(parse_entry(read("entry_with_table.html"), TABLE_URL))
    assert "<td>Mojave</td>" in html


# --------------------------------------------------------------------------
# Comments
# --------------------------------------------------------------------------
def comments_from_fixture():
    data = json.loads(read("comments_api_response.json"))
    return parse_comments(data, COMMENTS_ENTRY_ID, COMMENTS_URL)[0]


def test_comments_show_author_and_time_oldest_first():
    html = render_page(make_entry(comments=comments_from_fixture()), timezone=timezone.utc)

    first = html.index("id:kurousagigaiden (2026/11/03 23:51)")
    second = html.index("id:skiri251 (2026/11/04 00:03)")
    assert first < second
    assert '<p style="font-weight:bold">\n\t\tid:kurousagigaiden (2026/11/03 23:51)\n\t\t</p>' in html
    assert html.count("<!-----") == 6  # one separator per comment, as in the sample


def test_comment_times_use_the_given_time_zone():
    # 23:51 UTC is 15:51 in California (PST, UTC-8).
    html = render_page(make_entry(comments=comments_from_fixture()), timezone=PACIFIC)
    assert "id:kurousagigaiden (2026/11/03 15:51)" in html


def test_comment_times_default_to_this_computers_zone():
    posted = datetime(2026, 11, 3, 23, 51, tzinfo=timezone.utc)
    expected = posted.astimezone().strftime("%Y/%m/%d %H:%M")
    html = render_page(make_entry(comments=[Comment("ポン吉", posted, "<p>x</p>")]))
    assert f"ポン吉 ({expected})" in html


def test_comment_without_paragraph_is_wrapped():
    comment = Comment("ポン吉", datetime(2026, 1, 1, tzinfo=timezone.utc), "こんにちは")
    assert "<p>こんにちは</p>" in render_page(make_entry(comments=[comment]))


def test_no_comments_keeps_heading_and_nothing_else():
    html = render_page(make_entry())
    assert "<h3>コメント</h3>" in html
    assert "<!-----" not in html and "font-weight:bold" not in html


# --------------------------------------------------------------------------
# Saving
# --------------------------------------------------------------------------
def image_response():
    response = requests.Response()
    response.status_code = 200
    response._content = JPEG
    response._content_consumed = True
    response.headers["Content-Type"] = "image/jpeg"
    return response


def text_response(text: str, content_type="text/html; charset=utf-8"):
    response = requests.Response()
    response.status_code = 200
    response._content = text.encode("utf-8")
    response.headers["Content-Type"] = content_type
    return response


class FakeSession:
    """Entry page, comment API or image, depending on the URL."""

    def __init__(self, page=""):
        self.page = page
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        if "/api/entry/info" in url:
            return text_response("{}", "application/json")
        if "/entry/" in url:
            return text_response(self.page)
        return image_response()


@pytest.fixture
def output_root(tmp_path):
    root = tmp_path / "ブログ 保存先"
    root.mkdir()
    return root


def test_save_entry_writes_page_and_images(output_root):
    entry = sample_entry()
    plan = plan_output(entry, output_root)

    result = save_entry(entry, plan, session=FakeSession())

    page = output_root / "2026" / "index01-01_1.html"
    assert result.html_path == page
    assert (result.images_saved, result.images_total, result.warnings) == (2, 2, [])
    assert (output_root / "2026" / "01-01_1_files" / "20261127223156.jpg").read_bytes() == JPEG
    raw = page.read_bytes()
    assert b"\r\n" not in raw  # LF line endings
    html = raw.decode("utf-8")  # valid UTF-8
    assert 'src="./01-01_1_files/20261127223156.jpg" border=1>' in html
    assert "（これが日本語の文字）" in html
    assert sorted(p.name for p in page.parent.iterdir()) == ["01-01_1_files", "index01-01_1.html"]


def test_second_conversion_is_recognised_and_needs_confirmation(output_root):
    save_entry(sample_entry(), plan_output(sample_entry(), output_root), session=FakeSession())

    entry = sample_entry()
    plan = plan_output(entry, output_root)  # same name again, thanks to the meta tag
    assert plan.already_exists and plan.html_path.name == "index01-01_1.html"

    page = plan.html_path
    before = page.read_bytes()
    with pytest.raises(OutputExistsError):
        save_entry(entry, plan, session=FakeSession())
    assert page.read_bytes() == before  # nothing was written

    save_entry(entry, plan, session=FakeSession(), overwrite=True)
    assert page.exists()


def test_save_with_user_chosen_name(output_root):
    entry = sample_entry()
    plan = plan_for_name(entry, output_root, "初日の出")

    save_entry(entry, plan, session=FakeSession())

    html = (output_root / "2026" / "初日の出.html").read_text(encoding="utf-8")
    assert 'src="./初日の出_files/20261127223156.jpg"' in html


def test_write_page_replaces_old_file_and_leaves_no_temp(tmp_path):
    page = tmp_path / "index.html"
    page.write_text("old", encoding="utf-8")

    write_page("新しい\n", page)

    assert page.read_text(encoding="utf-8") == "新しい\n"
    assert [p.name for p in tmp_path.iterdir()] == ["index.html"]


def test_whole_pipeline_as_the_gui_runs_it(output_root):
    """Fetch -> suggested name -> save, with one shared session, as in gui.py."""
    session = FakeSession(page=read("sample_entry.html"))

    entry = scrape_entry(SAMPLE_URL, session=session)
    result = save_entry(entry, plan_output(entry, output_root), session=session)

    assert result.html_path.name == "index01-01_1.html"
    assert result.images_saved == 2
    assert session.requested[0] == SAMPLE_URL
    assert any("/api/entry/info" in u for u in session.requested)
