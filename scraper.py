"""Retrieve a Hatena Blog entry and extract its content.

Pipeline::

    scrape_entry(url)
      ├─ fetch_html(url)            download the entry page          (Stage 2)
      ├─ parse_entry(html, url)     page  -> BlogEntry (no comments) (Stage 3)
      └─ fetch_comments(...)        comment API -> list[Comment]     (Stage 3)

The HTML structure this module relies on is documented in
``docs/html-analysis.md``. Content decisions (what formatting is kept, comment
order, ...) are recorded in ``PROJECT_PLAN.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup, Comment as HtmlComment, NavigableString, Tag
from bs4.dammit import EntitySubstitution
from bs4.formatter import HTMLFormatter

from http_client import DEFAULT_TIMEOUT, create_session

# Hatena displays dates in Japan Standard Time. A fixed offset is used instead
# of zoneinfo("Asia/Tokyo") because Windows has no tz database without the
# extra "tzdata" package, and Japan has no daylight saving time.
JST = timezone(timedelta(hours=9))

# Comments come from this internal endpoint (see docs/html-analysis.md).
COMMENT_API_PATH = "/api/entry/info"
COMMENT_LIMIT = 100


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ScraperError(Exception):
    """Base class for errors raised by this module.

    The message is written for the end user, so the GUI can show it as-is.
    """


class InvalidUrlError(ScraperError):
    """The text entered is not a usable Hatena Blog entry URL."""


class FetchError(ScraperError):
    """The page could not be downloaded (network, timeout or HTTP error)."""


class ParseError(ScraperError):
    """The page was downloaded but does not look like a Hatena Blog entry."""


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------
@dataclass
class TextBlock:
    """A run of consecutive paragraphs, as sanitized HTML."""

    html: str


@dataclass
class ImageBlock:
    """One stand-alone image.

    ``url`` is the absolute address on Hatena's server. ``local_src`` is set
    by the downloader to the relative path of the saved copy
    (e.g. ``./11-03_files/x.jpg``); it stays ``None`` if the download failed.
    """

    url: str
    local_src: str | None = None

    @property
    def src(self) -> str:
        """The address to use in the generated page: local copy if available."""
        return self.local_src or self.url


Block = TextBlock | ImageBlock


@dataclass
class Comment:
    """One reader comment.

    ``posted_at`` is timezone-aware (UTC). Converting it to the computer's
    local time is a display concern, handled when the page is generated.
    """

    author: str  # guest name, or "id:<hatena-id>" for Hatena users
    posted_at: datetime
    html: str  # sanitized comment body


@dataclass
class BlogEntry:
    """Everything extracted from one Hatena Blog entry."""

    url: str
    entry_id: str  # Hatena's data-uuid; needed for the comment API
    title: str
    published: date  # in Japan time, matching the URL and Hatena's display
    slug: str  # last URL segment, e.g. "000000_1" or "my-custom-title"
    blocks: list[Block] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # shown to the user

    @property
    def same_day_suffix(self) -> int | None:
        """Hatena's suffix for entries sharing a timestamp ("000000_1" -> 1)."""
        match = re.fullmatch(r"\d{6}_(\d+)", self.slug)
        return int(match.group(1)) if match else None

    @property
    def image_urls(self) -> list[str]:
        """All image URLs to download, in article order, including images in tables.

        Only http(s) addresses are listed: ``data:`` images are stored inside
        the page itself and already work offline.
        """
        urls: list[str] = []
        for block in self.blocks:
            if isinstance(block, ImageBlock):
                urls.append(block.url)
            else:
                soup = BeautifulSoup(block.html, "html.parser")
                urls.extend(img["src"] for img in soup.find_all("img", src=True))
        return [u for u in urls if urlsplit(u).scheme in ("http", "https")]


