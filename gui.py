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
                 (done/total count images; shown under the progress bar)

Batch Mode (second tab) needs no dialog during the run, so it is one
background step::

    [Start] -> (main thread: ask once if a hand-made list.html is in the way)
            -> thread: convert_batch -> ("batch_progress", done, total, url)...
                                        ("batch_images", done, total)...
                                        ("batch_item", item_or_failure, warnings)...
                                        ("batch_done", result, folder)

Only one conversion runs at a time, in either tab: the controls of both
tabs are disabled while ``self.busy`` is True. Both tabs share the output
folder (and its saved setting) and the log area below the tabs.
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from batch import (
    BatchError,
    BatchFailure,
    BatchItem,
    BatchResult,
    UrlList,
    convert_batch,
    list_needs_confirmation,
    read_url_file,
)
from converter import ConversionResult, error_message, save_entry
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
        self.last_batch: BatchResult | None = None
        self.last_batch_folder: Path | None = None
        self.url_list: UrlList | None = None
        self._messages: queue.Queue = queue.Queue()
        self._session = None  # shared by the fetch and save steps of one conversion
        self._batch_done_count = 0
        self._batch_logged_warnings: dict[int, int] = {}  # id(item) -> warnings logged

        root.title(APP_TITLE)
        root.minsize(680, 600)
        self._build_widgets()
        self._status = self.status_var  # status line of the tab that is running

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
        outer = ttk.Frame(self.root, padding=PAD * 2)
        outer.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        self.notebook = ttk.Notebook(outer)
        self.notebook.grid(row=0, column=0, sticky="ew")
        single = ttk.Frame(self.notebook, padding=PAD * 2)
        batch = ttk.Frame(self.notebook, padding=PAD * 2)
        self.notebook.add(single, text="単一モード / Single Mode")
        self.notebook.add(batch, text="一括モード / Batch Mode")
        self.folder_var = tk.StringVar()  # shared by both tabs (one saved setting)
        self._build_single_tab(single)
        self._build_batch_tab(batch)

        # One log for both modes, below the tabs.
        self.log_text = ScrolledText(outer, height=12, wrap="word", state="disabled",
                                     font="TkDefaultFont")
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(PAD, 0))
        self.log_text.tag_configure("warning", foreground="#b35c00")
        self.log_text.tag_configure("error", foreground="#c00000")
        self.log_text.tag_configure("success", foreground="#1a7f37")

        self.url_entry.focus_set()

    def _build_single_tab(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="記事のURL / Entry URL:").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(frame, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(PAD, 0))
        self.url_entry.bind("<Return>", lambda _: self.on_convert())

        ttk.Label(frame, text="出力フォルダ / Output folder:").grid(
            row=1, column=0, sticky="w", pady=(PAD, 0))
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
        self.images_var = tk.StringVar()  # "画像 / Images: 3/10" under the bar
        ttk.Label(actions, textvariable=self.images_var).grid(row=1, column=1, sticky="w",
                                                              padx=PAD)
        self.open_button = ttk.Button(actions, text="フォルダを開く / Open folder",
                                      command=self.on_open_folder, state="disabled")
        self.open_button.grid(row=0, column=2)

        self.status_var = tk.StringVar(value="待機中 / Ready")
        ttk.Label(frame, textvariable=self.status_var).grid(
            row=3, column=0, columnspan=3, sticky="w")

    def _build_batch_tab(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(1, weight=1)

        def label(row: int, text: str) -> None:
            ttk.Label(frame, text=text).grid(row=row, column=0, sticky="w", pady=(PAD // 2, 0))

        def entry(row: int, variable: tk.StringVar) -> ttk.Entry:
            widget = ttk.Entry(frame, textvariable=variable)
            widget.grid(row=row, column=1, sticky="ew", padx=(PAD, 0), pady=(PAD // 2, 0))
            return widget

        label(0, "URLファイル / URL file:")
        self.url_file_var = tk.StringVar()
        self.url_file_entry = entry(0, self.url_file_var)
        self.url_file_entry.bind("<Return>", lambda _: self.load_url_file())
        self.url_file_button = ttk.Button(frame, text="参照… / Browse…",
                                          command=self.on_browse_url_file)
        self.url_file_button.grid(row=0, column=2, padx=(PAD, 0), pady=(PAD // 2, 0))
        self.url_count_var = tk.StringVar(
            value="1行に1つのURLを書いたテキストファイル / A text file with one URL per line")
        ttk.Label(frame, textvariable=self.url_count_var).grid(
            row=1, column=1, columnspan=2, sticky="w", padx=(PAD, 0))

        label(2, "H2:")
        self.h2_var = tk.StringVar()
        self.h2_entry = entry(2, self.h2_var)
        label(3, "H3:")
        self.h3_var = tk.StringVar()
        self.h3_entry = entry(3, self.h3_var)
        label(4, "一覧のタイトル / List title:")
        self.list_title_var = tk.StringVar()
        self.list_title_entry = entry(4, self.list_title_var)
        ttk.Label(frame, text="任意 / optional").grid(row=4, column=2, sticky="w",
                                                     padx=(PAD, 0), pady=(PAD // 2, 0))

        label(5, "出力フォルダ / Output folder:")
        self.batch_folder_entry = entry(5, self.folder_var)
        self.batch_browse_button = ttk.Button(frame, text="参照… / Browse…",
                                              command=self.on_browse)
        self.batch_browse_button.grid(row=5, column=2, padx=(PAD, 0), pady=(PAD // 2, 0))

        actions = ttk.Frame(frame)
        actions.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(PAD * 2, PAD))
        actions.columnconfigure(1, weight=1)
        self.batch_start_button = ttk.Button(actions, text="一括変換開始 / Start",
                                             command=self.on_batch_start)
        self.batch_start_button.grid(row=0, column=0)
        self.batch_progress = ttk.Progressbar(actions, mode="determinate")
        self.batch_progress.grid(row=0, column=1, sticky="ew", padx=(PAD, 0))
        self.batch_images_var = tk.StringVar()  # images of the entry being converted
        ttk.Label(actions, textvariable=self.batch_images_var).grid(
            row=1, column=1, sticky="w", padx=(PAD, 0))

        self.batch_status_var = tk.StringVar(value="待機中 / Ready")
        ttk.Label(frame, textvariable=self.batch_status_var).grid(
            row=7, column=0, columnspan=3, sticky="w")

        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=3, sticky="w", pady=(PAD, 0))
        self.batch_open_folder_button = ttk.Button(
            buttons, text="出力フォルダを開く / Open Output Folder",
            command=self.on_open_batch_folder, state="disabled")
        self.batch_open_folder_button.pack(side="left")
        self.open_list_button = ttk.Button(
            buttons, text="一覧を開く / Open Generated List",
            command=self.on_open_list, state="disabled")
        self.open_list_button.pack(side="left", padx=(PAD, 0))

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
        for widget in (
            # Single Mode
            self.url_entry, self.folder_entry, self.browse_button, self.convert_button,
            # Batch Mode
            self.url_file_entry, self.url_file_button, self.h2_entry, self.h3_entry,
            self.list_title_entry, self.batch_folder_entry, self.batch_browse_button,
            self.batch_start_button,
        ):
            widget.configure(state=state)
        self._status.set(status)
        if not busy:
            self.images_var.set("")
            self.batch_images_var.set("")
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

    def _checked_folder(self) -> Path:
        """The output folder typed or chosen; raises OutputError if unusable."""
        folder_text = self.folder_var.get().strip()
        if not folder_text:
            raise OutputError("出力フォルダを選択してください。 / Please choose an output folder.")
        return check_output_root(Path(folder_text))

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
            folder = self._checked_folder()
        except (ScraperError, OutputError) as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.root)
            return

        self._remember_folder(folder)
        self.open_button.configure(state="disabled")
        self.last_result = None
        self._status = self.status_var
        self._set_busy(True, "記事を取得中… / Fetching the entry…")
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.log(f"取得 / Fetching: {url}")

        self._session = session = create_session()

        def fetch() -> None:  # runs on the worker thread: no widget access here
            try:
                self._messages.put(("fetched", scrape_entry(url, session=session), folder))
            except Exception as exc:  # reported to the user on the main thread
                self._messages.put(("error", error_message(exc)))

        self._run_in_background(fetch)

    def on_open_folder(self) -> None:
        if self.last_result:
            os.startfile(self.last_result.html_path.parent)  # Windows: open in Explorer

    # -- Batch Mode actions ---------------------------------------------------
    def on_browse_url_file(self) -> None:
        current = self.url_file_var.get().strip()
        chosen = filedialog.askopenfilename(
            parent=self.root,
            initialdir=str(Path(current).parent) if current else None,
            title="URLファイルを選択 / Choose the URL file",
            filetypes=[("テキスト / Text", "*.txt"), ("すべて / All files", "*.*")],
        )
        if chosen:
            self.url_file_var.set(str(Path(chosen)))
            self.load_url_file()

    def load_url_file(self) -> UrlList | None:
        """Read the URL file, show how many URLs it has and log skipped lines.

        Returns None (after telling the user why) if it cannot be used.
        """
        self.url_list = None
        path_text = self.url_file_var.get().strip()
        try:
            if not path_text:
                raise BatchError("URLファイルを選択してください。 / Please choose the URL file.")
            urls = read_url_file(Path(path_text))
        except BatchError as exc:
            self.url_count_var.set("URLファイルを読めません / The URL file cannot be used")
            messagebox.showerror(APP_TITLE, str(exc), parent=self.root)
            return None

        skipped = len(urls.duplicates) + len(urls.invalid)
        count = f"{len(urls.urls)} 件のURL / {len(urls.urls)} URL(s) loaded"
        if skipped:
            count += f"（{skipped} 行スキップ / {skipped} line(s) skipped）"
        self.url_count_var.set(count)
        self.log(f"URLファイル / URL file: {path_text} — {count}")
        for problem in urls.duplicates:
            self.log(f"重複 / Duplicate, line {problem.line}: {problem.text} — {problem.reason}",
                     "warning")
        for problem in urls.invalid:
            self.log(f"無効 / Invalid, line {problem.line}: {problem.text} — {problem.reason}",
                     "warning")
        self.url_list = urls
        return urls

    def on_batch_start(self) -> None:
        if self.busy:
            return  # never two conversions at once
        urls = self.load_url_file()  # read again: the file may have been edited
        if urls is None:
            return
        try:
            folder = self._checked_folder()
        except OutputError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self.root)
            return

        replace_list = False
        if list_needs_confirmation(folder):  # Q4: ask once, before anything is done
            if not messagebox.askokcancel(
                APP_TITLE,
                f"{folder / 'list.html'}\n\n"
                "この list.html はこのツールで作られたものではありません。\n"
                "置き換えて一括変換を始めますか？\n\n"
                "This list.html was not made by this tool.\n"
                "Replace it and start the batch?\n\n"
                "OK: 置き換える / replace    キャンセル / Cancel: 中止 / stop",
                icon="warning",
                parent=self.root,
            ):
                self.log("キャンセルしました。何も変換していません。 / "
                         "Cancelled; nothing was converted.")
                return
            replace_list = True

        self._remember_folder(folder)
        h2, h3 = self.h2_var.get().strip(), self.h3_var.get().strip()
        title = self.list_title_var.get().strip()
        total = len(urls.urls)
        self.last_batch = None
        self.last_batch_folder = folder
        self.batch_open_folder_button.configure(state="disabled")
        self.open_list_button.configure(state="disabled")
        self._batch_done_count = 0
        self._batch_logged_warnings = {}
        self.batch_progress.configure(maximum=total, value=0)
        self._status = self.batch_status_var
        self._set_busy(True, f"一括変換中… / Converting… 0/{total}")
        self.log(f"一括変換開始 / Batch started: {total} 件 / entries → {folder}")

        def work() -> None:  # worker thread: no widget access here
            try:
                result = convert_batch(
                    urls.urls, folder, h2=h2, h3=h3, title=title, replace_list=replace_list,
                    progress=lambda done, total, url: self._messages.put(
                        ("batch_progress", done, total, url)),
                    image_progress=lambda done, total: self._messages.put(
                        ("batch_images", done, total)),
                    # A copy of the warnings: link_pages may add more to the item later.
                    on_result=lambda outcome: self._messages.put(
                        ("batch_item", outcome, list(getattr(outcome, "warnings", [])))),
                )
                self._messages.put(("batch_done", result, folder))
            except Exception as exc:  # e.g. the folder vanished before the start
                self._messages.put(("error", error_message(exc)))

        self._run_in_background(work)

    def on_open_batch_folder(self) -> None:
        if self.last_batch_folder:
            os.startfile(self.last_batch_folder)  # Windows: open in Explorer

    def on_open_list(self) -> None:
        if self.last_batch and self.last_batch.list_path:
            os.startfile(self.last_batch.list_path)  # opens in the default browser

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
                self.status_var.set("画像をダウンロード中… / Downloading images…")
                self.images_var.set(images_text(done, total))
            elif kind == "done":
                self._on_done(*data)
            elif kind == "batch_progress":
                self._on_batch_progress(*data)
            elif kind == "batch_images":
                self.batch_images_var.set(images_text(*data))
            elif kind == "batch_item":
                self._on_batch_item(*data)
            elif kind == "batch_done":
                self._on_batch_done(*data)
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
                self._messages.put(("error", error_message(exc)))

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

    # -- Batch Mode messages (main thread) ------------------------------------
    def _on_batch_progress(self, done: int, total: int, url: str | None) -> None:
        if url:
            self.batch_status_var.set(f"変換中… / Converting… {done + 1}/{total}: {url}")
            self.batch_images_var.set("")  # a new entry: its images are not known yet

    def _on_batch_item(self, outcome: BatchItem | BatchFailure, warnings: list[str]) -> None:
        self._batch_done_count += 1
        self.batch_progress.configure(value=self._batch_done_count)
        if isinstance(outcome, BatchFailure):
            self.log(f"✗ 失敗 / Failed: {outcome.url}\n    {outcome.message}", "error")
        else:
            self.log(f"✓ {outcome.html_path.name}  {outcome.title}  "
                     f"（画像 / images {outcome.images_saved}/{outcome.images_total}）", "success")
            for warning in warnings:
                self.log(f"    注意 / Warning: {warning}", "warning")
            self._batch_logged_warnings[id(outcome)] = len(warnings)
        if self._batch_done_count == int(self.batch_progress["maximum"]):
            self.batch_status_var.set("リンクと一覧を作成中… / Linking pages and writing list.html…")

    def _on_batch_done(self, result: BatchResult, folder: Path) -> None:
        self.last_batch = result
        ok, failed = len(result.succeeded), len(result.failed)
        # Warnings added after an item was logged (Prev/Next could not be written).
        for item in result.succeeded:
            for warning in item.warnings[self._batch_logged_warnings.get(id(item), 0):]:
                self.log(f"注意 / Warning ({item.html_path.name}): {warning}", "warning")
        warnings = sum(len(item.warnings) for item in result.succeeded)

        self.log(f"一括変換終了 / Batch finished: 成功 {ok} 件 / {ok} converted, "
                 f"失敗 {failed} 件 / {failed} failed", "success" if ok and not failed else
                 "warning" if ok else "error")
        if result.list_path:
            self.log(f"一覧を作成しました / List written: {result.list_path}", "success")
            self.open_list_button.configure(state="normal")
        elif result.list_error:
            self.log(f"一覧 / List: {result.list_error}", "warning")
        else:
            self.log("すべて失敗したため list.html は変更していません。 / "
                     "Every entry failed, so list.html was not changed.", "error")
        self.batch_open_folder_button.configure(state="normal")

        if not ok:
            status = "失敗しました / Failed"
        elif failed or warnings or result.list_error:
            problems = failed + warnings + (1 if result.list_error else 0)
            status = f"完了（要確認 {problems} 件） / Done; {problems} problem(s), see the log"
        else:
            status = f"完了 / Done: {ok} 件 / pages"
        self._set_busy(False, status)


def images_text(done: int, total: int) -> str:
    """The line under a progress bar, e.g. ``画像 / Images: 3/10``."""
    return f"画像 / Images: {done}/{total}"


def _report_unexpected_error(exc_type, exc, tb) -> None:
    """Show errors from button handlers in a message box.

    Tkinter normally prints them to the console, which the packaged .exe
    does not have, so they would otherwise disappear silently.
    """
    messagebox.showerror(APP_TITLE, error_message(exc))


def main() -> None:
    root = tk.Tk()
    root.report_callback_exception = _report_unexpected_error
    App(root)
    root.mainloop()
