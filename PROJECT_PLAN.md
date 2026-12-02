# Project Plan: Hatena Blog to Local HTML Converter

Sources of truth: [docs/reference/specification.md](docs/reference/specification.md)
(transcribed from the PDF) and
[docs/reference/SAMPLE-OUTPUT-AND-TEMPLATE.html](docs/reference/SAMPLE-OUTPUT-AND-TEMPLATE.html).

## 1. Requirements

### Functional

| ID  | Requirement | Source |
|-----|-------------|--------|
| F1  | Accept a Hatena Blog entry URL as input | Spec 2 |
| F2  | Fetch the entry's source HTML | Seq. 1 |
| F3  | Extract the relevant content: title, article body, images, comments | Seq. 2, template |
| F4  | Download images hosted on the server into a local subfolder | Spec 3, Seq. 3 |
| F5  | Fill the output template with the extracted content | Seq. 4 |
| F6  | Rewrite image links to `<img class="image" src="./<subfolder>/<file>" border=1>` | Seq. 5 |
| F7  | Write the generated HTML plus image subfolder to a user-chosen output folder | Spec 3, 4 |
| F8  | Remember the chosen output folder between runs | Spec 4 |

### Non-functional

| ID  | Requirement |
|-----|-------------|
| N1  | Standalone Windows `.exe`, no Python install needed |
| N2  | Minimal GUI |
| N3  | Full Japanese / UTF-8 support (content, filenames, folder paths) |
| N4  | Output viewable offline |
| N5  | GUI stays responsive during conversion; clear error messages |
| N6  | Keep the template's HTML 4.01 layout and look |

## 2. Observations from the template

- HTML 4.01 Transitional, `lang="ja"`, UTF-8 declared via `<meta http-equiv>`.
- Title appears twice: `<title>` and the `<h3>` above the article.
- The article is split into table rows: text, then a centered image row, then text.
  So the article must keep the original text and image order.
- Comments: a bold `<p>` holding the author, followed by a `<p>` with the comment text.
  The commented-out block holds `<p style="font-weight:bold"> ()</p>`, which
  suggests the intended format is **`Author (date)`**.
- Image path `./10-26_files/IMG_20251026_065555.jpg` and links
  `index10-26.html` / `index10-27.html` suggest this naming convention:
  page `indexMM-DD.html`, images in `MM-DD_files/` (the browser "Save page" style).
- `../res/styles.css`, `list.html` and `../../../index.html` refer to an existing
  local site that is **not** part of this repository.
- `<-- ... -->` lines (missing `!`) are not valid HTML comments and would show as
  visible text. They are author notes and will be removed from the generated output.

## 3. Ambiguities and owner decisions (all resolved)

1. ✅ **File naming / year — RESOLVED (2026-12-02).** Output goes to
   `<output>/<YYYY>/index<MM-DD>[_N].html`, with images in
   `<output>/<YYYY>/<MM-DD>[_N]_files/`. `_N` is the same-day suffix from the entry
   URL (for example `000000_1` gives `_1`).
   - **Collision rule (Stage 4).** Every generated page records its source in
     `<meta name="hatena-source-url" content="...">`. If `index<MM-DD>[_N].html` already
     exists for the *same* entry, the user is asked (item 10). If it belongs to a
     *different* entry, or is a page we did not generate (e.g. a hand-made page), the
     next free name is used: `index<MM-DD>[_N]-2.html` with `<MM-DD>[_N]-2_files/`.
     The suggestion never points at another entry's files; only an explicit,
     confirmed user choice (item 2) can overwrite them.
