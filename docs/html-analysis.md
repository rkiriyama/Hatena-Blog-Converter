# Hatena Blog entry HTML: analysis (Stage 2)

Analysed 2026-12-02 against the sample entry and the 30 most recent entries of
`skiri251.hatenablog.com` (31 pages). Saved copies used by the tests are in
`tests/fixtures/`:

| Fixture | Entry | Why it's included |
|---------|-------|-------------------|
| `sample_entry.html` | 2026/01/01/000000_1 | The specification's sample: 2 images, Japanese text |
| `entry_with_embeds.html` | 2026/11/22/050000 | 10 images, 2 YouTube iframes, styled spans |
| `entry_with_table.html` | 2026/11/02/050000 | 13 images, `<table>`, `<hr>` |
| `entry_with_comments.html` | 2026/11/03/050000 | 15 images; its 6 comments are in `comments_api_response.json` |

## Page retrieval

- `GET` the entry URL returns **200**, `text/html; charset=utf-8`, about 110 KB.
- **The page is server-rendered:** title, date and article body are in the static HTML,
  so no JavaScript or browser is needed for those (comments are the exception; see below).
- Hatena accepts a plain, non-browser `User-Agent`.

## Selectors (verified on all 31 pages)

| Data | Selector | Notes |
|------|----------|-------|
| Entry container | `article.entry` | Exactly one per entry page |
| Entry ID | `article.entry[data-uuid]` | e.g. `14729835035344955016`. Needed for the comments API |
| Title | `h1.entry-title` (text of the inner `a.entry-title-link`) | `<title>` has `" - <blog name>"` appended, so don't use it |
| Date (local) | `.entry-date time` → `span.date-year`, `.date-month`, `.date-day` | Japan time, matches the URL date |
| Date (UTC) | `.entry-date time[datetime]` | e.g. `2026-01-01T08:00:00Z` (= 17:00 JST) |
| Article body | `div.entry-content` | Children are mostly `<p>`, in original order |
| Images | `div.entry-content img.hatena-fotolife` | All 247 images were on `cdn-ak.f.st-hatena.com`; no `srcset` seen |
| Comment list | `.comment-box ul.comment.js-comment` | **Empty in the HTML.** See below |
| Prev / next | `.pager-prev a[rel=prev]`, `.pager-next a[rel=next]` | Not used (navigation stays as template placeholders) |

**Date caution:** the UTC `datetime` can fall on the *previous* day. For example, an
entry posted at 05:00 JST is 20:00Z the day before. File names must use the
local (JST) date from the `date-*` spans or the URL, not the UTC value.

## What the article body contains

Element counts across all 31 bodies: `p` 1068, `img` 247, `strong` 35, `span` 23,
`table`/`tr`/`td`, `iframe` 7, `hr` 5, `br` 5. There were no `<script>` tags inside bodies.

- **Images:** `<p><img src="…/fotolife/…jpg" width height loading="lazy" class="hatena-fotolife" itemprop="image"></p>`,
  exactly as in the specification.
- **Styled text:** `<span style="font-size: 200%; color: rgb(211, 47, 47);">…</span>`
  is used often for emphasis (large red text), sometimes wrapping `<strong>`.
- **Embeds:** `<iframe>` from `youtube.com/embed/…` (6) and `facebook.com/plugins/video.php` (1).
- **Empty paragraphs:** `<p>&nbsp;</p>` is used as vertical spacing.
- **Tables:** one entry uses a `<table>` with inline column widths.

## Comments are loaded by JavaScript

The HTML contains only an empty `<ul class="comment js-comment">`. The owner's own
browser view-source of entry 2026/11/03 (supplied 2026-12-02) is identical to our
fetched copy, which confirms that comments are never in the HTML. Hatena's
`hatenablog.js` loads them from an internal, undocumented endpoint:

```
GET https://<blog-host>/api/entry/info?e[]=<data-uuid>&limit=<n>
Header: X-Requested-With: XMLHttpRequest
→ JSON { "<data-uuid>": { "comments": ["<li class=\"entry-comment …\">…</li>", …],
                          "has_more": bool } }
```

**Verified 2026-12-02, with the project owner's approval** (saved as
`tests/fixtures/comments_api_response.json`, for entry 2026/11/03 with 6 comments):

| Request variant | Result |
|-----------------|--------|
| without `X-Requested-With` | 403 `Forbidden; require X-Requested-With: XMLHttpRequest` |
| header + `e=<id>` | 200 `{}` (wrong parameter name) |
| header + `e[]=<id>` (axios array style) | 200, 6 comments, `has_more: false` |

### Comment markup (each array item is one `<li>`)

| Data | Selector | Notes |
|------|----------|-------|
| Comment | `li.entry-comment` | Extra class `comment-hatena-user` or `comment-guest` |
| Guest name | `.comment-user-name` text | e.g. `ポン吉` (plain text after the icon) |
| Hatena user | `.comment-user-name .comment-nickname` | Only `id:<hatena-id>`. The display name (e.g. 「黒ウサギ」) is filled in by yet another script and is **not** in the HTML |
| Time (UTC) | `.comment-metadata time[datetime]` | e.g. `2026-11-04T03:59:00Z` |
| Time (JST text) | `.comment-metadata time` text | e.g. `2026-11-04 12:59` |
| Text | `div.comment-content` | A `<p>` with `<br>` line breaks |

- **Order:** newest first. This is a blog setting, exposed in the page as
  `<html data-blog-comments-top-is-new="1">`.
- **Hatena Stars** (the repeated names seen in the browser) are not in this HTML;
  only an empty `data-hatena-star-container` placeholder is.
- **Risk:** the endpoint is undocumented and may change. The converter must treat
  failure as "no comments" and tell the user, never fail the whole conversion.

## Other findings

- **HTTPS on this machine:** Norton Antivirus re-signs HTTPS certificates. `requests`
  alone fails with `CERTIFICATE_VERIFY_FAILED`, so `http_client.py` uses `truststore`
  to verify against the Windows certificate store.
- **Console encoding:** the Windows console is cp1252. CLI tools must call
  `sys.stdout.reconfigure(encoding="utf-8")` to print Japanese.
- **Line endings:** `Path.write_text()` converts `\n` → `\r\n` on Windows unless `newline=""`.