# ---------------------------------------------------------------------------
# Retrieval (Stage 2)
# ---------------------------------------------------------------------------
def validate_url(url: str) -> str:
    """Check that ``url`` looks like a Hatena Blog entry and return it cleaned up.

    Accepted: ``http(s)://<host>/entry/<something>``. The host is not
    restricted to ``*.hatenablog.com`` because Hatena Blog also supports
    custom domains. Surrounding whitespace and any ``#fragment`` are removed.

    Raises:
        InvalidUrlError: if the URL is empty or not an entry URL.
    """
    url = (url or "").strip()
    if not url:
        raise InvalidUrlError("URLを入力してください。 / Please enter a URL.")

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise InvalidUrlError(
            "URLは http:// または https:// で始まる必要があります。 / "
            f"The URL must start with http:// or https://: {url}"
        )
    if not parts.path.startswith("/entry/") or parts.path.rstrip("/") == "/entry":
        raise InvalidUrlError(
            "はてなブログの記事URL（…/entry/…）ではありません。 / "
            f"This is not a Hatena Blog entry URL (…/entry/…): {url}"
        )

    # Drop the fragment: it is never sent to the server and would only make
    # two URLs for the same entry look different.
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def _http_error_message(status: int) -> str:
    """A bilingual explanation of an HTTP error status."""
    if status in (404, 410):
        return (f"記事が見つかりません（削除された可能性があります）(HTTP {status})。 / "
                f"The entry was not found; it may have been deleted (HTTP {status}).")
    if status in (401, 403):
        return (f"アクセスが拒否されました（非公開の可能性があります）(HTTP {status})。 / "
                f"Access was denied; the blog or entry may be private (HTTP {status}).")
    if status == 429:
        return ("アクセスが多すぎます。しばらく待ってから再試行してください (HTTP 429)。 / "
                "Too many requests. Please wait a while and try again (HTTP 429).")
    if 500 <= status < 600:
        return (f"サーバーに問題が発生しています。後で再試行してください (HTTP {status})。 / "
                f"The server is having problems. Please try again later (HTTP {status}).")
    return f"サーバーエラー (HTTP {status})。 / The server returned HTTP {status}."


