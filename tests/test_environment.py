"""Smoke tests: the development environment is usable.

These tests do not exercise application behaviour; they only confirm that
the dependencies, project modules and template resource are in place.
"""

import importlib
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("package", ["requests", "bs4", "jinja2", "truststore", "tkinter"])
def test_third_party_and_stdlib_packages_import(package):
    importlib.import_module(package)


@pytest.mark.parametrize(
    "module",
    ["main", "gui", "scraper", "downloader", "converter", "settings", "http_client", "batch"],
)
def test_project_modules_import(module):
    importlib.import_module(module)


def test_template_exists_and_is_utf8_japanese():
    template = PROJECT_ROOT / "templates" / "template.html"
    text = template.read_text(encoding="utf-8")
    # Japanese navigation labels must survive a UTF-8 round trip.
    for label in ("前へ", "一覧へ", "次へ", "コメント", "戻る"):
        assert label in text


def test_list_template_exists_and_is_utf8_japanese():
    text = (PROJECT_ROOT / "templates" / "list.html").read_text(encoding="utf-8")
    for label in ("一覧", "戻る", "charset=UTF-8"):
        assert label in text
