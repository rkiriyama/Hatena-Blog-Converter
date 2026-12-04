# Manual test checklist

Automated tests (`python -m pytest`) cover the logic with fake network
responses. This checklist covers what only a person at the real window can
check. Run it with the built `.exe` before handing out a new version.

Test entries (blog `skiri251`):

| Entry | Contains |
|---|---|
| https://skiri251.hatenablog.com/entry/2026/01/01/000000_1 | spec sample, 2 images, `_1` suffix |
| https://skiri251.hatenablog.com/entry/2026/11/02/050000 | table, `<hr>`, 13 images |
| https://skiri251.hatenablog.com/entry/2026/11/03/050000 | 6 comments, 15 images |
| https://skiri251.hatenablog.com/entry/2026/11/22/050000 | embeds, coloured text, 10 images |

## Normal use

- [ ] The window opens; text is sharp on a scaled (125 % / 150 %) screen.
- [ ] Browse… chooses a folder; it is still filled in after restarting the app.
- [ ] Convert each test entry: the progress bar moves, the log shows
      "Saved" and "Images: n/n", and **Open folder** opens Explorer.
- [ ] The page opens in a browser offline: text, images (with border),
      table borders, comments with `author (local time)`.
- [ ] The "Save as" dialog: rename to a Japanese name (e.g. `初日の出`);
      the image folder label updates while typing; the page and
      `初日の出_files/` are created.
- [ ] Press Enter in the URL field instead of clicking Convert.

## Re-converting and names

- [ ] Convert the same entry twice: the question says "already converted".
      **No** reopens the dialog; **Cancel** writes nothing; **Yes** overwrites.
- [ ] Type the name of a hand-made page (any `.html` without the tool's meta tag):
      the question says "did not create" and mentions the image folder if any.
- [ ] Type `a?b` or an empty name: an error, then the dialog reopens.

## Errors (the window must never freeze or close)

- [ ] Empty URL / `https://example.com/` → error before anything starts.
- [ ] `https://skiri251.hatenablog.com/entry/2026/11/31/050000` → "not found (404)".
- [ ] Disconnect from the internet (or Wi-Fi off) → "Could not connect";
      Convert becomes available again.
- [ ] Disconnect **after** the dialog appears → image warnings in orange;
      the page still uses the online image addresses.
- [ ] Output folder `C:\Program Files` → "Cannot write to the output folder".
- [ ] Delete the output folder after starting a conversion → clear error.
- [ ] Close the window during a conversion → asks "Quit anyway?".
- [ ] Replace the contents of `%APPDATA%\HatenaBlogConverter\settings.json`
      with garbage → the app still starts; the file is moved to `settings.json.bad`.

## Batch Mode tab

Make a UTF-8 URL file with the four test entries above plus: a `#` comment line, an
empty line, one entry again with `http://` and a trailing `/`, the 404 entry
`…/2026/11/31/050000`, and a line `not a url`.

- [ ] Browse… for the URL file: the count shows "5 URL(s) loaded (2 line(s) skipped)";
      the log lists the duplicate and the invalid line with their line numbers.
- [ ] A URL file saved as ANSI / Shift_JIS (Notepad "ANSI") → "save as UTF-8" error.
- [ ] Fill in Japanese H2 / H3, leave List title empty, choose an **empty** folder, Start.
      While it runs: the progress bar moves, the status shows "n/5: URL", and the
      Single Mode tab's Convert button is disabled.
- [ ] The log shows 4 ✓ lines and 1 ✗ (404); the summary says 4 converted, 1 failed;
      "List written".
- [ ] No year folder: pages, `*_files` folders and `list.html` are directly in the folder.
- [ ] **Open Generated List** opens `list.html` in the browser: title = the H2 text,
      H2/H3 at the top, 4 titles in file order. Each link opens its page.
- [ ] On the pages: H2/H3 at the top; **Next 次へ / Prev 前へ** walk through all four
      pages in file order (top and bottom bars); the first Prev and the last Next are
      grey and not clickable; **一覧へ** returns to the list.
- [ ] **Open Output Folder** opens Explorer.
- [ ] Run the same batch again into the same folder: no question; the same file names
      are updated (no `-2` files appear).
- [ ] Replace `list.html` with a hand-made file, Start: one question.
      **Cancel** → nothing converted, the file is unchanged. **OK** → it is replaced.
- [ ] A URL file with only the 404 entry: "Failed", `list.html` unchanged,
      Open Generated List stays disabled.
- [ ] Close the window during a batch → asks "Quit anyway?".
