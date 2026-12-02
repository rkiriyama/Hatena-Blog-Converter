# Hatena-Blog-Converter

A Windows desktop application that converts Hatena Blog entries into clean, formatted HTML files and downloads their images to a user-selected directory for offline viewing.

> **Status:** Stage 6 (persistent settings) complete. Entries can be converted from the
> command line with the developer tool below. The GUI is not implemented yet.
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
