"""Render an extracted entry into the HTML template and save the page.

The whole conversion, step by step (the GUI in Stage 7 calls the same functions)::

    entry = scrape_entry(url)                         # scraper.py: page + comments
    plan = plan_output(entry, output_root)            # downloader.py: suggested name
    plan = plan_for_name(entry, output_root, typed)   # ...or the name the user typed
    if plan.already_exists:                           # ask "overwrite or cancel" first
        ...
    result = save_entry(entry, plan, overwrite=True)  # images + page

:func:`convert_url` does all of this with the suggested name, for scripts
and manual testing.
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
    plan_output,
)
from http_client import create_session
from scraper import BlogEntry, ImageBlock, scrape_entry

TEMPLATE_DIR = Path(__file__).parent / "templates"
TEMPLATE_NAME = "template.html"
COMMENT_TIME_FORMAT = "%Y/%m/%d %H:%M"

_environment = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR, encoding="utf-8"),
    autoescape=True,  # plain text (title, author names) can never become markup
    undefined=StrictUndefined,  # a misspelt variable is an error, not empty text
    keep_trailing_newline=True,
)


@dataclass
class ConversionResult:
    """What :func:`save_entry` produced, for the GUI to report."""

    html_path: Path
    images_saved: int
    images_total: int
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def _comment_html(html: str) -> str:
    """Comment bodies normally are ``<p>...</p>``; wrap bare text so they are."""
    return html if html.lstrip().startswith("<p") else f"<p>{html}</p>"


def render_page(entry: BlogEntry, timezone: tzinfo | None = None) -> str:
    """Return the complete HTML page for ``entry``.

    Args:
        timezone: zone for comment times; ``None`` means this computer's
            local time zone (the approved behaviour). Tests pass a fixed one.
    """
    blocks = list(entry.blocks)
    # The sample shows the title and the first paragraphs in the same table cell.
    first_text = None
    if blocks and not isinstance(blocks[0], ImageBlock):
        first_text = blocks.pop(0).html

    template = _environment.get_template(TEMPLATE_NAME)
    return template.render(
        source_url=entry.url,
        title=entry.title,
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
) -> ConversionResult:
    """Download the images, point the page at them and write the page.

    Args:
        overwrite: must be True if ``plan.already_exists`` (the user agreed).
        progress: optional ``progress(done, total)`` callback for image downloads.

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
    write_page(render_page(entry), plan.html_path)
    return ConversionResult(
        html_path=plan.html_path,
        images_saved=len(mapping),
        images_total=images_total,
        warnings=list(entry.warnings),
    )


def convert_url(
    url: str,
    output_root: Path,
    overwrite: bool = False,
    session: requests.Session | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> ConversionResult:
    """Convert one entry using the suggested file name (no questions asked).

    Raises:
        ScraperError: if the entry cannot be fetched or read.
        OutputExistsError: if this entry was converted here before and
            ``overwrite`` is False.
        OutputError: if the output folder cannot be used.
    """
    session = session or create_session()
    entry = scrape_entry(url, session=session)
    plan = plan_output(entry, output_root)
    return save_entry(entry, plan, session=session, overwrite=overwrite, progress=progress)
