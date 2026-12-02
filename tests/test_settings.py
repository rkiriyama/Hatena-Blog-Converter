"""Persistent settings.

Every test uses a settings file inside pytest's ``tmp_path``; the real
%APPDATA% file is never touched.
"""

import json

import pytest

from settings import Settings, SettingsError, load_settings, save_settings, settings_path


@pytest.fixture
def path(tmp_path):
    return tmp_path / "設定 フォルダ" / "settings.json"  # Japanese + space; not created yet


def test_settings_live_in_appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert settings_path() == tmp_path / "HatenaBlogConverter" / "settings.json"


def test_first_run_gives_defaults(path):
    assert load_settings(path) == Settings(output_dir=None)
    assert not path.exists()  # loading never creates files


def test_save_and_load_round_trip_with_japanese_folder(path, tmp_path):
    folder = tmp_path / "ブログ 保存先"
    save_settings(Settings(output_dir=str(folder)), path)

    assert load_settings(path).output_dir == str(folder)
    text = path.read_text(encoding="utf-8")
    assert "ブログ 保存先" in text  # readable, not \\u escapes
    assert json.loads(text)["version"] == 1
    assert [p.name for p in path.parent.iterdir()] == ["settings.json"]  # no temp file left


def test_save_replaces_previous_value(path):
    save_settings(Settings(output_dir="C:\\a"), path)
    save_settings(Settings(output_dir="C:\\b"), path)
    assert load_settings(path).output_dir == "C:\\b"


@pytest.mark.parametrize(
    "content",
    [
        b"{ not json",
        b"[1, 2, 3]",  # valid JSON, wrong shape
        b'{"output_dir": 42}',  # wrong type
        b"\xff\xfe\x00garbage",  # not UTF-8
    ],
)
def test_corrupt_file_gives_defaults_and_is_kept_aside(path, content):
    path.parent.mkdir()
    path.write_bytes(content)

    assert load_settings(path) == Settings()
    assert not path.exists()
    assert path.with_name("settings.json.bad").read_bytes() == content


def test_file_with_byte_order_mark_is_accepted(path):
    # Notepad and PowerShell 5 ("Out-File -Encoding utf8") write a BOM first.
    path.parent.mkdir()
    path.write_bytes(b"\xef\xbb\xbf" + '{"output_dir": "D:\\\\ブログ"}'.encode("utf-8"))
    assert load_settings(path).output_dir == "D:\\ブログ"
    assert path.exists()  # not set aside as corrupt


def test_unknown_keys_are_ignored(path):
    path.parent.mkdir()
    path.write_text('{"version": 2, "output_dir": "C:\\\\x", "theme": "dark"}', encoding="utf-8")
    assert load_settings(path).output_dir == "C:\\x"


def test_usable_output_dir(tmp_path):
    assert Settings().usable_output_dir() is None
    assert Settings(output_dir="").usable_output_dir() is None
    assert Settings(output_dir=str(tmp_path / "deleted")).usable_output_dir() is None
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    assert Settings(output_dir=str(a_file)).usable_output_dir() is None
    assert Settings(output_dir=str(tmp_path)).usable_output_dir() == tmp_path


def test_save_failure_raises_settings_error(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")  # a file where the settings folder should be

    with pytest.raises(SettingsError, match="Could not save the settings"):
        save_settings(Settings(output_dir="C:\\x"), blocker / "settings.json")
