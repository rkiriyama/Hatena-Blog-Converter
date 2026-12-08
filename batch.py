"""Batch Mode: convert every entry listed in a text file, without dialogs.

Steps (the GUI runs them on a worker thread, like Single Mode)::

    urls = read_url_file(path)              # clean list + reported problems
    ask = list_needs_confirmation(folder)   # True -> ask before replacing list.html
    result = convert_batch(urls.urls, folder, h2=..., h3=..., title=...,
                           replace_list=<user's answer>)
    result.succeeded  -> BatchItem per page written, in file order
    result.failed     -> BatchFailure per entry that could not be converted
    result.list_path  -> list.html (None if not written; see result.list_error)

Two passes: pass 1 converts each entry (pages get greyed-out Prev/Next);
pass 2 (``link_pages``) rewrites the successful pages with the real links
from the kept entries, without downloading anything again.

Each entry goes through exactly the Single Mode functions
(``scrape_entry`` -> ``plan_output`` -> ``save_entry``); only the choice of
file name differs: the suggested name is used, with no Save-as dialog.

Decisions (PROJECT_PLAN.md, section 7):
* Pages, image folders and list.html go directly into the chosen folder
  (no year subfolder), so every relative link works (Q2).
* Pages converted from the same URL before are updated without asking;
  other pages are never overwritten (the ``-2`` naming rule) (Q3).
* One entry at a time, with a pause between entries (Q8).
* list.html lists only this batch. One made by this tool is replaced
  silently; any other list.html only after the user agreed (the GUI asks
  before starting, via ``list_needs_confirmation``). If every entry fails,
  list.html is not touched (Q4). Its title defaults to H2, H3, 一覧 (Q6).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import requests

from converter import (
    PageOptions,
    dated_title,
    error_message,
    render_list,
    render_page,
    save_entry,
    write_page,
)
from downloader import OutputError, check_output_root, entry_key, plan_output
from http_client import create_session
from scraper import BlogEntry, InvalidUrlError, scrape_entry, validate_url

PAUSE_SECONDS = 1.0  # between entries, to be gentle with the blog server
LIST_NAME = "list.html"  # the name the pages' 一覧へ link points to
DEFAULT_LIST_TITLE = "一覧"
# Written by templates/list.html; marks a list.html made by this tool.
_LIST_MARKER = re.compile(r'<meta\s+name="hatena-blog-converter"\s+content="list"', re.IGNORECASE)


class BatchError(Exception):
    """The batch cannot start. The message is meant for the user."""


class ListExistsError(OutputError):
    """A list.html not made by this tool is in the way and may not be replaced."""


# ---------------------------------------------------------------------------
# Reading the URL file
# ---------------------------------------------------------------------------
@dataclass
class UrlProblem:
    """A line of the URL file that is not converted, and why."""

    line: int
    text: str
    reason: str


@dataclass
class UrlList:
    """The URLs to convert, in file order, plus the lines that were skipped."""

    urls: list[str] = field(default_factory=list)
    duplicates: list[UrlProblem] = field(default_factory=list)
    invalid: list[UrlProblem] = field(default_factory=list)


def read_url_file(path: Path) -> UrlList:
    """Read one entry URL per line.

    * UTF-8, with or without a byte-order mark.
    * Blank lines, surrounding spaces and lines starting with ``#`` are ignored.
    * A URL that appears again (also as http/https or with a trailing slash)
      is kept once, at its first position; later copies are reported.
    * Lines that are not entry URLs are reported and skipped.

    Raises:
        BatchError: if the file cannot be read or contains no usable URL.
    """
    path = Path(path)
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        raise BatchError(f"URLファイルが見つかりません。 / The URL file does not exist: {path}")
    except IsADirectoryError:
        raise BatchError(f"URLファイルではなくフォルダです。 / This is a folder, not a file: {path}")
    except UnicodeDecodeError:
        raise BatchError(
            "URLファイルをUTF-8で保存してください。 / "
            f"Please save the URL file as UTF-8: {path}"
        )
    except OSError as exc:
        raise BatchError(f"URLファイルを読めません。 / Cannot read the URL file: {exc}")

    result = UrlList()
    first_line: dict[tuple[str, str], int] = {}  # entry key -> line where first seen
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            url = validate_url(line)
        except InvalidUrlError as exc:
            result.invalid.append(UrlProblem(number, line, str(exc)))
            continue
        key = entry_key(url)
        if key in first_line:
            result.duplicates.append(UrlProblem(
                number, line,
                f"{first_line[key]}行目と同じURLです。 / Same URL as line {first_line[key]}.",
            ))
            continue
        first_line[key] = number
        result.urls.append(url)

    if not result.urls:
        if result.invalid or result.duplicates:
            raise BatchError("URLファイルに有効なURLがありません。 / "
                             f"The URL file contains no valid entry URL: {path}")
        raise BatchError(f"URLファイルが空です。 / The URL file is empty: {path}")
    return result


# ---------------------------------------------------------------------------
# Converting
# ---------------------------------------------------------------------------
@dataclass
class BatchItem:
    """One page written by the batch.

    ``entry`` is kept (with its images already pointing at the local copies)
    so the page can be written again with its final Prev/Next links without
    downloading anything a second time.
    """

    url: str
    entry: BlogEntry
    html_path: Path
    images_dir: Path
    images_saved: int
    images_total: int
    warnings: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.entry.title


@dataclass
class BatchFailure:
    """One entry that could not be converted; ``message`` is for the user."""

    url: str
    message: str


@dataclass
class BatchResult:
    succeeded: list[BatchItem] = field(default_factory=list)  # in file order
    failed: list[BatchFailure] = field(default_factory=list)
    list_path: Path | None = None  # the list.html written, if any
    list_error: str | None = None  # why list.html was not written (for the user)


def convert_batch(
    urls: list[str],
    output_folder: Path,
    h2: str = "",
    h3: str = "",
    title: str = "",
    replace_list: bool = False,
    session: requests.Session | None = None,
    progress: Callable[[int, int, str | None], None] | None = None,
    on_result: Callable[[BatchItem | BatchFailure], None] | None = None,
    image_progress: Callable[[int, int], None] | None = None,
    pause: float = PAUSE_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> BatchResult:
    """Convert every URL in order, one at a time, without any dialog.

    A failed entry is recorded and the batch goes on with the next one.
    At the end the pages are linked (``link_pages``) and list.html is
    written (``write_list``) — unless no entry succeeded.

    Args:
        h2, h3: heading texts written at the top of every page and the list.
        title: list.html title; empty means the default (``list_title``).
        replace_list: the user agreed to replace a list.html this tool did
            not make (see ``list_needs_confirmation``). A list.html made by
            the tool is always replaced.
        progress: optional ``progress(done, total, url)``. Called before each
            entry (``url`` = the entry starting) and once at the end
            (``done == total``, ``url`` = None). Runs on the calling thread.
        on_result: optional callback with each BatchItem / BatchFailure as
            soon as that entry is finished (for a live log).
        image_progress: optional ``image_progress(done, total)`` for the image
            downloads of the entry being converted (see ``save_entry``).
        pause, sleep: seconds to wait between entries, and the function that
            waits (tests pass a fake one).

    Raises:
        OutputError: if the output folder cannot be used (nothing is converted).
    """
    folder = check_output_root(Path(output_folder))
    session = session or create_session()
    # Pass 1. Navigation is not known until every entry has been tried, so
    # pages are first written with both links greyed out; link_pages (pass 2)
    # fills them in at the end.
    options = PageOptions(h2=h2, h3=h3, prev_href=None, next_href=None)
    result = BatchResult()
    total = len(urls)

    for index, url in enumerate(urls):
        if index and pause:
            sleep(pause)
        if progress:
            progress(index, total, url)
        try:
            entry = scrape_entry(url, session=session)
            plan = plan_output(entry, folder, year_folder=False)
            # plan.already_exists here can only mean "this same entry": update it (Q3).
            saved = save_entry(entry, plan, session=session,
                               overwrite=plan.already_exists, options=options,
                               progress=image_progress)
        except Exception as exc:  # one failed entry never stops the batch
            outcome: BatchItem | BatchFailure = BatchFailure(url, error_message(exc))
            result.failed.append(outcome)
        else:
            outcome = BatchItem(
                url=url,
                entry=entry,
                html_path=saved.html_path,
                images_dir=plan.images_dir,
                images_saved=saved.images_saved,
                images_total=saved.images_total,
                warnings=saved.warnings,
            )
            result.succeeded.append(outcome)
        if on_result:
            on_result(outcome)

    link_pages(result.succeeded, h2=h2, h3=h3)
    if result.succeeded:  # if everything failed, an existing list.html is left alone (Q4)
        try:
            result.list_path = write_list(folder, result.succeeded, title=title, h2=h2, h3=h3,
                                          replace_foreign=replace_list)
        except Exception as exc:  # the pages are done; report, do not raise
            result.list_error = error_message(exc)
    if progress:
        progress(total, total, None)
    return result


def link_pages(items: list[BatchItem], h2: str = "", h3: str = "") -> None:
    """Pass 2: write every page again with its real Prev/Next links.

    The neighbours are the previous and next *successful* pages in file
    order, so failed entries are skipped. The first page has no Prev and the
    last has no Next (greyed out, as in the specification). Pages are
    rendered from the kept entries: nothing is downloaded again.

    A page that cannot be rewritten keeps its greyed-out links; this is
    added to that item's warnings instead of stopping the batch.
    """
    for index, item in enumerate(items):
        before = items[index - 1] if index > 0 else None
        after = items[index + 1] if index + 1 < len(items) else None
        options = PageOptions(
            h2=h2,
            h3=h3,
            # All pages are in the same folder, so the file name is the relative link.
            prev_href=before.html_path.name if before else None,
            next_href=after.html_path.name if after else None,
        )
        try:
            write_page(render_page(item.entry, options=options), item.html_path)
        except Exception as exc:  # the page from pass 1 is still there and valid
            item.warnings.append(
                "前へ/次へのリンクを書き込めませんでした。 / "
                f"Could not add the Prev/Next links: {error_message(exc)}"
            )


# ---------------------------------------------------------------------------
# list.html
# ---------------------------------------------------------------------------
def list_title(title: str, h2: str, h3: str) -> str:
    """The list title: the one typed, else the H2 text, else the H3 text, else 一覧 (Q6)."""
    return title.strip() or h2.strip() or h3.strip() or DEFAULT_LIST_TITLE


def _is_our_list(path: Path) -> bool:
    """True if ``path`` is a list.html written by this tool."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(_LIST_MARKER.search(text))


