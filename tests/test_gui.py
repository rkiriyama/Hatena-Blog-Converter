"""The GUI workflow.

A real (hidden) Tk window is used, but the network steps (``scrape_entry``,
``save_entry``), the dialogs and the worker thread are replaced, so each
test runs instantly and deterministically. The threading itself is checked
in one test that uses a real worker thread.
"""

import gc
import threading
import tkinter as tk
from datetime import date

import pytest

import gui
from converter import ConversionResult
from scraper import BlogEntry, FetchError
from settings import Settings, load_settings, save_settings

URL = "https://skiri251.hatenablog.com/entry/2026/11/03/050000"


def make_entry():
    return BlogEntry(url=URL, entry_id="1", title="（火）宿題（？）", published=date(2026, 11, 3),
                     slug="050000")


@pytest.fixture
def root():
    # On the development machine, Tk's start-up occasionally fails to read one
    # of its own script files during test runs ("couldn't read file ... No
    # error"), on Python 3.13.17 too. The files exist; it looks like outside
    # interference with file reads (antivirus scanning). It was never seen when
    # starting the app itself. A few retries keep the tests reliable; a real
    # absence of Tk (no display, broken install) still skips.
    for attempt in range(5):
        try:
            window = tk.Tk()
            break
        except tk.TclError as exc:
            error = exc
    else:
        pytest.skip(f"Tk is not available: {error}")
    window.withdraw()
    yield window
    window.destroy()
    # Free this test's Tk variables now, on the main thread. Otherwise Python's
    # garbage collector may free them later on a worker thread of another test;
    # tkinter then waits for the main thread's event loop, which tests do not run,
    # and that test stalls ("main thread is not in main loop"). The real app is
    # unaffected: its variables live as long as the window and mainloop runs.
    gc.collect()


@pytest.fixture
def output_root(tmp_path):
    folder = tmp_path / "ブログ 保存先"
    folder.mkdir()
    return folder


@pytest.fixture
def dialogs(monkeypatch):
    """Record message boxes instead of showing them."""
    shown = {"errors": [], "questions": [], "answers": []}

    def showerror(title, message, **kwargs):
        shown["errors"].append(message)

    def askyesnocancel(title, message, **kwargs):
        shown["questions"].append(message)
        return shown["answers"].pop(0)

    monkeypatch.setattr(gui.messagebox, "showerror", showerror)
    monkeypatch.setattr(gui.messagebox, "askyesnocancel", askyesnocancel)
    return shown


@pytest.fixture
def make_app(root, tmp_path, monkeypatch):
    """Build an App whose background work runs inline, with fake network steps."""
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(gui, "create_session", lambda: "session")
    monkeypatch.setattr(gui, "scrape_entry", lambda url, session: make_entry())

    def fake_save(entry, plan, session, overwrite, progress):
        progress(1, 2)
        progress(2, 2)
        return ConversionResult(plan.html_path, 2, 2, ["画像 1 枚 / one image failed"])

    monkeypatch.setattr(gui, "save_entry", fake_save)

    def factory(saved_folder=None):
        if saved_folder is not None:
            save_settings(Settings(output_dir=str(saved_folder)), settings_file)
        app = gui.App(root, settings_file=settings_file)
        app._run_in_background = lambda target: target()
        app._ask_name = lambda entry, folder, suggested: suggested  # accept the suggestion
        return app

    factory.settings_file = settings_file
    return factory


def log_text(app) -> str:
    return app.log_text.get("1.0", "end")


def convert(app, url=URL, folder=None):
    app.url_var.set(url)
    if folder is not None:
        app.folder_var.set(str(folder))
    app.on_convert()
    app.process_messages()


# --------------------------------------------------------------------------
# Start-up and settings
# --------------------------------------------------------------------------
def test_saved_folder_is_filled_in(make_app, output_root):
    app = make_app(saved_folder=output_root)
    assert app.folder_var.get() == str(output_root)


def test_missing_saved_folder_is_reported_not_filled(make_app, tmp_path):
    app = make_app(saved_folder=tmp_path / "unplugged USB")
    assert app.folder_var.get() == ""
    assert "no longer exists" in log_text(app)


def test_folder_is_remembered_when_converting(make_app, output_root):
    app = make_app()
    convert(app, folder=output_root)
    assert load_settings(make_app.settings_file).output_dir == str(output_root)