2. ✅ **User-editable file name — RESOLVED (2026-12-02, revised).** The names above
   are only *suggestions*; the user can change the page file name before saving.
   - Only the page name is editable. The image folder follows it:
     `index11-03.html` → `11-03_files/`, `trip.html` → `trip_files/`.
   - The year folder (`<YYYY>/`) stays automatic.
   - Flow (Stage 7): URL → Convert → the entry is fetched → a dialog shows
     "Save as: [index11-03.html] (images: 11-03_files/)" with the suggested name,
     editable → OK downloads and writes, Cancel writes nothing.
   - Typed names are checked: `.html` is added if missing; empty names, characters
     Windows forbids (`\ / : * ? " < > |`) and reserved device names are rejected.
   - If the typed name already exists, the user is asked "overwrite or cancel" in the
     same dialog, with what is there: this same entry, a different entry, a page the
     converter did not create, or only an image folder. This applies to any existing
     name (the automatic suggestion itself still skips other pages' names).
3. ✅ **Prev / Next / List / Back links — RESOLVED (2026-12-02).** Kept as static
   placeholders from the template; they are not computed. No archive or `list.html`
   generator. Confirmed in Stage 5: 前へ / 次へ use `href="#"` (clearly unfinished,
   easy to find); 一覧へ (`list.html`) and 戻る (`../../../index.html`) keep the
   sample's links, because they are the same for every page.
4. ✅ **`../res/styles.css` — RESOLVED (2026-12-02).** The reference is kept as-is;
   the output is assumed to sit inside an existing site. No stylesheet is bundled.
5. ✅ **Header `<h2></h2><h3></h3>` — RESOLVED (2026-12-02).** Left empty, as in the
   template.
6. ✅ **Publication date — RESOLVED (2026-12-02).** Used in the file and folder names.
   Comments are shown as `Author (date)`, following the template's commented-out block.
7. ✅ **Article formatting — RESOLVED (2026-12-02).** Basic inline formatting (links,
   bold, `<br>`) is kept; Hatena-specific widgets are dropped.
8. ✅ **Embeds — RESOLVED (2026-12-02).** Blog cards, YouTube and SNS embeds are
   replaced with a plain link.
9. ✅ **Image resolution — RESOLVED (2026-12-02).** Download exactly the `src` URL, as in
   the spec example; no attempt is made to fetch originals.
10. ✅ **Re-converting the same entry — RESOLVED (2026-12-02).** Before writing anything,
    check whether the target `index<MM-DD>[_N].html` or its `_files/` folder already
    exists. If it does, ask the user what to do (overwrite or cancel) instead of
    silently overwriting. Nothing is written until the user confirms.
    - The core code (converter/downloader) only reports that output already exists; the
      GUI asks the question (Stage 7), so the core stays free of UI code and is testable.
    - The output path usually comes from the URL (`/entry/YYYY/MM/DD/...`). Hatena also
      allows custom URLs without a date, so the check may need the fetched publication
      date. It must therefore happen after the page is fetched, before images are downloaded.
11. ✅ **Comments — RESOLVED (2026-12-02).** Comments are not in the page HTML. With the
    owner's approval, they are fetched from Hatena's internal endpoint
    `/api/entry/info?e[]=<entry id>` with the header `X-Requested-With: XMLHttpRequest`
    (the header the server explicitly requires). Verified working on entry 2026/11/03.
    If the request fails, the page is still produced with an empty comment section and
    a notice to the user. Details: `docs/html-analysis.md`.
    - Comment order: **oldest first** (reversed from Hatena's newest-first display).
    - Author line: `<name> (<date time>)`. Guests use their name (e.g. `ポン吉`);
      Hatena users use their id (e.g. `id:kurousagigaiden`). Display names are not fetched.
    - Comment times are converted from UTC to the **computer's local time zone** at
      conversion time (e.g. Pacific time in California), not Japan time.
12. ✅ **Styled text — RESOLVED (2026-12-02).** In addition to links, bold and line
    breaks, keep `<span>` styling for text colour and font size, `<table>` (with its
    rows/cells) and `<hr>`. Other inline styles and Hatena widgets are dropped.

## 4. Technical decisions

- **Flat module layout** (as suggested) instead of a package: the project is small,
  so this keeps it simple for PyInstaller. `pytest.ini` sets `pythonpath = .` so the
  tests can import the modules.
- **Parser:** BeautifulSoup with the built-in `html.parser`, so there is no compiled
  dependency (`lxml`) and packaging stays simpler.
- **Python 3.13** (3.13.17 since Stage 9): both 3.13 and 3.15 are installed. 3.13 is
  used because it is the newest version that PyInstaller and the other dependencies
  have fully settled on. 3.13.0 must not be used (Tk bug in virtual environments).
- **Pinned versions** in `requirements.txt` for reproducible builds.
- **`truststore`** (added in Stage 2). Norton Antivirus on the development machine
  re-signs HTTPS certificates, so `requests` alone fails certificate verification.
  `http_client.py` makes all requests verify against the Windows certificate store,
  like a browser. Verification is never disabled.
- **User-facing error messages** are bilingual (Japanese / English), because the
  blog content and likely users are Japanese.
- **Template:** `templates/template.html` is the sample turned into a Jinja2 template
  (autoescaping on, strict variables). The untouched original stays in `docs/reference/`.
- **Data model** (Stage 3): `BlogEntry` holds the title, the Japan-time date, the
  slug and an ordered list of `TextBlock` (sanitized HTML) / `ImageBlock` (image URL),
  plus `Comment`s and user-facing `warnings`. Sanitizing uses an allowlist: unknown
  tags are unwrapped, so text is never lost. Comment times are stored in UTC and
  converted to local time only when displayed.

- **Settings** (Stage 6): `%APPDATA%/HatenaBlogConverter/settings.json` stores only the
  last output folder. A corrupt file is renamed to `settings.json.bad` and defaults are
  used; a file with a byte-order mark (Notepad, PowerShell 5) is accepted; a saved
  folder that no longer exists counts as unset (the GUI asks again).
- **GUI threading** (Stage 7): fetching and saving run on worker threads that only put
  messages on a queue; the main thread applies them every 100 ms. One conversion at
  a time.
- **Error handling** (Stage 8): every failure ends in a bilingual message or a warning,
  never a raw Python error. HTTP 401/403 suggest a private blog, 404/410 a deleted
  entry, 429 and 5xx suggest retrying later. Malformed dates fall back to the URL date;
  malformed comment data becomes a warning. Paths are kept under Windows' 260-character
  limit (clear error; image names shortened to fit). `data:` images are not downloaded.
  Pages and image folders are written to temporary names first and swapped in at the end.
- **Packaging** (Stage 9): `HatenaBlogConverter.spec` builds one windowed `.exe`
  (~15 MB, no UPX, because UPX-packed files trigger antivirus more often). The template
  is bundled as data. Unexpected errors are shown in a message box, since the exe has
  no console.

## 5. Known limitations and notes

- **Failed image downloads** keep their online address (shown when online) and are
  reported as warnings.
- **Navigation links** 前へ / 次へ are `href="#"` placeholders to be filled in by hand.
- **Comments:** at most 100 per entry (a warning says so if there are more). The comment
  endpoint is undocumented; if Hatena changes it, pages are still produced without
  comments and a warning is shown.
- **Hatena users' display names** are not fetched; their `id:` is shown.
- **One rare failure window:** if writing the page fails right after the images were
  saved (e.g. the disk fills at that moment), converting again repairs it (the tool
  detects the image folder and asks to overwrite).
- **A stalled server** costs up to 30 seconds per image before that image is skipped.
- **The exe is not code-signed:** SmartScreen may warn on first start. Windows 11 only
  was tested; Windows 10 is expected to work.
- **Python 3.13.0 must not be used** for development: Tk cannot start inside a virtual
  environment. Fixed by updating to 3.13.17 (2026-12-02).
- **Flaky Tk start in tests on the development machine:** Tk occasionally fails to read
  one of its own files during pytest runs (also on 3.13.17), apparently outside
  interference such as antivirus scanning. Never seen when starting the app; the GUI
  test fixture retries up to five times.
- **Manual checks** before handing out a build: `docs/manual-test-checklist.md`.

## 6. Stages

| # | Stage | Status |
|---|-------|--------|
| 1 | Requirements analysis and project setup | ✅ Done |
| 2 | Blog retrieval and HTML analysis | ✅ Done |
| 3 | Blog content extraction (`scraper.py`) | ✅ Done |
| 4 | Image downloading and local files (`downloader.py`) | ✅ Done |
| 5 | HTML template conversion (`converter.py`) | ✅ Done |
| 6 | Persistent settings (`settings.py`) | ✅ Done |
| 7 | Tkinter GUI (`gui.py`) | ✅ Done |
| 8 | Testing and error handling | ✅ Done |
| 9 | PyInstaller packaging | ✅ Done |
| 10 | Documentation and final review | ✅ Done (awaiting approval) |
