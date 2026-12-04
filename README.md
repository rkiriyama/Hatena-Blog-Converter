# Hatena-Blog-Converter

A Windows desktop application that converts Hatena Blog entries into clean HTML pages,
based on a fixed template, and downloads their images to a folder of your choice for
offline viewing. Convert one entry at a time (**Single Mode**), or a whole list of
entries at once, linked with Prev/Next and an index page (**Batch Mode**).

## User guide

### Starting

Double-click `HatenaBlogConverter.exe`. No installation and no Python are needed.

The program is not code-signed, so the first time Windows may show
"Windows protected your PC". Click **More info → Run anyway**.

### Converting an entry (Single Mode tab)

1. Paste the entry's address into **記事のURL / Entry URL**, for example
   `https://skiri251.hatenablog.com/entry/2026/11/03/050000`.
2. Choose the **出力フォルダ / Output folder** with **参照… / Browse…**. It is
   remembered for next time.
3. Click **変換 / Convert** (or press Enter).
4. After the entry is fetched, the **保存 / Save as** dialog shows a suggested file
   name. Keep it or type your own; the image folder name follows it. Click **OK**.
5. The images are downloaded and the page is written. **フォルダを開く / Open folder**
   opens the result in Explorer.

### What is created

```
<output folder>/
└── 2026/                      ← year of the entry
    ├── index11-03.html        ← the page (UTF-8)
    └── 11-03_files/           ← its images
        └── 20261104004235.jpg
```

- The suggested name is `index<month>-<day>.html`. If Hatena's address ends in `_1`,
  `_2`, …, that is added too (`index01-01_1.html`).
- If the suggested name is already used by a different page, `-2`, `-3`, … is added
  instead, so your other pages are never overwritten.
- The page follows the site template: it links to `../res/styles.css`, `list.html`
  and `../../../index.html`, so it is meant to be placed inside your existing site.
  In Single Mode the **Prev 前へ / Next 次へ** links are left as `#` for you to fill
  in, and the H2/H3 headings at the top are empty (Batch Mode fills in both).
- Comments are listed oldest first as `author (date time)`, in this computer's time zone.
- YouTube and other embedded content becomes a plain link.

### Converting the same entry again, or reusing a name

If the chosen name already exists, you are asked what to do. The question says what
is there (this same entry, another entry, or a page this tool did not create):

- **はい / Yes** — overwrite it (its image folder is replaced too).
- **いいえ / No** — go back and choose another name.
- **キャンセル / Cancel** — stop; nothing is written.

### Converting many entries (Batch Mode tab)