# --------------------------------------------------------------------------
# Input checks
# --------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["", "https://example.com/not-an-entry"])
def test_bad_url_is_rejected_before_starting(make_app, output_root, dialogs, url):
    app = make_app()
    convert(app, url=url, folder=output_root)
    assert len(dialogs["errors"]) == 1
    assert app.busy is False and app.last_result is None


@pytest.mark.parametrize("folder", ["", "Z:\\does\\not\\exist"])
def test_bad_folder_is_rejected_before_starting(make_app, dialogs, folder):
    app = make_app()
    convert(app, folder=folder)
    assert len(dialogs["errors"]) == 1
    assert app.last_result is None


# --------------------------------------------------------------------------
# The whole flow
# --------------------------------------------------------------------------
def test_successful_conversion(make_app, output_root):
    app = make_app()
    convert(app, folder=output_root)

    assert app.last_result.html_path == output_root / "2026" / "index11-03.html"
    text = log_text(app)
    assert "Saved:" in text and "index11-03.html" in text
    assert "Images: 2/2" in text
    assert "one image failed" in text  # warnings are shown
    assert app.busy is False
    assert str(app.convert_button["state"]) == "normal"
    assert str(app.open_button["state"]) == "normal"
    assert app.progress["value"] == 2 and app.progress["maximum"] == 2
    assert app.images_var.get() == ""  # the image count is only shown while working


def test_image_count_is_shown_under_the_progress_bar(make_app):
    app = make_app()
    app._messages.put(("progress", 3, 10))
    app.process_messages()
    assert app.images_var.get() == "画像 / Images: 3/10"


def test_fetch_error_is_logged_and_controls_come_back(make_app, output_root, monkeypatch):
    def failing(url, session):
        raise FetchError("記事を取得できません。 / Could not fetch the entry.")

    monkeypatch.setattr(gui, "scrape_entry", failing)
    app = make_app()
    convert(app, folder=output_root)

    assert "Could not fetch the entry" in log_text(app)
    assert app.busy is False and str(app.convert_button["state"]) == "normal"
    assert str(app.open_button["state"]) == "disabled"


def test_unexpected_error_does_not_freeze_the_window(make_app, output_root, monkeypatch):
    def broken(*args, **kwargs):
        raise ZeroDivisionError("bug")

    monkeypatch.setattr(gui, "save_entry", broken)
    app = make_app()
    convert(app, folder=output_root)

    assert "Unexpected error" in log_text(app)
    assert app.busy is False


def test_cancelling_the_dialog_saves_nothing(make_app, output_root, monkeypatch):
    saved = []
    monkeypatch.setattr(gui, "save_entry", lambda *a, **k: saved.append(1))
    app = make_app()
    app._ask_name = lambda entry, folder, suggested: None

    convert(app, folder=output_root)

    assert saved == []
    assert "nothing was saved" in log_text(app)
    assert app.busy is False


def test_no_second_conversion_while_busy(make_app, output_root, monkeypatch):
    started = []
    app = make_app()
    app._run_in_background = lambda target: started.append(target)  # never finishes
    app.url_var.set(URL)
    app.folder_var.set(str(output_root))

    app.on_convert()
    app.on_convert()

    assert len(started) == 1
    assert app.busy is True and str(app.convert_button["state"]) == "disabled"


def test_real_worker_thread_reports_through_the_queue(make_app, output_root, root):
    """The worker never touches widgets; the main thread applies its messages."""
    app = make_app()
    app._run_in_background = gui.App._run_in_background.__get__(app)  # real threads
    widget_threads = []
    original_log = app.log
    app.log = lambda *a: (widget_threads.append(threading.current_thread()), original_log(*a))

    app.url_var.set(URL)
    app.folder_var.set(str(output_root))
    app.on_convert()
    for _ in range(200):  # up to ~2 s
        app.process_messages()
        if app.last_result:
            break
        root.after(10)
    assert app.last_result is not None
    assert all(t is threading.main_thread() for t in widget_threads)


# --------------------------------------------------------------------------
# Choosing the name (the "Save as" step)
# --------------------------------------------------------------------------
def answers(app, *names):
    """Make the Save-as dialog return these names in turn."""
    queue = list(names)
    app._ask_name = lambda entry, folder, suggested: queue.pop(0)


