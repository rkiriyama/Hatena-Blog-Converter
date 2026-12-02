# Hatena-Blog-Converter

A Windows desktop application that converts a Hatena Blog entry into a clean HTML page,
based on a fixed template, and downloads its images to a folder of your choice for
offline viewing.

## User guide

### Starting

Double-click `HatenaBlogConverter.exe`. No installation and no Python are needed.

The program is not code-signed, so the first time Windows may show
"Windows protected your PC". Click **More info → Run anyway**.

### Converting an entry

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
  The 前へ / 次へ (previous / next) links are left as `#` for you to fill in.
- Comments are listed oldest first as `author (date time)`, in this computer's time zone.
- YouTube and other embedded content becomes a plain link.

### Converting the same entry again, or reusing a name

If the chosen name already exists, you are asked what to do. The question says what
is there (this same entry, another entry, or a page this tool did not create):

- **はい / Yes** — overwrite it (its image folder is replaced too).
- **いいえ / No** — go back and choose another name.
- **キャンセル / Cancel** — stop; nothing is written.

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
main.py ── gui.py ──┬─ scraper.py     fetch the entry page + comments → BlogEntry
                    ├─ downloader.py  choose file names, download images, rewrite <img>
                    ├─ converter.py   fill templates/template.html (Jinja2), write the page
                    └─ settings.py    remember the output folder
            http_client.py: one HTTPS session (Windows certificate store, timeouts)
```

Comments are not in the entry's HTML; they come from Hatena's internal comment API.
Details of the page structure are in [docs/html-analysis.md](docs/html-analysis.md);
all design decisions are recorded in [PROJECT_PLAN.md](PROJECT_PLAN.md).

### Project layout

```
Hatena-Blog-Converter/
├── main.py                   # Entry point (starts the GUI)
├── gui.py                    # Tkinter window, Save-as dialog, worker threads
├── scraper.py                # Fetch and parse a Hatena Blog entry
├── downloader.py             # Output names, image downloads, <img> rewriting
├── converter.py              # Render the HTML template (Jinja2) and save the page
├── settings.py               # Last output folder (JSON in %APPDATA%)
├── http_client.py            # Shared HTTPS session
├── templates/template.html   # Output page template
├── HatenaBlogConverter.spec  # PyInstaller build recipe
├── tests/                    # Pytest suite (fixtures/ holds saved pages)
├── docs/                     # html-analysis.md, manual-test-checklist.md,
│                             # reference/ = original specification and template
├── requirements.txt
├── pytest.ini
└── PROJECT_PLAN.md           # Requirements, decisions, limitations, stages
```
