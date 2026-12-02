"""Tkinter user interface.

Threading model
---------------
Tkinter is not thread-safe: only the main thread may touch widgets. Slow work
(fetching the entry, downloading images) runs on a background thread, which
communicates *only* by putting messages on ``self._messages`` (a
``queue.Queue``). The main thread reads that queue every 100 ms in
:meth:`App._poll` and updates the window.

A conversion has two background steps with a dialog in between::

    [Convert] -> thread: scrape_entry -> ("fetched", entry)
              -> main thread: "Save as" dialog (+ overwrite question)
              -> thread: save_entry -> ("progress", done, total)... ("done", result)

Only one conversion runs at a time: the controls are disabled while
``self.busy`` is True.
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from converter import ConversionResult, save_entry
from downloader import (
    InvalidNameError,
    OutputError,
    OutputPlan,
    check_output_root,
    describe_existing,
    images_dir_name_for,
    normalize_page_name,
    plan_for_name,
    plan_output,
)
from http_client import create_session
from scraper import BlogEntry, ScraperError, scrape_entry, validate_url
from settings import SettingsError, load_settings, save_settings

APP_TITLE = "Hatena Blog Converter"
POLL_MS = 100
PAD = 8


def _error_text(exc: Exception) -> str:
    """User-facing text for an exception raised during a conversion."""
    if isinstance(exc, (ScraperError, OutputError)):
        return str(exc)  # these messages are already written for the user
    return f"予期しないエラーが発生しました。 / Unexpected error: {exc!r}"


# ---------------------------------------------------------------------------
# "Save as" dialog
# ---------------------------------------------------------------------------
class SaveAsDialog(tk.Toplevel):
    """Modal dialog showing the suggested page name, which the user may edit.

    After the dialog closes, ``self.result`` is the typed name, or None if
    the user cancelled.
    """

    def __init__(self, parent: tk.Misc, entry: BlogEntry, folder: Path, suggested: str):
        super().__init__(parent)
        self.title("保存 / Save as")
        self.transient(parent)
        self.resizable(False, False)
        self.result: str | None = None

        frame = ttk.Frame(self, padding=PAD * 2)
        frame.grid(sticky="nsew")
        # wraplength keeps long titles and deep folder paths from making the
        # dialog wider than the screen.
        ttk.Label(frame, text=f"記事 / Entry:  {entry.title}", wraplength=560).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, text=f"保存先 / Folder:  {folder}", wraplength=560).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(PAD // 2, PAD))

        ttk.Label(frame, text="ファイル名 / File name:").grid(row=2, column=0, sticky="w")
        self.name = tk.StringVar(value=suggested)
        name_entry = ttk.Entry(frame, textvariable=self.name, width=40)
        name_entry.grid(row=2, column=1, sticky="ew", padx=(PAD, 0))

        self.images = ttk.Label(frame)
        self.images.grid(row=3, column=1, sticky="w", padx=(PAD, 0), pady=(PAD // 2, 0))
        self.name.trace_add("write", lambda *_: self._update_images_label())
        self._update_images_label()

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(PAD * 2, 0))
        ttk.Button(buttons, text="OK", command=self._ok, default="active").pack(side="left")
        ttk.Button(buttons, text="キャンセル / Cancel", command=self.destroy).pack(
            side="left", padx=(PAD, 0))

        self.bind("<Return>", lambda _: self._ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        name_entry.focus_set()
        name_entry.select_range(0, "end")
        self.grab_set()  # modal: the main window ignores clicks until this closes

    def _update_images_label(self) -> None:
        """Show which image folder goes with the name being typed."""
        try:
            folder = images_dir_name_for(normalize_page_name(self.name.get()))
            self.images.configure(text=f"画像フォルダ / Images:  {folder}/")
        except InvalidNameError:
            self.images.configure(text="")

    def _ok(self) -> None:
        self.result = self.name.get()
        self.destroy()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class App:
    """The main window and the conversion workflow."""

    def __init__(self, root: tk.Tk, settings_file: Path | None = None):
        self.root = root
        self.settings_file = settings_file  # None = the real %APPDATA% file
        self.settings = load_settings(settings_file)
        self.busy = False
        self.last_result: ConversionResult | None = None
        self._messages: queue.Queue = queue.Queue()
        self._session = None  # shared by the fetch and save steps of one conversion

        root.title(APP_TITLE)
        root.minsize(640, 420)
        self._build_widgets()

        folder = self.settings.usable_output_dir()
        if folder:
            self.folder_var.set(str(folder))
        elif self.settings.output_dir:
            self.log(f"前回の出力フォルダが見つかりません。 / The last output folder no longer "
                     f"exists: {self.settings.output_dir}", "warning")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(POLL_MS, self._poll)

    # -- layout ---------------------------------------------------------------
    def _build_widgets(self) -> None:
        frame = ttk.Frame(self.root, padding=PAD * 2)
        frame.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(4, weight=1)

        ttk.Label(frame, text="記事のURL / Entry URL:").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(frame, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(PAD, 0))
        self.url_entry.bind("<Return>", lambda _: self.on_convert())

        ttk.Label(frame, text="出力フォルダ / Output folder:").grid(
            row=1, column=0, sticky="w", pady=(PAD, 0))
        self.folder_var = tk.StringVar()
        self.folder_entry = ttk.Entry(frame, textvariable=self.folder_var)
        self.folder_entry.grid(row=1, column=1, sticky="ew", padx=(PAD, 0), pady=(PAD, 0))
        self.browse_button = ttk.Button(frame, text="参照… / Browse…", command=self.on_browse)
        self.browse_button.grid(row=1, column=2, padx=(PAD, 0), pady=(PAD, 0))

        actions = ttk.Frame(frame)
        actions.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(PAD * 2, PAD))
        actions.columnconfigure(1, weight=1)
        self.convert_button = ttk.Button(actions, text="変換 / Convert", command=self.on_convert)
        self.convert_button.grid(row=0, column=0)
        self.progress = ttk.Progressbar(actions, mode="determinate")
        self.progress.grid(row=0, column=1, sticky="ew", padx=PAD)
        self.open_button = ttk.Button(actions, text="フォルダを開く / Open folder",
                                      command=self.on_open_folder, state="disabled")
        self.open_button.grid(row=0, column=2)

        self.status_var = tk.StringVar(value="待機中 / Ready")
        ttk.Label(frame, textvariable=self.status_var).grid(
            row=3, column=0, columnspan=3, sticky="w")

        self.log_text = ScrolledText(frame, height=12, wrap="word", state="disabled",
                                     font="TkDefaultFont")
        self.log_text.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(PAD // 2, 0))
        self.log_text.tag_configure("warning", foreground="#b35c00")
        self.log_text.tag_configure("error", foreground="#c00000")
        self.log_text.tag_configure("success", foreground="#1a7f37")

        self.url_entry.focus_set()

    # -- small helpers --------------------------------------------------------
    def log(self, text: str, tag: str | None = None) -> None:
        """Append a line to the log area (main thread only)."""
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", (tag,) if tag else ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_busy(self, busy: bool, status: str) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for widget in (self.url_entry, self.folder_entry, self.browse_button, self.convert_button):
            widget.configure(state=state)
        self.status_var.set(status)
        if not busy:
            if str(self.progress["mode"]) == "indeterminate":
                self.progress.stop()  # note: stop() also resets the bar to 0
                self.progress.configure(mode="determinate")
            self._session = None

    def _remember_folder(self, folder: Path) -> None:
        if self.settings.output_dir == str(folder):
            return
        self.settings.output_dir = str(folder)
        try:
            save_settings(self.settings, self.settings_file)
        except SettingsError as exc:
            self.log(str(exc), "warning")  # not fatal: the conversion still works

    def _run_in_background(self, target) -> None:
        """Run ``target`` on a worker thread (tests replace this to run it inline)."""
        threading.Thread(target=target, daemon=True).start()

    # -- user actions ---------------------------------------------------------
    def on_browse(self) -> None:
        initial = self.folder_var.get() or None
        chosen = filedialog.askdirectory(parent=self.root, initialdir=initial,
                                         title="出力フォルダを選択 / Choose output folder")
        if chosen:
            folder = Path(chosen)
            self.folder_var.set(str(folder))
            self._remember_folder(folder)

    def on_convert(self) -> None:
        if self.busy:
            return  # never two conversions at once
        try:
            url = validate_url(self.url_var.get())
            folder_text = self.folder_var.get().strip()
            if not folder_text:
                raise OutputError("出力フォルダを選択してください。 / Please choose an output folder.")
            folder = check_output_root(Path(folder_text))
        except (ScraperError, OutputError) as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.root)
            return

        self._remember_folder(folder)
        self.open_button.configure(state="disabled")
        self.last_result = None
        self._set_busy(True, "記事を取得中… / Fetching the entry…")
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.log(f"取得 / Fetching: {url}")

        self._session = session = create_session()

        def fetch() -> None:  # runs on the worker thread: no widget access here
            try:
                self._messages.put(("fetched", scrape_entry(url, session=session), folder))
            except Exception as exc:  # reported to the user on the main thread
                self._messages.put(("error", _error_text(exc)))

        self._run_in_background(fetch)

    def on_open_folder(self) -> None:
        if self.last_result:
            os.startfile(self.last_result.html_path.parent)  # Windows: open in Explorer

    def on_close(self) -> None:
        if self.busy and not messagebox.askyesno(
            APP_TITLE,
            "変換中です。終了しますか？ / A conversion is running. Quit anyway?",
            parent=self.root,
        ):
            return
        self.root.destroy()

    # -- choosing the file name -----------------------------------------------
    def _ask_name(self, entry: BlogEntry, folder: Path, suggested: str) -> str | None:
        """Show the "Save as" dialog and wait for it (tests replace this)."""
        dialog = SaveAsDialog(self.root, entry, folder, suggested)
        self.root.wait_window(dialog)
        return dialog.result

    def _choose_plan(self, entry: BlogEntry, root_folder: Path) -> tuple[OutputPlan, bool] | None:
        """Let the user confirm or change the name; return (plan, overwrite) or None."""
        suggestion = plan_output(entry, root_folder)
        year_folder = suggestion.html_path.parent
        name = suggestion.html_path.name
        while True:
            typed = self._ask_name(entry, year_folder, name)
            if typed is None:
                return None
            name = typed
            try:
                plan = plan_for_name(entry, root_folder, typed)
            except InvalidNameError as exc:
                messagebox.showerror(APP_TITLE, str(exc), parent=self.root)
                continue  # show the dialog again with what was typed
            if not plan.already_exists:
                return plan, False
            answer = messagebox.askyesnocancel(
                APP_TITLE,
                f"{describe_existing(plan)}\n\n上書きしますか？ / Overwrite?\n"
                "はい / Yes: 上書き / overwrite\n"
                "いいえ / No: 別の名前にする / choose another name\n"
                "キャンセル / Cancel: 中止 / stop",
                icon="warning",
                parent=self.root,
            )
            if answer is True:
                return plan, True
            if answer is None:
                return None
            # answer is False: loop and ask for another name

    # -- messages from the worker thread --------------------------------------
    def _poll(self) -> None:
        self.process_messages()
        self.root.after(POLL_MS, self._poll)

    def process_messages(self) -> None:
        """Handle everything the worker has reported so far (main thread)."""
        while True:
            try:
                message = self._messages.get_nowait()
            except queue.Empty:
                return
            kind, *data = message
            if kind == "fetched":
                self._on_fetched(*data)
            elif kind == "progress":
                done, total = data
                self.progress.configure(maximum=total, value=done)
                self.status_var.set(f"画像をダウンロード中… / Downloading images… {done}/{total}")
            elif kind == "done":
                self._on_done(*data)
            elif kind == "error":
                self.log(f"エラー / Error: {data[0]}", "error")
                self._set_busy(False, "失敗しました / Failed")

    def _on_fetched(self, entry: BlogEntry, root_folder: Path) -> None:
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.log(f"記事 / Entry: {entry.title}（{entry.published:%Y/%m/%d}）")
        self.status_var.set("保存先を確認中… / Choosing where to save…")
        try:
            choice = self._choose_plan(entry, root_folder)
        except OutputError as exc:
            self.log(f"エラー / Error: {exc}", "error")
            self._set_busy(False, "失敗しました / Failed")
            return
        if choice is None:
            self.log("キャンセルしました。何も保存していません。 / Cancelled; nothing was saved.")
            self._set_busy(False, "キャンセル / Cancelled")
            return

        plan, overwrite = choice
        self.status_var.set("保存中… / Saving…")
        session = self._session

        def save() -> None:  # worker thread
            try:
                result = save_entry(
                    entry, plan, session=session, overwrite=overwrite,
                    progress=lambda done, total: self._messages.put(("progress", done, total)),
                )
                self._messages.put(("done", result))
            except Exception as exc:
                self._messages.put(("error", _error_text(exc)))

        self._run_in_background(save)

    def _on_done(self, result: ConversionResult) -> None:
        self.last_result = result
        self.log(f"保存しました / Saved: {result.html_path}", "success")
        self.log(f"画像 / Images: {result.images_saved}/{result.images_total}")
        for warning in result.warnings:
            self.log(f"注意 / Warning: {warning}", "warning")
        self.open_button.configure(state="normal")
        status = "完了 / Done" if not result.warnings else \
            f"完了（注意 {len(result.warnings)} 件） / Done with {len(result.warnings)} warning(s)"
        self._set_busy(False, status)


def _report_unexpected_error(exc_type, exc, tb) -> None:
    """Show errors from button handlers in a message box.

    Tkinter normally prints them to the console, which the packaged .exe
    does not have, so they would otherwise disappear silently.
    """
    messagebox.showerror(APP_TITLE, _error_text(exc))


def main() -> None:
    root = tk.Tk()
    root.report_callback_exception = _report_unexpected_error
    App(root)
    root.mainloop()
