"""TEMPORARY developer helper: fetch a Hatena Blog entry and print what was extracted.

Used for manual testing until the GUI exists (Stage 7); removed in Stage 10.

Usage (from the repository root):
    python -m tools.inspect_entry <entry-url>
    python -m tools.inspect_entry <entry-url> --save tests/fixtures/name.html
    python -m tools.inspect_entry --file tests/fixtures/sample_entry.html --url <entry-url>
    python -m tools.inspect_entry <entry-url> --convert <output-folder> [--overwrite]
"""

import argparse
import sys
from pathlib import Path

from converter import convert_url
from downloader import OutputError, OutputExistsError
from scraper import BlogEntry, ImageBlock, ScraperError, fetch_html, parse_entry, scrape_entry


def report(entry: BlogEntry) -> None:
    """Print a readable summary of an extracted entry."""
    print(f"title     : {entry.title}")
    print(f"published : {entry.published}")
    print(f"entry id  : {entry.entry_id}")
    print(f"slug      : {entry.slug} (same-day suffix: {entry.same_day_suffix})")
    print(f"blocks    : {len(entry.blocks)}  images: {len(entry.image_urls)}")
    for number, block in enumerate(entry.blocks, 1):
        if isinstance(block, ImageBlock):
            print(f"  {number:3} IMAGE {block.url}")
        else:
            preview = " ".join(block.html.split())
            print(f"  {number:3} TEXT  {preview[:100]}{'…' if len(preview) > 100 else ''}")
    print(f"comments  : {len(entry.comments)} (oldest first, times in local time)")
    for comment in entry.comments:
        local = comment.posted_at.astimezone().strftime("%Y-%m-%d %H:%M")
        print(f"  {comment.author} ({local})")
    for warning in entry.warnings:
        print(f"WARNING   : {warning}")


def main(argv: list[str] | None = None) -> int:
    # The Windows console defaults to cp1252, which cannot print Japanese.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", nargs="?", help="Hatena Blog entry URL")
    parser.add_argument("--file", type=Path, help="parse a saved HTML file (no comments)")
    parser.add_argument("--url", dest="file_url", help="the entry URL that --file came from")
    parser.add_argument("--save", type=Path, help="also save the fetched page HTML here")
    parser.add_argument("--convert", type=Path, metavar="FOLDER",
                        help="convert the entry into FOLDER (suggested file name)")
    parser.add_argument("--overwrite", action="store_true",
                        help="with --convert: overwrite an earlier conversion of this entry")
    args = parser.parse_args(argv)

    if args.convert:
        if not args.url:
            parser.error("--convert needs a URL")
        try:
            result = convert_url(args.url, args.convert, overwrite=args.overwrite,
                                 progress=lambda done, total: print(f"image {done}/{total}"))
        except OutputExistsError as exc:
            print(exc, file=sys.stderr)
            print("(use --overwrite to replace it)", file=sys.stderr)
            return 2
        except (ScraperError, OutputError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"saved     : {result.html_path}")
        print(f"images    : {result.images_saved}/{result.images_total}")
        for warning in result.warnings:
            print(f"WARNING   : {warning}")
        return 0

    try:
        if args.file:
            url = args.file_url or "https://example.hatenablog.com/entry/unknown"
            entry = parse_entry(args.file.read_text(encoding="utf-8"), url)
        elif args.url:
            if args.save:
                # newline="" keeps the server's line endings (no LF -> CRLF on Windows).
                args.save.write_text(fetch_html(args.url), encoding="utf-8", newline="")
                print(f"saved to {args.save}")
            entry = scrape_entry(args.url)
        else:
            parser.error("give a URL or --file")
    except ScraperError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    report(entry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
