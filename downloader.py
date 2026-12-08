"""Decide where an entry is saved, download its images and point the HTML at them.

Output layout (approved in PROJECT_PLAN.md)::

    <output folder>/
        2026/
            index11-03.html          <- the page (written by converter.py)
            11-03_files/             <- its images (written here)
                20261104004235.jpg
            index01-01_1.html        <- 2nd entry with the same timestamp ("_1" from the URL)
            01-01_1_files/
            index11-03-2.html        <- a *different* entry that would collide ("-2")
            11-03-2_files/

Every generated page records its source URL in
``<meta name="hatena-source-url" content="...">``. That is how
:func:`plan_output` tells "this same entry was converted before" (ask the
user before overwriting) from "another page already uses this name" (pick
the next free name and never touch it).

The automatic name is only a suggestion: the user may type another page name,
which :func:`plan_for_name` checks. The image folder always follows the page
name (``trip.html`` -> ``trip_files``).

Typical use::

    plan = plan_output(entry, output_root)           # the suggestion
    plan = plan_for_name(entry, output_root, typed)  # if the user changed it
    if plan.already_exists:      # ask the user first; pass overwrite=True if they agree
        print(describe_existing(plan))
    mapping = download_images(entry, plan, overwrite=True)
    localize_images(entry, mapping)
"""

from __future__ import annotations

import itertools
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from http_client import DEFAULT_TIMEOUT, create_session
from scraper import HTML_OUTPUT, BlogEntry, ImageBlock, TextBlock

SOURCE_META_NAME = "hatena-source-url"

# Extensions for images whose URL has none.
EXTENSION_FOR_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
}
# Characters Windows does not allow in file names, plus control characters.
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Names Windows reserves for devices, with or without an extension.
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)}
MAX_STEM_LENGTH = 100
# Windows' classic path limit (MAX_PATH = 260, including the final NUL).
# Long paths can be enabled in Windows, but it is off by default and
# Explorer and some browsers still struggle with them, so we stay below it.
MAX_PATH_LENGTH = 259
PARTIAL_EXTRA = len("..partial")  # ".<name>.partial" temporary names are this much longer
IMAGE_NAME_RESERVE = 10  # room for "_NN" and an extension such as ".jpeg"
MIN_IMAGE_STEM = 20  # refuse paths that leave less room than this for image names


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class OutputError(Exception):
    """The output folder cannot be used. The message is meant for the user."""


class InvalidNameError(OutputError):
    """The file name the user typed cannot be used."""


class OutputExistsError(OutputError):
    """Output with the chosen name exists and overwriting was not confirmed."""

    def __init__(self, plan: OutputPlan):
        super().__init__(describe_existing(plan))
        self.plan = plan


class ImageDownloadError(Exception):
    """One image could not be downloaded (reported as a warning, not fatal)."""


# ---------------------------------------------------------------------------
# Output location
# ---------------------------------------------------------------------------
class Existing(Enum):
    """What already uses a chosen name (``None`` in a plan means nothing does)."""

    SAME_ENTRY = "same entry"  # converted from this URL before
    OTHER_ENTRY = "other entry"  # converted from a different URL
    OTHER_PAGE = "other page"  # a page this tool did not create (e.g. hand-made)
    IMAGE_FOLDER = "image folder"  # no page, but the image folder exists


@dataclass
class OutputPlan:
    """Where one entry's page and images go."""

    html_path: Path  # e.g. <root>/2026/index11-03.html
    images_dir: Path  # e.g. <root>/2026/11-03_files
    existing: Existing | None = None

    @property
    def already_exists(self) -> bool:
        """True if saving would overwrite something (so the user must confirm)."""
        return self.existing is not None

    @property
    def images_dir_name(self) -> str:
        return self.images_dir.name


def describe_existing(plan: OutputPlan) -> str:
    """A bilingual message for the overwrite question in the GUI."""
    what = {
        Existing.SAME_ENTRY: ("この記事は既に変換されています。",
                              "This entry has already been converted"),
        Existing.OTHER_ENTRY: ("この名前は別の記事に使われています。",
                               "This name is used by a different entry"),
        Existing.OTHER_PAGE: ("この名前のページが既にあります（本ツール以外で作成）。",
                              "A page with this name exists that this tool did not create"),
        Existing.IMAGE_FOLDER: ("この名前の画像フォルダが既にあります。",
                                "An image folder with this name already exists"),
    }.get(plan.existing, ("", "Nothing is overwritten"))
    message = f"{what[0]} / {what[1]}: {plan.html_path.name}"
    if plan.images_dir.exists():
        message += (f"\n画像フォルダ {plan.images_dir.name} も置き換えられます。 / "
                    f"Its image folder {plan.images_dir.name} will be replaced too.")
    return message


