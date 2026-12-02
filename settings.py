"""Load and save the application's settings (a small JSON file).

The file lives in the user's AppData folder, so it survives updates of the
.exe and needs no administrator rights::

    %APPDATA%\\HatenaBlogConverter\\settings.json

    {
      "version": 1,
      "output_dir": "C:\\\\Users\\\\me\\\\Documents\\\\ブログ"
    }

Loading never fails: a missing file gives the defaults, and an unreadable or
corrupt file is renamed to ``settings.json.bad`` (kept for inspection) before
the defaults are used. Saving can fail (for example, a full disk); it raises
:class:`SettingsError` with a message for the user.

Typical use (as in gui.py)::

    settings = load_settings()
    folder = settings.usable_output_dir()   # None -> ask the user to choose
    ...
    settings.output_dir = str(chosen_folder)
    save_settings(settings)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

APP_FOLDER_NAME = "HatenaBlogConverter"
SETTINGS_FILE_NAME = "settings.json"
SETTINGS_VERSION = 1


class SettingsError(Exception):
    """The settings could not be saved. The message is meant for the user."""


@dataclass
class Settings:
    """Everything the application remembers between runs."""

    output_dir: str | None = None  # last output folder the user chose

    def usable_output_dir(self) -> Path | None:
        """The saved output folder, or None if unset or no longer a folder
        (e.g. deleted, renamed, or on a USB drive that is not plugged in)."""
        if not self.output_dir:
            return None
        path = Path(self.output_dir)
        return path if path.is_dir() else None


def settings_path() -> Path:
    """``%APPDATA%\\HatenaBlogConverter\\settings.json``."""
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / APP_FOLDER_NAME / SETTINGS_FILE_NAME


def _from_json(data: object) -> Settings:
    """Build Settings from parsed JSON; raises ValueError if it is not usable."""
    if not isinstance(data, dict):
        raise ValueError("settings must be a JSON object")
    output_dir = data.get("output_dir")
    if output_dir is not None and not isinstance(output_dir, str):
        raise ValueError("output_dir must be a string")
    # Unknown keys (e.g. from a newer version) are ignored.
    return Settings(output_dir=output_dir or None)


def _set_aside(path: Path) -> None:
    """Rename a corrupt settings file to ``<name>.bad`` (best effort)."""
    try:
        os.replace(path, path.with_name(path.name + ".bad"))
    except OSError:
        pass  # if even that fails, the next save simply overwrites it


def load_settings(path: Path | None = None) -> Settings:
    """Read the settings; return the defaults if there are none or they are broken."""
    path = path or settings_path()
    try:
        # "utf-8-sig" also accepts a leading byte-order mark, which Notepad and
        # PowerShell 5 add when a user edits or creates the file by hand.
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return Settings()  # first run
    except (OSError, UnicodeDecodeError):
        _set_aside(path)
        return Settings()

    try:
        return _from_json(json.loads(text))
    except ValueError:  # includes json.JSONDecodeError
        _set_aside(path)
        return Settings()


def save_settings(settings: Settings, path: Path | None = None) -> None:
    """Write the settings, replacing the old file in one step.

    Raises:
        SettingsError: if the file cannot be written.
    """
    path = path or settings_path()
    data = {"version": SETTINGS_VERSION, "output_dir": settings.output_dir}
    temp = path.with_name(path.name + ".partial")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # ensure_ascii=False keeps Japanese folder names readable in the file.
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="")
        os.replace(temp, path)
    except OSError as exc:
        raise SettingsError(
            f"設定を保存できませんでした。 / Could not save the settings: {exc}"
        ) from exc
    finally:
        temp.unlink(missing_ok=True)
