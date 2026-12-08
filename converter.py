"""Render an extracted entry into the HTML template and save the page.

The whole conversion, step by step (this is what gui.py does)::

    entry = scrape_entry(url)                         # scraper.py: page + comments
    plan = plan_output(entry, output_root)            # downloader.py: suggested name
    plan = plan_for_name(entry, output_root, typed)   # ...or the name the user typed
    if plan.already_exists:                           # ask "overwrite or cancel" first
        ...
    result = save_entry(entry, plan, overwrite=True)  # images + page
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path

import requests
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from downloader import (
    OutputError,
    OutputExistsError,
    OutputPlan,
    download_images,
    localize_images,
)
from scraper import BlogEntry, ImageBlock, ScraperError

TEMPLATE_DIR = Path(__file__).parent / "templates"
TEMPLATE_NAME = "template.html"
LIST_TEMPLATE_NAME = "list.html"  # Batch Mode archive list
COMMENT_TIME_FORMAT = "%Y/%m/%d %H:%M"
HEADING_DATE_FORMAT = "%Y/%m/%d"  # date put before the title: "2026/11/03 タイトル"

_environment = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR, encoding="utf-8"),
    autoescape=True,  # plain text (title, author names) can never become markup
    undefined=StrictUndefined,  # a misspelt variable is an error, not empty text
    keep_trailing_newline=True,
)


@dataclass
class PageOptions:
    """Page parts that differ between Single Mode and Batch Mode.

    The defaults give the Single Mode page: empty headings and placeholder
    navigation (``href="#"``). Batch Mode fills in the headings and the
    neighbouring pages; ``None`` means "no neighbour", which the template
    shows as a greyed-out, unlinked label.
    """

    h2: str = ""
    h3: str = ""
    prev_href: str | None = "#"
    next_href: str | None = "#"


@dataclass
class ConversionResult:
    """What :func:`save_entry` produced, for the GUI to report."""

    html_path: Path
    images_saved: int
    images_total: int
    warnings: list[str] = field(default_factory=list)


def error_message(exc: Exception) -> str:
    """User-facing text for an exception raised during a conversion.

    Shared by Single Mode and Batch Mode so both word errors the same way.
    """
    if isinstance(exc, (ScraperError, OutputError)):
        return str(exc)  # these messages are already written for the user
    return f"予期しないエラーが発生しました。 / Unexpected error: {exc!r}"


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def dated_title(entry: BlogEntry) -> str:
    """The title with the entry date in front, e.g. ``2026/11/03 タイトル``.

    Used for the heading in the page body and the link text in list.html;
    the ``<title>`` in the page head keeps the plain title.
    """
    return f"{entry.published.strftime(HEADING_DATE_FORMAT)} {entry.title}"


def _comment_html(html: str) -> str:
    """Comment bodies normally are ``<p>...</p>``; wrap bare text so they are."""
    return html if html.lstrip().startswith("<p") else f"<p>{html}</p>"


def render_page(
    entry: BlogEntry, timezone: tzinfo | None = None, options: PageOptions | None = None
) -> str:
    """Return the complete HTML page for ``entry``.

    Args:
        timezone: zone for comment times; ``None`` means this computer's
            local time zone (the approved behaviour). Tests pass a fixed one.
        options: headings and navigation links; ``None`` means Single Mode.
    """
    options = options or PageOptions()
    blocks = list(entry.blocks)
    # The sample shows the title and the first paragraphs in the same table cell.
    first_text = None
    if blocks and not isinstance(blocks[0], ImageBlock):
        first_text = blocks.pop(0).html

    template = _environment.get_template(TEMPLATE_NAME)
    return template.render(
        source_url=entry.url,
        title=entry.title,
        heading=dated_title(entry),
        h2=options.h2,
        h3=options.h3,
        prev_href=options.prev_href,
        next_href=options.next_href,
        first_text=first_text,
        blocks=[
            {"kind": "image", "src": b.src} if isinstance(b, ImageBlock)
            else {"kind": "text", "html": b.html}
            for b in blocks
        ],
        comments=[
            {
                "author": c.author,
                "time": c.posted_at.astimezone(timezone).strftime(COMMENT_TIME_FORMAT),
                "html": _comment_html(c.html),
            }
            for c in entry.comments
        ],
    )


def render_list(title: str, h2: str, h3: str, pages: list[tuple[str, str]]) -> str:
    """Return the HTML of the Batch Mode list page.

    ``pages`` holds ``(href, page title)`` pairs in the order they are listed.
    All text is escaped by the template.
    """
    template = _environment.get_template(LIST_TEMPLATE_NAME)
    return template.render(
        title=title,
        h2=h2,
        h3=h3,
        pages=[{"href": href, "title": page_title} for href, page_title in pages],
    )


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------
def write_page(html: str, path: Path) -> None:
    """Write ``html`` to ``path`` as UTF-8, replacing any old file in one step.

    The page goes to a temporary file first and is then renamed, so a failure
    never leaves a half-written page behind.
    """
    temp = path.with_name(f".{path.name}.partial")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # newline="" keeps "\n" line endings (no conversion to CRLF on Windows).
        temp.write_text(html, encoding="utf-8", newline="")
        os.replace(temp, path)
    except OSError as exc:
        raise OutputError(
            f"ページを保存できません。 / Could not save the page: {exc}"
        ) from exc
    finally:
        temp.unlink(missing_ok=True)


def save_entry(
    entry: BlogEntry,
    plan: OutputPlan,
    session: requests.Session | None = None,
    overwrite: bool = False,
    progress: Callable[[int, int], None] | None = None,
    options: PageOptions | None = None,
) -> ConversionResult:
    """Download the images, point the page at them and write the page.

    Args:
        overwrite: must be True if ``plan.already_exists`` (the user agreed).
        progress: optional ``progress(done, total)`` callback for image downloads.
        options: headings and navigation links; ``None`` means Single Mode.

    Raises:
        OutputExistsError: if something uses the chosen name and ``overwrite`` is False.
        OutputError: if files cannot be written.
    """
    if plan.already_exists and not overwrite:
        raise OutputExistsError(plan)  # checked here too, before anything is written

    images_total = len(set(entry.image_urls))  # count before the links are rewritten
    mapping = download_images(entry, plan, session=session, overwrite=overwrite,
                              progress=progress)
    localize_images(entry, mapping)
    write_page(render_page(entry, options=options), plan.html_path)
    return ConversionResult(
        html_path=plan.html_path,
        images_saved=len(mapping),
        images_total=images_total,
        warnings=list(entry.warnings),
    )