def test_user_can_rename(make_app, output_root):
    app = make_app()
    answers(app, "初日の出")
    plan, overwrite = app._choose_plan(make_entry(), output_root)
    assert plan.html_path.name == "初日の出.html" and overwrite is False


def test_invalid_name_shows_error_and_asks_again(make_app, output_root, dialogs):
    app = make_app()
    answers(app, "bad?name", "good")
    plan, _ = app._choose_plan(make_entry(), output_root)
    assert len(dialogs["errors"]) == 1
    assert plan.html_path.name == "good.html"


def existing_page(output_root, name):
    page = output_root / "2026" / name
    page.parent.mkdir(exist_ok=True)
    page.write_text("<html>hand-made</html>", encoding="utf-8")


def test_existing_name_yes_means_overwrite(make_app, output_root, dialogs):
    existing_page(output_root, "trip.html")
    app = make_app()
    answers(app, "trip")
    dialogs["answers"] = [True]

    plan, overwrite = app._choose_plan(make_entry(), output_root)

    assert plan.html_path.name == "trip.html" and overwrite is True
    assert "did not create" in dialogs["questions"][0]


def test_existing_name_no_means_choose_another(make_app, output_root, dialogs):
    existing_page(output_root, "trip.html")
    app = make_app()
    answers(app, "trip", "trip2")
    dialogs["answers"] = [False]

    plan, overwrite = app._choose_plan(make_entry(), output_root)

    assert plan.html_path.name == "trip2.html" and overwrite is False


def test_existing_name_cancel_stops(make_app, output_root, dialogs):
    existing_page(output_root, "trip.html")
    app = make_app()
    answers(app, "trip")
    dialogs["answers"] = [None]
    assert app._choose_plan(make_entry(), output_root) is None


def test_folder_removed_during_fetch_is_reported(make_app, output_root, monkeypatch):
    def fetch_then_folder_vanishes(url, session):
        output_root.rmdir()  # e.g. a USB drive unplugged while fetching
        return make_entry()

    monkeypatch.setattr(gui, "scrape_entry", fetch_then_folder_vanishes)
    app = make_app()
    convert(app, folder=output_root)

    assert "does not exist" in log_text(app)
    assert app.busy is False and app.last_result is None


def test_too_long_name_shows_error_and_asks_again(make_app, output_root, dialogs):
    app = make_app()
    # A valid 95-character name inside a deep folder: the whole path is too long.
    answers(app, "x" * 95, "short")
    deep = output_root / ("d" * 100)
    deep.mkdir()

    plan, _ = app._choose_plan(make_entry(), deep)

    assert "save path is too long" in dialogs["errors"][0]
    assert plan.html_path.name == "short.html"


def test_save_as_dialog_updates_image_folder_label(root, output_root):
    dialog = gui.SaveAsDialog(root, make_entry(), output_root / "2026", "index11-03.html")
    try:
        assert "11-03_files/" in dialog.images["text"]
        dialog.name.set("旅行")
        assert "旅行_files/" in dialog.images["text"]
        dialog.name.set("bad?")
        assert dialog.images["text"] == ""
        dialog._ok()
        assert dialog.result == "bad?"  # validation happens after the dialog closes
    finally:
        if dialog.winfo_exists():
            dialog.destroy()


# ==========================================================================
# Batch Mode tab
# ==========================================================================
import functools  # noqa: E402

import batch  # noqa: E402
from downloader import OutputError  # noqa: E402
from test_batch import FakeBlog, entry_page, entry_url  # noqa: E402


@pytest.fixture
def blog(monkeypatch):
    """The real batch engine, talking to an offline fake blog with no pauses."""
    fake = FakeBlog({})
    monkeypatch.setattr(gui, "convert_batch", functools.partial(
        batch.convert_batch, session=fake, sleep=lambda seconds: None))
    return fake


@pytest.fixture
def ask_ok(monkeypatch):
    """Record the list.html question; answer with the values in ``answers``."""
    asked = {"questions": [], "answers": []}

    def askokcancel(title, message, **kwargs):
        asked["questions"].append(message)
        return asked["answers"].pop(0)

    monkeypatch.setattr(gui.messagebox, "askokcancel", askokcancel)
    return asked