def _get(session: requests.Session, url: str, **kwargs) -> requests.Response:
    """GET ``url`` and translate every failure into a user-friendly FetchError."""
    try:
        response = session.get(url, timeout=DEFAULT_TIMEOUT, **kwargs)
        response.raise_for_status()
    except requests.exceptions.Timeout as exc:
        raise FetchError(
            "サーバーの応答がタイムアウトしました。 / The server did not respond in time."
        ) from exc
    except requests.exceptions.SSLError as exc:
        raise FetchError(
            "安全な接続（HTTPS）を確立できませんでした。 / "
            f"Could not establish a secure (HTTPS) connection: {exc}"
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise FetchError(
            "サーバーに接続できません。インターネット接続を確認してください。 / "
            "Could not connect to the server. Check your internet connection."
        ) from exc
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        raise FetchError(_http_error_message(status)) from exc
    except requests.exceptions.RequestException as exc:
        raise FetchError(f"ページを取得できませんでした。 / Could not fetch the page: {exc}") from exc

    # Decide the text encoding explicitly instead of letting requests guess.
    # (Without a declared charset requests would assume ISO-8859-1, which
    # garbles Japanese.)
    content_type = response.headers.get("Content-Type", "")
    if "charset=" in content_type.lower():
        response.encoding = requests.utils.get_encoding_from_headers(response.headers)
    else:
        response.encoding = "utf-8"
    return response


def fetch_html(url: str, session: requests.Session | None = None) -> str:
    """Download the entry page at ``url`` and return its HTML as text.

    Raises:
        InvalidUrlError: if the URL is not valid.
        FetchError: on connection failure, timeout or a non-2xx HTTP status.
    """
    url = validate_url(url)
    return _get(session or create_session(), url).text


# ---------------------------------------------------------------------------
# HTML sanitizing
# ---------------------------------------------------------------------------
# Tags kept in the output. Everything else is unwrapped (its children are kept).
ALLOWED_TAGS = {
    "p", "br", "hr",
    "strong", "b", "em", "i", "u", "s", "del", "sub", "sup",
    "a", "span", "img",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "blockquote", "pre", "code",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
}
# Tags removed together with everything inside them.
DROPPED_TAGS = {
    "script", "style", "noscript", "template", "form", "input", "button",
    "select", "textarea", "svg", "canvas", "object", "embed", "audio", "video",
}
# Attributes kept per tag; all others (onclick, class, id, width, ...) go.
ALLOWED_ATTRS = {
    "a": {"href"},
    "img": {"src"},
    "span": {"style"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
# CSS properties kept inside span style="..." (approved: colour and size).
ALLOWED_STYLE_PROPS = {"color", "font-size", "font-weight"}
# Conservative whitelist for CSS values: blocks url(...), expression(...), etc.
SAFE_STYLE_VALUE = re.compile(r"^[#\w\s.,%()-]+$")
SAFE_LINK_SCHEMES = ("http", "https", "mailto")


def _clean_style(style: str) -> str:
    """Keep only allowed, harmless CSS declarations from a style attribute."""
    kept = []
    for declaration in style.split(";"):
        name, _, value = declaration.partition(":")
        name, value = name.strip().lower(), value.strip()
        if (
            name in ALLOWED_STYLE_PROPS
            and value
            and SAFE_STYLE_VALUE.match(value)
            and "url" not in value.lower()
            and "expression" not in value.lower()
        ):
            kept.append(f"{name}: {value}")
    return "; ".join(kept)


def _embed_link(iframe: Tag, soup: BeautifulSoup) -> Tag | None:
    """Turn an embedded iframe into a plain link that still works offline.

    Returns an ``<a>``, or ``None`` if the iframe has no usable address.
    """
    src = iframe.get("src", "")
    if src.startswith("//"):
        src = "https:" + src
    parts = urlsplit(src)
    query = parse_qs(parts.query)

    if "youtube.com" in parts.netloc and parts.path.startswith("/embed/"):
        video_id = parts.path.removeprefix("/embed/").split("/")[0]
        href, label = f"https://www.youtube.com/watch?v={video_id}", "YouTube"
    elif "hatenablog-parts.com" in parts.netloc and "url" in query:
        href = query["url"][0]  # Hatena blog card
        label = iframe.get("title") or href
    elif "facebook.com" in parts.netloc and "href" in query:
        href, label = query["href"][0], "Facebook"
    elif parts.scheme in ("http", "https"):
        href, label = src, src
    else:
        return None

    link = soup.new_tag("a", href=href)
    link.string = f"[{label}] {href}" if label != href else href
    return link


def sanitize(root: Tag, base_url: str) -> None:
    """Clean ``root`` in place so only approved, safe content remains.

    Steps, in order:
      1. Replace embeds (iframes) with plain links.
      2. Delete dangerous/irrelevant tags together with their contents.
      3. Delete HTML comments.
      4. Unwrap Hatena's automatic keyword links and image-only links.
      5. For every remaining tag: unwrap it if not allowed, otherwise strip
         attributes down to the allowlist and make URLs absolute.
    """
    soup = root if isinstance(root, BeautifulSoup) else BeautifulSoup("", "html.parser")

    for iframe in root.find_all("iframe"):
        link = _embed_link(iframe, soup)
        if link is None:
            iframe.decompose()
            continue
        if iframe.parent is root:  # stand-alone embed: give the link its own paragraph
            paragraph = soup.new_tag("p")
            paragraph.append(link)
            link = paragraph
        iframe.replace_with(link)  # inside a paragraph: just the link

    for tag in root.find_all(DROPPED_TAGS):
        tag.decompose()

    for comment in root.find_all(string=lambda s: isinstance(s, HtmlComment)):
        comment.extract()

    for link in root.find_all("a"):
        classes = link.get("class", [])
        only_images = link.find("img") is not None and not link.get_text(strip=True)
        if "keyword" in classes or only_images:
            link.unwrap()

    for tag in root.find_all(True):
        if tag.name not in ALLOWED_TAGS:
            tag.unwrap()
            continue

        allowed = ALLOWED_ATTRS.get(tag.name, set())
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in allowed}

        if tag.name == "span":
            style = _clean_style(tag.get("style", ""))
            if style:
                tag["style"] = style
            else:
                tag.unwrap()  # a span with no styling adds nothing
        elif tag.name == "a":
            href = urljoin(base_url, tag.get("href", "").strip())
            if urlsplit(href).scheme in SAFE_LINK_SCHEMES:
                tag["href"] = href
            else:
                tag.unwrap()  # e.g. javascript: links
        elif tag.name == "img":
            src = tag.get("src") or ""
            if src:
                tag["src"] = urljoin(base_url, src)
            else:
                tag.decompose()
        elif tag.name == "table":
            # Hatena draws table borders with its own CSS, which is not copied;
            # the HTML 4.01 attribute keeps them visible (approved 2026-12-02).
            tag["border"] = "1"


class _OutputFormatter(HTMLFormatter):
    """How sanitized HTML is written out.

    * void elements without a slash (``<br>``, matching the template);
    * only ``&``, ``<``, ``>`` escaped, so Japanese and symbols such as ™ stay
      plain UTF-8 text instead of entities like ``&trade;``;
    * attributes in their original order (BeautifulSoup sorts them by
      default), so ``<img class="image" src=... border="1">`` matches the spec.
    """

    def __init__(self):
        super().__init__(
            entity_substitution=EntitySubstitution.substitute_xml,
            void_element_close_prefix=None,
        )

    def attributes(self, tag):
        return list(tag.attrs.items())


HTML_OUTPUT = _OutputFormatter()


def _to_html(node) -> str:
    """Serialize a node as HTML using :data:`HTML_OUTPUT`."""
    if isinstance(node, Tag):
        return node.decode(formatter=HTML_OUTPUT)
    return escape(str(node), quote=False)


def _has_visible_content(html: str) -> bool:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text().replace("\xa0", "").strip()
    return bool(text) or soup.find(["img", "hr", "table"]) is not None


# ---------------------------------------------------------------------------
# Article parsing
# ---------------------------------------------------------------------------
def _split_into_blocks(content: Tag) -> list[Block]:
    """Cut the sanitized article into text and image blocks, in order.

    Consecutive paragraphs are grouped into one TextBlock. Whenever an image
    appears as a direct part of a paragraph, the paragraph is split around
    it, so text before the image, the image, and text after it keep their
    original order. Images inside tables stay inside the table's HTML.
    """
    blocks: list[Block] = []
    text_parts: list[str] = []  # HTML of paragraphs not yet emitted

    def flush_text() -> None:
        if text_parts:
            blocks.append(TextBlock("\n".join(text_parts)))
            text_parts.clear()

    for node in content.contents:
        if isinstance(node, NavigableString):
            if node.strip():  # loose text directly inside the article
                text_parts.append(f"<p>{escape(node.strip(), quote=False)}</p>")
            continue

        if node.name == "img":
            flush_text()
            blocks.append(ImageBlock(node["src"]))
            continue
        if node.name == "table" or node.find("img") is None:
            text_parts.append(_to_html(node))
            continue

        # A paragraph (or similar) containing images: split it around them.
        wrapper = node.name if node.name in ("p", "blockquote", "li") else "p"
        segment: list[str] = []

        def flush_segment() -> None:
            html = "".join(segment).strip()
            segment.clear()
            if _has_visible_content(html):
                text_parts.append(f"<{wrapper}>{html}</{wrapper}>")

        for child in node.contents:
            images = [child] if getattr(child, "name", None) == "img" else (
                child.find_all("img") if isinstance(child, Tag) else []
            )
            if images:
                flush_segment()
                flush_text()
                blocks.extend(ImageBlock(img["src"]) for img in images)
            elif getattr(child, "name", None) == "br" and not segment:
                continue  # a <br> right after an image is just spacing
            else:
                segment.append(_to_html(child))
        flush_segment()

    flush_text()

    # Drop empty spacer text at the very start and end of the article.
    while blocks and isinstance(blocks[0], TextBlock) and not _has_visible_content(blocks[0].html):
        blocks.pop(0)
    while blocks and isinstance(blocks[-1], TextBlock) and not _has_visible_content(blocks[-1].html):
        blocks.pop()
    return blocks


def _published_date(soup: BeautifulSoup, url: str) -> date:
    """The entry date in Japan time.

    Prefer the date Hatena displays (year/month/day spans); fall back to the
    date in the URL, then to the UTC timestamp converted to Japan time.
    """
    time_tag = soup.select_one(".entry-date time")
    # A source that is missing or malformed (e.g. "20x6", 31 February) is
    # skipped and the next one is tried.
    if time_tag:
        parts = [time_tag.select_one(f".date-{p}") for p in ("year", "month", "day")]
        if all(parts):
            try:
                return date(*(int(p.get_text(strip=True)) for p in parts))
            except ValueError:
                pass

    match = re.search(r"/entry/(\d{4})/(\d{2})/(\d{2})/", url)
    if match:
        try:
            return date(*map(int, match.groups()))
        except ValueError:
            pass

    if time_tag and time_tag.get("datetime"):
        try:
            utc = datetime.fromisoformat(time_tag["datetime"].replace("Z", "+00:00"))
            return utc.astimezone(JST).date()
        except ValueError:
            pass

    raise ParseError("記事の日付が見つかりません。 / Could not find the entry date.")


def parse_entry(html: str, url: str) -> BlogEntry:
    """Extract title, date and article content from an entry page.

    Comments are not part of the page; see :func:`fetch_comments`.

    Raises:
        ParseError: if the page is not a Hatena Blog entry page.
    """
    soup = BeautifulSoup(html, "html.parser")

    article = soup.select_one("article.entry")
    title_tag = soup.select_one("h1.entry-title")
    content = soup.select_one("div.entry-content")
    if article is None or title_tag is None or content is None:
        raise ParseError(
            "はてなブログの記事ページではないようです（非公開・削除済みの可能性があります）。 / "
            "This page does not look like a Hatena Blog entry "
            "(it may be private or deleted)."
        )

    sanitize(content, url)

    return BlogEntry(
        url=url,
        entry_id=article.get("data-uuid", ""),
        title=title_tag.get_text(strip=True),
        published=_published_date(soup, url),
        slug=urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1],
        blocks=_split_into_blocks(content),
    )


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------
def parse_comments(data: dict, entry_id: str, base_url: str) -> tuple[list[Comment], bool]:
    """Parse the comment API's JSON. Returns (comments oldest first, has_more)."""
    info = data.get(entry_id) or {}
    comments = []
    for fragment in info.get("comments", []):
        item = BeautifulSoup(fragment, "html.parser").select_one("li.entry-comment")
        if item is None:
            continue

        name_tag = item.select_one(".comment-user-name")
        nickname = item.select_one(".comment-nickname")  # Hatena users only
        if nickname is not None:
            author = nickname.get_text(strip=True)
        elif name_tag is not None:
            author = name_tag.get_text(strip=True)
        else:
            author = ""

        time_tag = item.select_one(".comment-metadata time[datetime]")
        if time_tag is None:
            continue
        posted_at = datetime.fromisoformat(time_tag["datetime"].replace("Z", "+00:00"))

        body = item.select_one(".comment-content") or BeautifulSoup("", "html.parser")
        sanitize(body, base_url)
        html = body.decode_contents(formatter=HTML_OUTPUT).strip()

        comments.append(Comment(author=author or "（名前なし）", posted_at=posted_at, html=html))

    comments.sort(key=lambda c: c.posted_at)  # approved: oldest first
    return comments, bool(info.get("has_more"))


def fetch_comments(entry: BlogEntry, session: requests.Session | None = None) -> list[Comment]:
    """Download the comments of ``entry`` from Hatena's internal comment API.

    The project owner approved using this undocumented endpoint, including
    the ``X-Requested-With`` header the server explicitly requires.

    Raises:
        FetchError: if the API cannot be reached or returns unusable data.
    """
    parts = urlsplit(entry.url)
    api_url = f"{parts.scheme}://{parts.netloc}{COMMENT_API_PATH}"
    response = _get(
        session or create_session(),
        api_url,
        params={"e[]": entry.entry_id, "limit": COMMENT_LIMIT},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    try:
        data = response.json()
    except ValueError as exc:
        raise FetchError("コメントの形式が不正です。 / Unexpected comment data.") from exc
    if not isinstance(data, dict):
        raise FetchError("コメントの形式が不正です。 / Unexpected comment data.")

    try:
        comments, has_more = parse_comments(data, entry.entry_id, entry.url)
    except (ValueError, TypeError, AttributeError) as exc:
        # The API is undocumented and may change shape; never let that stop
        # the conversion (scrape_entry turns this into a warning).
        raise FetchError("コメントの形式が不正です。 / Unexpected comment data.") from exc
    if has_more:
        entry.warnings.append(
            f"コメントが多いため最初の{COMMENT_LIMIT}件のみ取得しました。 / "
            f"Only the first {COMMENT_LIMIT} comments were retrieved."
        )
    return comments


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def scrape_entry(url: str, session: requests.Session | None = None) -> BlogEntry:
    """Fetch and parse an entry, including its comments.

    A comment failure never fails the whole conversion: the entry is
    returned without comments and a warning explains what happened.

    Raises:
        InvalidUrlError, FetchError, ParseError: for problems with the page itself.
    """
    session = session or create_session()
    url = validate_url(url)
    entry = parse_entry(fetch_html(url, session), url)

    if not entry.entry_id:
        entry.warnings.append(
            "記事IDが見つからないため、コメントを取得できませんでした。 / "
            "Comments were skipped because the entry ID was not found."
        )
        return entry
    try:
        entry.comments = fetch_comments(entry, session)
    except FetchError as exc:
        entry.warnings.append(
            f"コメントを取得できませんでした（{exc}）。 / Comments could not be retrieved."
        )
    return entry