def base_name(entry: BlogEntry) -> str:
    """``MM-DD``, plus Hatena's same-timestamp suffix if the URL has one."""
    name = entry.published.strftime("%m-%d")
    if entry.same_day_suffix is not None:
        name += f"_{entry.same_day_suffix}"
    return name


def read_source_url(html_path: Path) -> str | None:
    """Return the source URL recorded in a page we generated, or None."""
    try:
        text = html_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(
        rf'<meta\s+name="{SOURCE_META_NAME}"\s+content="([^"]*)"', text, re.IGNORECASE
    )
    return unescape(match.group(1)) if match else None


def entry_key(url: str) -> tuple[str, str]:
    """What identifies an entry URL: host and path, ignoring http/https and a
    trailing slash. Used to recognise our own pages and duplicate URLs."""
    parts = urlsplit(url)
    return parts.netloc.lower(), parts.path.rstrip("/")


def _same_entry(url_a: str | None, url_b: str) -> bool:
    """Compare entry URLs, ignoring http/https and a trailing slash."""
    return bool(url_a) and entry_key(url_a) == entry_key(url_b)


def check_output_root(output_root: Path) -> Path:
    """Make sure the chosen output folder exists and is a folder."""
    output_root = Path(output_root)
    if not output_root.exists():
        raise OutputError(
            f"出力フォルダが見つかりません。 / The output folder does not exist: {output_root}"
        )
    if not output_root.is_dir():
        raise OutputError(
            f"出力先がフォルダではありません。 / The output location is not a folder: {output_root}"
        )
    return output_root


def images_dir_name_for(html_name: str) -> str:
    """The image folder that belongs to a page: ``index11-03.html`` -> ``11-03_files``.

    A leading ``index`` is dropped (matching the sample site); other names
    keep their stem: ``trip.html`` -> ``trip_files``, ``index.html`` -> ``index_files``.
    """
    stem = Path(html_name).stem
    if stem.lower().startswith("index") and len(stem) > len("index"):
        stem = stem[len("index"):]
    return f"{stem}_files"


def normalize_page_name(typed: str) -> str:
    """Check a page file name typed by the user and return it with ``.html``.

    Raises:
        InvalidNameError: with a bilingual message saying what is wrong.
    """
    name = typed.strip()
    if not name.lower().endswith((".html", ".htm")):
        name += ".html"
    stem = name.rpartition(".")[0]  # not Path.stem: Path(".html").stem is ".html"
    if not stem.strip(" ."):
        raise InvalidNameError("ファイル名を入力してください。 / Please enter a file name.")
    if INVALID_FILENAME_CHARS.search(name):
        raise InvalidNameError(
            'ファイル名に \\ / : * ? " < > | は使えません。 / '
            f'A file name cannot contain \\ / : * ? " < > |: {name}'
        )
    if stem.endswith((" ", ".")):
        raise InvalidNameError(
            "ファイル名の末尾に空白や「.」は使えません。 / "
            f"A file name cannot end with a space or a dot: {name}"
        )
    if stem.upper() in RESERVED_NAMES:
        raise InvalidNameError(
            f"「{stem}」はWindowsで使えない名前です。 / "
            f"“{stem}” is a name reserved by Windows."
        )
    if len(stem) > MAX_STEM_LENGTH:
        raise InvalidNameError(
            f"ファイル名が長すぎます（{MAX_STEM_LENGTH}文字まで）。 / "
            f"The file name is too long (at most {MAX_STEM_LENGTH} characters)."
        )
    return name


def _inspect(entry: BlogEntry, year_dir: Path, html_name: str) -> OutputPlan:
    """Build a plan for ``html_name`` and record what already uses that name."""
    html_path = year_dir / html_name
    images_dir = year_dir / images_dir_name_for(html_name)

    if html_path.exists():
        source = read_source_url(html_path)
        if source is None:
            existing = Existing.OTHER_PAGE
        elif _same_entry(source, entry.url):
            existing = Existing.SAME_ENTRY
        else:
            existing = Existing.OTHER_ENTRY
    elif images_dir.exists():
        existing = Existing.IMAGE_FOLDER
    else:
        existing = None
    return OutputPlan(html_path, images_dir, existing)


def _year_dir(entry: BlogEntry, output_root: Path) -> Path:
    return check_output_root(output_root) / f"{entry.published.year:04d}"