def url_file(tmp_path, *lines):
    path = tmp_path / "記事 一覧.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def add_pages(fake, *days, missing=()):
    """Serve entries for these November days; return their URLs in that order."""
    urls = [entry_url(2026, 11, d) for d in days]
    for url, day in zip(urls, days):
        if day not in missing:
            fake.pages[url] = entry_page(f"記事{day}", 2026, 11, day)
    return urls


def start_batch(app, path, folder, h2="", h3="", title=""):
    app.url_file_var.set(str(path))
    app.folder_var.set(str(folder))
    app.h2_var.set(h2)
    app.h3_var.set(h3)
    app.list_title_var.set(title)
    app.on_batch_start()
    app.process_messages()


def test_window_has_single_and_batch_tabs_sharing_the_folder(make_app):
    app = make_app()
    tabs = [app.notebook.tab(t, "text") for t in app.notebook.tabs()]
    assert tabs == ["単一モード / Single Mode", "一括モード / Batch Mode"]
    assert str(app.batch_folder_entry["textvariable"]) == str(app.folder_entry["textvariable"])
    assert str(app.open_list_button["state"]) == "disabled"


def test_loading_the_url_file_shows_count_and_skipped_lines(make_app, tmp_path):
    app = make_app()
    good = entry_url(2026, 11, 1)
    app.url_file_var.set(str(url_file(tmp_path, "# メモ", good, good + "/", "not a url")))

    urls = app.load_url_file()

    assert urls.urls == [good]
    assert app.url_count_var.get().startswith("1 件のURL / 1 URL(s) loaded")
    assert "2 line(s) skipped" in app.url_count_var.get()
    log = log_text(app)
    assert "Duplicate, line 3" in log and "Invalid, line 4" in log


@pytest.mark.parametrize("name", ["", "ない.txt"])
def test_unusable_url_file_is_rejected_before_starting(make_app, tmp_path, output_root,
                                                       dialogs, blog, name):
    app = make_app()
    start_batch(app, tmp_path / name if name else "", output_root)  # "" = nothing chosen
    assert dialogs["errors"] and not app.busy
    assert blog.requested == [] and app.last_batch is None


def test_bad_folder_is_rejected_before_the_batch(make_app, tmp_path, dialogs, blog):
    app = make_app()
    path = url_file(tmp_path, *add_pages(blog, 1))
    start_batch(app, path, tmp_path / "missing")
    assert "does not exist" in dialogs["errors"][0]
    assert blog.requested == []


def test_successful_batch(make_app, tmp_path, output_root, blog):
    app = make_app()
    path = url_file(tmp_path, *add_pages(blog, 1, 2))

    start_batch(app, path, output_root, h2="ツーリング", h3="2026年")

    result = app.last_batch
    assert [i.html_path.name for i in result.succeeded] == ["index11-01.html", "index11-02.html"]
    assert result.list_path == output_root / "list.html"
    assert "<h2>ツーリング</h2>" in result.list_path.read_text(encoding="utf-8")
    assert not app.busy and app.batch_status_var.get() == "完了 / Done: 2 件 / pages"
    assert str(app.open_list_button["state"]) == "normal"
    assert str(app.batch_open_folder_button["state"]) == "normal"
    assert int(app.batch_progress["value"]) == 2 == int(app.batch_progress["maximum"])
    assert app.batch_images_var.get() == ""  # the image count is only shown while working
    log = log_text(app)
    assert "✓ index11-01.html  記事1" in log and "List written" in log
    assert load_settings(make_app.settings_file).output_dir == str(output_root)
    assert app.status_var.get() == "待機中 / Ready"  # the Single Mode tab is untouched


def test_batch_image_count_is_shown_under_the_progress_bar(make_app):
    app = make_app()
    app._messages.put(("batch_images", 1, 4))
    app.process_messages()
    assert app.batch_images_var.get() == "画像 / Images: 1/4"
    app._messages.put(("batch_progress", 1, 3, "https://example.com/next"))
    app.process_messages()
    assert app.batch_images_var.get() == ""  # cleared when the next entry starts


def test_failures_are_logged_and_the_rest_converted(make_app, tmp_path, output_root, blog):
    app = make_app()
    urls = add_pages(blog, 1, 2, 3, missing=(2,))
    start_batch(app, url_file(tmp_path, *urls), output_root)

    assert len(app.last_batch.succeeded) == 2
    assert f"✗ 失敗 / Failed: {urls[1]}" in log_text(app) and "404" in log_text(app)
    assert "1 problem(s)" in app.batch_status_var.get()
    assert str(app.open_list_button["state"]) == "normal"


