# Hatena-Blog-Converter

A Windows desktop application that converts Hatena Blog entries into clean, formatted HTML files and downloads their images to a user-selected directory for offline viewing.

> **Status:** Stage 8 (testing and error handling) complete: `python main.py` opens the
> converter window.
> See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the roadmap and open questions.

## Requirements

- Windows 10/11
- Python 3.13 (for development; the finished `.exe` will not need Python)

## Development setup

From the repository root, in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell blocks the activation script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call the
interpreter directly: `.\.venv\Scripts\python.exe`.

## Running

```powershell
python main.py
```

Paste an entry URL, choose the output folder (remembered for next time) and click
**変換 / Convert**. After the entry is fetched, a dialog shows the suggested file name,
which you can change. If the name is already used, you are asked whether to overwrite.

**Python 3.13.0 only:** Tk does not start inside the virtual environment
("Can't find a usable init.tcl"). Updating Python 3.13 to the latest patch release and
recreating `.venv` fixes it. Until then, set the paths in the same PowerShell window:

```powershell
$env:TCL_LIBRARY = "$env:LOCALAPPDATA\Programs\Python\Python313\tcl\tcl8.6"
$env:TK_LIBRARY  = "$env:LOCALAPPDATA\Programs\Python\Python313\tcl\tk8.6"
```

## Inspecting an entry (temporary developer tool)

```powershell
python -m tools.inspect_entry https://skiri251.hatenablog.com/entry/2026/01/01/000000_1
python -m tools.inspect_entry --file tests/fixtures/sample_entry.html

# Convert an entry into a folder (suggested file name; asks nothing)
python -m tools.inspect_entry https://skiri251.hatenablog.com/entry/2026/11/03/050000 --convert C:\path\to\output
# Converting the same entry again stops with a message; add --overwrite to replace it
```

## Testing

```powershell
python -m pytest
```

The tests use saved pages and fake network responses, so they run offline. The GUI
tests need Tk (see the note under *Running*); without it they are skipped. Checks that
need a person at the real window are listed in
[docs/manual-test-checklist.md](docs/manual-test-checklist.md).

## Project layout

```
Hatena-Blog-Converter/
├── main.py            # Entry point
├── gui.py             # Tkinter user interface
├── scraper.py         # Fetch and parse a Hatena Blog entry
├── downloader.py      # Download images, rewrite <img> tags
├── converter.py       # Render the HTML template (Jinja2)
├── settings.py        # Last output folder, in %APPDATA%/HatenaBlogConverter/settings.json
├── http_client.py     # Shared HTTPS session (Windows certificate store)
├── tools/             # Temporary developer scripts (inspect_entry.py)
├── templates/
│   └── template.html  # Output page template
├── tests/             # Pytest suite (fixtures/ holds saved HTML)
├── docs/              # html-analysis.md; reference/ = original spec + template
├── requirements.txt
├── pytest.ini
└── PROJECT_PLAN.md
```