def plan_output(entry: BlogEntry, output_root: Path, year_folder: bool = True) -> OutputPlan:
    """Suggest the page and image-folder names for ``entry``. Nothing is written.

    Tries ``index11-03``, then ``index11-03-2``, ``-3``, ... and returns the
    first name that is either unused or already holds *this same entry*.
    A name used by anything else is skipped, so the suggestion never points
    at another page's files.

    Args:
        year_folder: True (Single Mode) saves into ``<output_root>/<YYYY>/``;
            False (Batch Mode) saves directly into ``output_root``, so the
            pages of one batch and their ``list.html`` share one folder.
    """
    folder = _year_dir(entry, output_root) if year_folder else check_output_root(output_root)
    stem = base_name(entry)

    for number in itertools.count(1):
        name = stem if number == 1 else f"{stem}-{number}"
        plan = _inspect(entry, folder, f"index{name}.html")
        if plan.existing in (None, Existing.SAME_ENTRY):
            return plan
    raise AssertionError("unreachable")  # itertools.count never ends


def _path_length(path: Path) -> int:
    """Length as Windows counts it (UTF-16 units: an emoji counts as 2)."""
    return len(str(path).encode("utf-16-le")) // 2


def image_stem_budget(plan: OutputPlan) -> int:
    """How long an image file name (without extension) may be in this plan."""
    folder = _path_length(plan.images_dir) + PARTIAL_EXTRA  # downloads go to the .partial folder
    room = MAX_PATH_LENGTH - folder - 1 - IMAGE_NAME_RESERVE  # 1 for the "\"
    return min(MAX_STEM_LENGTH, room)


def check_path_length(plan: OutputPlan) -> None:
    """Raise if the page or its images would exceed Windows' path limit.

    Raises:
        InvalidNameError: so the GUI can ask for a shorter name.
    """
    page_too_long = _path_length(plan.html_path) + PARTIAL_EXTRA > MAX_PATH_LENGTH
    if page_too_long or image_stem_budget(plan) < MIN_IMAGE_STEM:
        raise InvalidNameError(
            "保存先のパスが長すぎます。短いフォルダ名またはファイル名を選んでください。 / "
            "The save path is too long for Windows. "
            f"Choose a shorter output folder or file name: {plan.html_path}"
        )


def plan_for_name(entry: BlogEntry, output_root: Path, typed_name: str) -> OutputPlan:
    """Plan for a page name the user typed (in the year folder). Nothing is written.

    Unlike :func:`plan_output`, an existing name is not skipped: the plan
    reports what is there (``plan.existing``) so the GUI can ask
    "overwrite or cancel".

    Raises:
        InvalidNameError: if the name cannot be used as a Windows file name,
            or the resulting path would be too long.
    """
    plan = _inspect(entry, _year_dir(entry, output_root), normalize_page_name(typed_name))
    check_path_length(plan)
    return plan


# ---------------------------------------------------------------------------
# File names
# ---------------------------------------------------------------------------
def filename_from_url(url: str, content_type: str = "", max_stem: int = MAX_STEM_LENGTH) -> str:
    """A safe Windows file name for an image, based on its URL.

    Keeps the original name where possible (``20261104004235.jpg``), decodes
    %-escapes (so Japanese names stay readable), replaces characters
    Windows forbids, avoids reserved device names and limits the length.
    """
    raw = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    stem, dot, extension = raw.rpartition(".")
    if not dot or not stem or len(extension) > 5:  # "photo", ".hidden", "a.notanextension"
        stem, extension = raw, ""

    if extension:
        extension = "." + extension
    else:  # no extension in the URL: derive it from the server's Content-Type
        mime = content_type.split(";")[0].strip().lower()
        extension = EXTENSION_FOR_TYPE.get(mime, ".img")

    stem = INVALID_FILENAME_CHARS.sub("_", stem).strip(" .") or "image"
    extension = INVALID_FILENAME_CHARS.sub("_", extension.lower())
    if stem.upper() in RESERVED_NAMES:
        stem = f"_{stem}"
    return stem[:max_stem] + extension


def make_unique(name: str, used: set[str]) -> str:
    """Return ``name`` or ``name_2.ext``, ``name_3.ext``, ... not yet in ``used``.

    Comparison ignores case, because Windows file names do. The chosen name
    is added to ``used``.
    """
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    candidate = name
    for number in itertools.count(2):
        if candidate.lower() not in used:
            used.add(candidate.lower())
            return candidate
        candidate = f"{stem}_{number}.{extension}" if dot else f"{stem}_{number}"
    raise AssertionError("unreachable")


