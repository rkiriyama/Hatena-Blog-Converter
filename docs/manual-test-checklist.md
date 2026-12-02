# Manual test checklist

Automated tests (`python -m pytest`) cover the logic with fake network
responses. This checklist covers what only a person at the real window can
check. Run it before a release (Stage 9 and later, on the `.exe` as well).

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
