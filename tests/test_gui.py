"""The GUI workflow.

A real (hidden) Tk window is used, but the network steps (``scrape_entry``,
``save_entry``), the dialogs and the worker thread are replaced, so each
test runs instantly and deterministically. The threading itself is checked
in one test that uses a real worker thread.
"""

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