def test_every_entry_failing_leaves_no_list(make_app, tmp_path, output_root, blog):
    app = make_app()
    start_batch(app, url_file(tmp_path, *add_pages(blog, 1, missing=(1,))), output_root)

    assert app.last_batch.list_path is None
    assert not (output_root / "list.html").exists()
    assert "list.html was not changed" in log_text(app)
    assert app.batch_status_var.get() == "失敗しました / Failed"
    assert str(app.open_list_button["state"]) == "disabled"
    assert not app.busy


def test_hand_made_list_cancel_converts_nothing(make_app, tmp_path, output_root, blog, ask_ok):
    (output_root / "list.html").write_text("手作り", encoding="utf-8")
    ask_ok["answers"] = [False]
    app = make_app()

    start_batch(app, url_file(tmp_path, *add_pages(blog, 1)), output_root)

    assert len(ask_ok["questions"]) == 1 and "not made by this tool" in ask_ok["questions"][0]
    assert blog.requested == [] and app.last_batch is None and not app.busy
    assert (output_root / "list.html").read_text(encoding="utf-8") == "手作り"


def test_hand_made_list_ok_replaces_it(make_app, tmp_path, output_root, blog, ask_ok):
    (output_root / "list.html").write_text("手作り", encoding="utf-8")
    ask_ok["answers"] = [True]
    app = make_app()

    start_batch(app, url_file(tmp_path, *add_pages(blog, 1)), output_root)

    assert app.last_batch.list_error is None
    assert "記事1" in (output_root / "list.html").read_text(encoding="utf-8")


def test_tool_made_list_is_replaced_without_asking(make_app, tmp_path, output_root, blog,
                                                   ask_ok):
    app = make_app()
    start_batch(app, url_file(tmp_path, *add_pages(blog, 1)), output_root)
    start_batch(app, url_file(tmp_path, *add_pages(blog, 2)), output_root)
    assert ask_ok["questions"] == []
    assert "index11-02.html" in (output_root / "list.html").read_text(encoding="utf-8")


def test_both_tabs_are_locked_while_a_batch_runs(make_app, tmp_path, output_root, blog):
    app = make_app()
    pending = []
    app._run_in_background = pending.append  # keep the batch "running"
    start_batch(app, url_file(tmp_path, *add_pages(blog, 1)), output_root)

    assert app.busy
    for widget in (app.convert_button, app.url_entry, app.batch_start_button,
                   app.url_file_button, app.h2_entry, app.batch_browse_button):
        assert str(widget["state"]) == "disabled"
    app.on_batch_start()
    app.url_var.set(URL)
    app.on_convert()
    assert len(pending) == 1  # neither a second batch nor a single conversion started

    pending[0]()
    app.process_messages()
    assert not app.busy and str(app.convert_button["state"]) == "normal"


def test_link_warning_from_the_second_pass_is_logged(make_app, tmp_path, output_root, blog,
                                                     monkeypatch):
    real_write = batch.write_page

    def fail_first_relink(html, path):
        if path.name == "index11-01.html":
            raise OutputError("disk full")
        real_write(html, path)

    monkeypatch.setattr(batch, "write_page", fail_first_relink)
    app = make_app()
    start_batch(app, url_file(tmp_path, *add_pages(blog, 1, 2)), output_root)

    assert "Warning (index11-01.html)" in log_text(app) and "disk full" in log_text(app)
    assert "1 problem(s)" in app.batch_status_var.get()


def test_batch_runs_on_a_real_worker_thread(make_app, tmp_path, output_root, blog, root):
    app = make_app()
    app._run_in_background = gui.App._run_in_background.__get__(app)  # real threads
    widget_threads = []
    original_log = app.log
    app.log = lambda *a: (widget_threads.append(threading.current_thread()), original_log(*a))

    start_batch(app, url_file(tmp_path, *add_pages(blog, 1, 2)), output_root)
    for _ in range(300):  # up to ~3 s
        app.process_messages()
        if app.last_batch:
            break
        root.after(10)
    assert app.last_batch is not None, (app.busy, app.batch_status_var.get(), log_text(app))
    assert len(app.last_batch.succeeded) == 2
    assert all(t is threading.main_thread() for t in widget_threads)