1. Make a **URL file**: a text file saved as **UTF-8** (Notepad's default), one entry
   address per line, in the order the pages should be linked:

   ```
   # 2026年 秋のツーリング   ← lines starting with # are notes and are ignored
   https://skiri251.hatenablog.com/entry/2026/11/02/050000
   https://skiri251.hatenablog.com/entry/2026/11/03/050000

   https://skiri251.hatenablog.com/entry/2026/11/22/050000
   ```

   Empty lines and spaces are ignored. A URL that appears twice is converted once
   (at its first position); lines that are not entry addresses are skipped. Both are
   listed in the log with their line number.
2. In the **一括モード / Batch Mode** tab, choose the file with **参照… / Browse…**. The
   number of URLs found is shown under it.
3. Type the **H2** and **H3** texts written at the top of every page and of the list.
   **一覧のタイトル / List title** is optional: when empty, the H2 text is used (else
   H3, else 一覧).
4. Choose the **出力フォルダ / Output folder** (shared with the Single Mode tab).
5. Click **一括変換開始 / Start**. The entries are converted one by one (with a short
   pause between them, to be gentle with the blog); the log shows ✓ or ✗ for each.
   An entry that fails is reported and skipped; the others continue.
6. At the end, **一覧を開く / Open Generated List** opens `list.html` in your browser
   and **出力フォルダを開く / Open Output Folder** opens the folder in Explorer.

What Batch Mode creates — everything directly in the chosen folder (no year folder):

```
<output folder>/
├── list.html             ← links to every page of this batch, in file order
├── index11-02.html       ← Prev/Next link the pages in file order
├── 11-02_files/
├── index11-03.html
├── 11-03_files/
└── …
```

- **Prev 前へ / Next 次へ** link each page to the previous and next *converted* page in
  the URL file (failed entries are skipped). The first page's Prev and the last page's
  Next are grey and not clickable. The **一覧へ** link on every page opens `list.html`.
- Two entries from the same day (or the same date in different years) get
  `index11-03.html` and `index11-03-2.html`.
- Running the same batch again **updates** its pages without asking. Pages this tool did
  not make for that URL are never overwritten (a `-2` name is used instead).
- `list.html` lists **only the current batch**. A `list.html` made by this tool is
  replaced without asking; if the folder has a `list.html` made some other way, you are
  asked once before the batch starts (**OK** replaces it, **キャンセル / Cancel** stops
  without converting anything). If every entry fails, `list.html` is left as it was.
- Only one conversion runs at a time; both tabs are locked while one is running.

### Messages

- **Orange lines (注意 / Warning)** mean the page was made, but something was
  missing — for example an image that could not be downloaded. Such images keep their
  online address, so they still show when you are online.
- **Red lines (エラー / Error)** mean nothing was saved. The message says why
  (no internet connection, entry not found or private, folder not writable, path too
  long, …).

### Settings

The last output folder is stored in `%APPDATA%\HatenaBlogConverter\settings.json`.
Deleting that file simply resets the setting.

## Development

### Requirements

- Windows 10/11
- Python 3.13.1 or a newer 3.13 release (3.13.0 has a bug that stops Tk from starting
  inside a virtual environment)

### Setup

From the repository root, in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell blocks the activation script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call the
interpreter directly: `.\.venv\Scripts\python.exe`.

### Running from source

```powershell
python main.py
```

### Testing

```powershell
python -m pytest
```

The tests use saved pages (`tests/fixtures/`) and fake network responses, so they run
offline and never touch your real settings. The GUI tests open a hidden Tk window;
where Tk is unavailable they are skipped. Checks that need a person at the real window
are listed in [docs/manual-test-checklist.md](docs/manual-test-checklist.md).

### Building the .exe

```powershell
pyinstaller HatenaBlogConverter.spec --clean --noconfirm
```

The result is a single file, `dist\HatenaBlogConverter.exe` (about 15 MB), with no
console window. It unpacks itself into a temporary folder on each start, which takes
a second or two. Before handing out a new build, go through the manual test checklist
with the `.exe`.

### How it works

```
main.py ── gui.py ──┬─ batch.py       Batch Mode: URL file, run the list, link pages, list.html
                    ├─ scraper.py     fetch the entry page + comments → BlogEntry
                    ├─ downloader.py  choose file names, download images, rewrite <img>
                    ├─ converter.py   fill the Jinja2 templates, write the pages
                    └─ settings.py    remember the output folder
            http_client.py: one HTTPS session (Windows certificate store, timeouts)
```

Both modes use the same steps per entry (`scrape_entry` → `plan_output` →
`save_entry`); Batch Mode only skips the Save-as dialog. It works in two passes: pass 1
converts every entry (pages get grey Prev/Next); pass 2 writes the successful pages again
from the data kept in memory, with the real Prev/Next links, and then writes
`list.html` — nothing is downloaded twice.

Comments are not in the entry's HTML; they come from Hatena's internal comment API.
Details of the page structure are in [docs/html-analysis.md](docs/html-analysis.md);
all design decisions are recorded in [PROJECT_PLAN.md](PROJECT_PLAN.md).

### Project layout

```
Hatena-Blog-Converter/
├── main.py                   # Entry point (starts the GUI)
├── gui.py                    # Tkinter window (Single/Batch tabs), Save-as dialog, threads
├── batch.py                  # Batch Mode engine (URL file, navigation, list.html)
├── scraper.py                # Fetch and parse a Hatena Blog entry
├── downloader.py             # Output names, image downloads, <img> rewriting
├── converter.py              # Render the HTML template (Jinja2) and save the page
├── settings.py               # Last output folder (JSON in %APPDATA%)
├── http_client.py            # Shared HTTPS session
├── templates/template.html   # Output page template
├── templates/list.html       # Batch Mode list template
├── HatenaBlogConverter.spec  # PyInstaller build recipe
├── tests/                    # Pytest suite (fixtures/ holds saved pages)
├── docs/                     # html-analysis.md, manual-test-checklist.md,
│                             # reference/ = original specifications and samples
├── requirements.txt
├── pytest.ini
└── PROJECT_PLAN.md           # Requirements, decisions, limitations, stages
```
