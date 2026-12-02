"""Stage 4 tests: output naming, image downloads and image link rewriting.

Every test writes into pytest's ``tmp_path`` (a fresh temporary folder) and
uses a fake session, so nothing touches the network or the real output.
"""

from datetime import date
from pathlib import Path

import pytest
import requests

from downloader import (
    Existing,
    InvalidNameError,
    OutputError,
    OutputExistsError,
    base_name,
    describe_existing,
    download_images,
    filename_from_url,
    images_dir_name_for,
    localize_images,
    make_unique,
    normalize_page_name,
    plan_for_name,
    plan_output,
)
from scraper import BlogEntry, ImageBlock, TextBlock

BLOG = "https://skiri251.hatenablog.com"
CDN = "https://cdn-ak.f.st-hatena.com/images/fotolife/s/skiri251/20261104"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-data"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def make_entry(url=f"{BLOG}/entry/2026/11/03/050000", published=date(2026, 11, 3), blocks=None):
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    return BlogEntry(url=url, entry_id="1", title="T", published=published, slug=slug,
                     blocks=blocks or [])


def write_generated_page(path: Path, source_url: str) -> None:
    """Simulate a page written by a previous conversion."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<html><head><meta name="hatena-source-url" content="{source_url}"></head></html>',
        encoding="utf-8",
    )


def image_response(body=JPEG, content_type="image/jpeg", status=200):
    response = requests.Response()
    response.status_code = status
    response._content = body
    response._content_consumed = True  # lets iter_content() replay _content
    response.reason = "test"
    response.headers["Content-Type"] = content_type
    return response


class FakeSession:
    """Returns a prepared response (or raises) per URL; records requests."""

    def __init__(self, responses: dict):
        self.responses = responses
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        result = self.responses.get(url, image_response())
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def output_root(tmp_path):
    """An output folder whose path contains Japanese characters and a space."""
    root = tmp_path / "ブログ 保存先"
    root.mkdir()
    return root


# --------------------------------------------------------------------------
# Naming and planning
# --------------------------------------------------------------------------
def test_base_name_uses_date_and_hatena_suffix():
    assert base_name(make_entry()) == "11-03"
    sample = make_entry(f"{BLOG}/entry/2026/01/01/000000_1", date(2026, 1, 1))
    assert base_name(sample) == "01-01_1"


def test_plan_for_new_entry(output_root):
    plan = plan_output(make_entry(), output_root)

    assert plan.html_path == output_root / "2026" / "index11-03.html"
    assert plan.images_dir == output_root / "2026" / "11-03_files"
    assert plan.already_exists is False
    assert not (output_root / "2026").exists()  # planning writes nothing


def test_plan_recognises_same_entry_converted_before(output_root):
    entry = make_entry()
    write_generated_page(output_root / "2026" / "index11-03.html", entry.url)

    plan = plan_output(entry, output_root)

    assert plan.already_exists is True
    assert plan.html_path.name == "index11-03.html"


def test_plan_matches_url_ignoring_scheme_and_trailing_slash(output_root):
    entry = make_entry()
    write_generated_page(output_root / "2026" / "index11-03.html",
                         entry.url.replace("https://", "http://") + "/")
    assert plan_output(entry, output_root).already_exists is True


def test_plan_skips_name_used_by_a_different_entry(output_root):
    write_generated_page(output_root / "2026" / "index11-03.html", f"{BLOG}/entry/2026/11/03/120000")

    plan = plan_output(make_entry(), output_root)

    assert plan.html_path.name == "index11-03-2.html"
    assert plan.images_dir.name == "11-03-2_files"
    assert plan.already_exists is False


def test_plan_never_claims_a_hand_made_page(output_root):
    hand_made = output_root / "2026" / "index11-03.html"
    hand_made.parent.mkdir()
    hand_made.write_text("<html>my own page</html>", encoding="utf-8")

    assert plan_output(make_entry(), output_root).html_path.name == "index11-03-2.html"


def test_plan_skips_leftover_image_folder(output_root):
    (output_root / "2026" / "11-03_files").mkdir(parents=True)
    assert plan_output(make_entry(), output_root).html_path.name == "index11-03-2.html"


def test_plan_rejects_missing_or_invalid_output_folder(tmp_path):
    with pytest.raises(OutputError):
        plan_output(make_entry(), tmp_path / "does-not-exist")
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    with pytest.raises(OutputError):
        plan_output(make_entry(), a_file)


# --------------------------------------------------------------------------
# A page name typed by the user
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "html_name, expected",
    [
        ("index11-03.html", "11-03_files"),
        ("index11-03-2.html", "11-03-2_files"),
        ("trip.html", "trip_files"),
        ("旅行 記録.html", "旅行 記録_files"),
        ("index.html", "index_files"),
    ],
)
def test_image_folder_follows_page_name(html_name, expected):
    assert images_dir_name_for(html_name) == expected


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("trip", "trip.html"),
        ("  trip.html ", "trip.html"),
        ("TRIP.HTML", "TRIP.HTML"),
        ("old.htm", "old.htm"),
        ("北海道ツーリング", "北海道ツーリング.html"),
    ],
)
def test_normalize_page_name_adds_html(typed, expected):
    assert normalize_page_name(typed) == expected


@pytest.mark.parametrize(
    "typed", ["", "   ", ".html", "a/b", "a\\b", "what?", 'a"b', "con", "trip .html", "x" * 101]
)
def test_normalize_page_name_rejects_unusable_names(typed):
    with pytest.raises(InvalidNameError):
        normalize_page_name(typed)


def test_plan_for_free_typed_name(output_root):
    plan = plan_for_name(make_entry(), output_root, "trip")

    assert plan.html_path == output_root / "2026" / "trip.html"
    assert plan.images_dir == output_root / "2026" / "trip_files"
    assert plan.existing is None and plan.already_exists is False


@pytest.mark.parametrize(
    "setup, expected",
    [
        (lambda p, url: write_generated_page(p, url), Existing.SAME_ENTRY),
        (lambda p, url: write_generated_page(p, f"{BLOG}/entry/other"), Existing.OTHER_ENTRY),
        (lambda p, url: p.write_text("<html>hand-made</html>", encoding="utf-8"),
         Existing.OTHER_PAGE),
        (lambda p, url: (p.parent / "trip_files").mkdir(), Existing.IMAGE_FOLDER),
    ],
)
def test_typed_name_that_exists_is_reported_not_skipped(output_root, setup, expected):
    entry = make_entry()
    page = output_root / "2026" / "trip.html"
    page.parent.mkdir()
    setup(page, entry.url)

    plan = plan_for_name(entry, output_root, "trip.html")

    assert plan.html_path == page  # the user's choice is kept
    assert plan.existing is expected and plan.already_exists is True


def test_overwrite_message_mentions_image_folder(output_root):
    page = output_root / "2026" / "index10-26.html"
    page.parent.mkdir()
    page.write_text("<html>hand-made</html>", encoding="utf-8")
    (output_root / "2026" / "10-26_files").mkdir()

    message = describe_existing(plan_for_name(make_entry(), output_root, "index10-26"))

    assert "did not create" in message
    assert "10-26_files will be replaced" in message


def test_typed_name_over_other_page_needs_confirmation(output_root):
    entry = entry_with_images(f"{CDN}/1.jpg")
    page = output_root / "2026" / "trip.html"
    page.parent.mkdir()
    page.write_text("<html>hand-made</html>", encoding="utf-8")
    plan = plan_for_name(entry, output_root, "trip")

    with pytest.raises(OutputExistsError):
        download_images(entry, plan, session=FakeSession({}))

    mapping = download_images(entry, plan, session=FakeSession({}), overwrite=True)
    assert mapping == {f"{CDN}/1.jpg": "./trip_files/1.jpg"}


# --------------------------------------------------------------------------
# File names
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "url, content_type, expected",
    [
        (f"{CDN}/20261104004235.jpg", "image/jpeg", "20261104004235.jpg"),
        ("https://x/a/IMG_0001.JPG", "", "IMG_0001.jpg"),
        ("https://x/%E5%86%99%E7%9C%9F.png", "", "写真.png"),  # Japanese name, %-encoded
        ("https://x/photo", "image/png", "photo.png"),  # extension from Content-Type
        ("https://x/photo", "", "photo.img"),
        ("https://x/a%3Ab%2Ac.jpg", "", "a_b_c.jpg"),  # ':' and '*' are invalid on Windows
        ("https://x/CON.jpg", "", "_CON.jpg"),  # reserved device name
        ("https://x/", "image/gif", "image.gif"),  # no name at all
        (f"https://x/{'a' * 300}.jpg", "", f"{'a' * 100}.jpg"),
    ],
)
def test_filename_from_url(url, content_type, expected):
    assert filename_from_url(url, content_type) == expected


def test_make_unique_ignores_case_like_windows():
    used = set()
    assert make_unique("a.jpg", used) == "a.jpg"
    assert make_unique("A.JPG", used) == "A_2.JPG"
    assert make_unique("a.jpg", used) == "a_3.jpg"
    assert make_unique("noext", used) == "noext"
    assert make_unique("noext", used) == "noext_2"


# --------------------------------------------------------------------------
# Downloading
# --------------------------------------------------------------------------
def entry_with_images(*urls):
    blocks = [TextBlock("<p>本文</p>")] + [ImageBlock(u) for u in urls]
    return make_entry(blocks=blocks)


def test_download_saves_images_and_returns_relative_paths(output_root):
    entry = entry_with_images(f"{CDN}/1.jpg", f"{CDN}/2.jpg")
    plan = plan_output(entry, output_root)
    progress = []

    mapping = download_images(entry, plan, session=FakeSession({}),
                              progress=lambda done, total: progress.append((done, total)))

    assert mapping == {f"{CDN}/1.jpg": "./11-03_files/1.jpg", f"{CDN}/2.jpg": "./11-03_files/2.jpg"}
    assert (plan.images_dir / "1.jpg").read_bytes() == JPEG
    assert progress == [(1, 2), (2, 2)]
    assert entry.warnings == []
    assert [p.name for p in plan.images_dir.parent.iterdir()] == ["11-03_files"]  # no .partial left


def test_same_url_is_downloaded_once_and_same_name_gets_suffix(output_root):
    entry = entry_with_images(f"{CDN}/a.jpg", "https://other.example/a.jpg", f"{CDN}/a.jpg")
    session = FakeSession({})

    mapping = download_images(entry, plan_output(entry, output_root), session=session)

    assert session.requested == [f"{CDN}/a.jpg", "https://other.example/a.jpg"]
    assert mapping == {f"{CDN}/a.jpg": "./11-03_files/a.jpg",
                       "https://other.example/a.jpg": "./11-03_files/a_2.jpg"}


def test_failed_downloads_become_warnings_and_others_continue(output_root):
    bad = {
        f"{CDN}/404.jpg": image_response(status=404),
        f"{CDN}/down.jpg": requests.exceptions.ConnectionError(),
        f"{CDN}/page.jpg": image_response(b"<html>", content_type="text/html"),
    }
    entry = entry_with_images(*bad, f"{CDN}/ok.jpg")

    mapping = download_images(entry, plan_output(entry, output_root), session=FakeSession(bad))

    assert list(mapping) == [f"{CDN}/ok.jpg"]
    assert len(entry.warnings) == 3
    assert "HTTP 404" in entry.warnings[0]
    assert "not an image" in entry.warnings[2]


def test_entry_without_images_creates_no_image_folder(output_root):
    entry = make_entry(blocks=[TextBlock("<p>文字だけ</p>")])
    plan = plan_output(entry, output_root)

    assert download_images(entry, plan, session=FakeSession({})) == {}
    assert not plan.images_dir.exists()


def test_existing_entry_requires_confirmation(output_root):
    entry = entry_with_images(f"{CDN}/1.jpg")
    write_generated_page(output_root / "2026" / "index11-03.html", entry.url)
    plan = plan_output(entry, output_root)

    with pytest.raises(OutputExistsError):
        download_images(entry, plan, session=FakeSession({}))


def test_overwrite_replaces_old_images(output_root):
    entry = entry_with_images(f"{CDN}/new.jpg")
    write_generated_page(output_root / "2026" / "index11-03.html", entry.url)
    old_dir = output_root / "2026" / "11-03_files"
    old_dir.mkdir()
    (old_dir / "stale.jpg").write_bytes(b"old")

    download_images(entry, plan_output(entry, output_root), session=FakeSession({}), overwrite=True)

    assert sorted(p.name for p in old_dir.iterdir()) == ["new.jpg"]


# --------------------------------------------------------------------------
# Rewriting image references
# --------------------------------------------------------------------------
def test_localize_images_sets_local_paths_and_keeps_failed_ones_online():
    table_html = f'<table><tr><td><img src="{CDN}/t.jpg"></td></tr></table>'
    entry = make_entry(blocks=[
        ImageBlock(f"{CDN}/ok.jpg"),
        ImageBlock(f"{CDN}/failed.jpg"),
        TextBlock(table_html),
    ])
    mapping = {f"{CDN}/ok.jpg": "./11-03_files/ok.jpg", f"{CDN}/t.jpg": "./11-03_files/t.jpg"}

    localize_images(entry, mapping)

    assert entry.blocks[0].src == "./11-03_files/ok.jpg"
    assert entry.blocks[1].src == f"{CDN}/failed.jpg"  # failed: still the online copy
    assert '<img class="image" src="./11-03_files/t.jpg" border="1">' in entry.blocks[2].html