# ---------------------------------------------------------------------------
# Downloading
# ---------------------------------------------------------------------------
def _download_one(
    session: requests.Session, url: str, folder: Path, used_names: set[str],
    max_stem: int = MAX_STEM_LENGTH,
) -> str:
    """Download one image into ``folder`` and return the file name used."""
    try:
        response = session.get(url, timeout=DEFAULT_TIMEOUT, stream=True)
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "?"
        raise ImageDownloadError(f"HTTP {status}") from exc
    except requests.exceptions.Timeout as exc:
        raise ImageDownloadError("timeout") from exc
    except requests.exceptions.RequestException as exc:
        raise ImageDownloadError("connection failed") from exc

    content_type = response.headers.get("Content-Type", "")
    if content_type and not content_type.lower().startswith("image/"):
        raise ImageDownloadError(f"not an image ({content_type})")

    name = make_unique(filename_from_url(url, content_type, max_stem), used_names)
    try:
        with open(folder / name, "wb") as file:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                file.write(chunk)
    except requests.exceptions.RequestException as exc:
        raise ImageDownloadError("connection lost during download") from exc
    except OSError as exc:
        raise OutputError(
            f"画像を保存できません。 / Could not save an image: {exc}"
        ) from exc
    return name


def download_images(
    entry: BlogEntry,
    plan: OutputPlan,
    session: requests.Session | None = None,
    overwrite: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, str]:
    """Download all images of ``entry`` into ``plan.images_dir``.

    Images are first saved into a hidden ``.<name>.partial`` folder, which
    replaces the real folder only at the end, so an interrupted run never
    leaves a half-updated output behind.

    Args:
        overwrite: must be True if ``plan.already_exists`` (the user agreed).
        progress: optional callback ``progress(done, total)`` for the GUI.

    Returns:
        ``{image URL: relative src}``, e.g. ``"./11-03_files/x.jpg"``, for
        every image that was saved. Failed images are left out and described
        in ``entry.warnings``.

    Raises:
        OutputExistsError: if something uses this name and ``overwrite`` is False.
        OutputError: if files cannot be written.
    """
    if plan.already_exists and not overwrite:
        raise OutputExistsError(plan)
    check_path_length(plan)  # also covers plans made by plan_output (the suggestion)
    max_stem = image_stem_budget(plan)

    session = session or create_session()
    urls = list(dict.fromkeys(entry.image_urls))  # unique, original order
    partial_dir = plan.images_dir.with_name(f".{plan.images_dir.name}.partial")

    try:
        plan.html_path.parent.mkdir(parents=True, exist_ok=True)
        if partial_dir.exists():
            shutil.rmtree(partial_dir)  # left over from an interrupted run
        if urls:
            partial_dir.mkdir()
    except OSError as exc:
        raise OutputError(
            f"出力フォルダに書き込めません。 / Cannot write to the output folder: {exc}"
        ) from exc

    mapping: dict[str, str] = {}
    used_names: set[str] = set()
    if progress and urls:
        progress(0, len(urls))  # show "0/N" while the first image downloads
    try:
        for done, url in enumerate(urls, 1):
            try:
                name = _download_one(session, url, partial_dir, used_names, max_stem)
                mapping[url] = f"./{plan.images_dir_name}/{name}"
            except ImageDownloadError as exc:
                entry.warnings.append(
                    f"画像をダウンロードできませんでした（{exc}）。 / "
                    f"Could not download an image ({exc}): {url}"
                )
            if progress:
                progress(done, len(urls))

        # Swap the new folder in. An existing folder here was either reported
        # in the plan and the user confirmed overwriting, or is this entry's own.
        if plan.images_dir.exists():
            shutil.rmtree(plan.images_dir)
        if mapping:  # no empty folder when every download failed
            partial_dir.rename(plan.images_dir)
    except OSError as exc:
        raise OutputError(
            f"画像フォルダを更新できません。 / Could not update the image folder: {exc}"
        ) from exc
    finally:
        if partial_dir.exists():
            shutil.rmtree(partial_dir, ignore_errors=True)
    return mapping


# ---------------------------------------------------------------------------
# Rewriting image references
# ---------------------------------------------------------------------------
def localize_images(entry: BlogEntry, mapping: dict[str, str]) -> None:
    """Point every image in ``entry`` at its downloaded copy (in place).

    * ``ImageBlock``: ``local_src`` is set; the page template renders it as
      ``<img class="image" src="./11-03_files/x.jpg" border=1>``.
    * ``<img>`` inside text (e.g. in a table) is rewritten to the same form.

    Images missing from ``mapping`` (failed downloads) keep their online
    address, so they still appear when the page is viewed online.
    """
    for block in entry.blocks:
        if isinstance(block, ImageBlock):
            block.local_src = mapping.get(block.url)
        elif isinstance(block, TextBlock) and "<img" in block.html:
            soup = BeautifulSoup(block.html, "html.parser")
            for img in soup.find_all("img"):
                src = img.get("src", "")
                img.attrs = {"class": "image", "src": mapping.get(src, src), "border": "1"}
            block.html = soup.decode(formatter=HTML_OUTPUT)