def list_needs_confirmation(output_folder: Path) -> bool:
    """True if the folder has a list.html that this tool did not make.

    The GUI asks the user once, before the batch starts, whether it may be
    replaced (Q4); the answer goes to ``convert_batch(replace_list=...)``.
    """
    path = Path(output_folder) / LIST_NAME
    return path.exists() and not _is_our_list(path)


def write_list(
    output_folder: Path,
    items: list[BatchItem],
    title: str = "",
    h2: str = "",
    h3: str = "",
    replace_foreign: bool = False,
) -> Path:
    """Write list.html with one link per page, in file order.

    The new list contains only ``items`` (this batch). A list.html made by
    this tool is replaced silently; any other file of that name only when
    ``replace_foreign`` is True.

    Raises:
        ListExistsError: a list.html not made by this tool is in the way.
        OutputError: the file cannot be written.
    """
    path = Path(output_folder) / LIST_NAME
    if not replace_foreign and list_needs_confirmation(output_folder):
        raise ListExistsError(
            "この list.html はこのツールで作られていないため、変更していません。 / "
            f"list.html was not made by this tool, so it was left unchanged: {path}"
        )
    html = render_list(
        list_title(title, h2, h3),
        h2,
        h3,
        [(item.html_path.name, dated_title(item.entry)) for item in items],
    )
    write_page(html, path)
    return path
