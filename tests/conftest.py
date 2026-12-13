"""Load the Home-Assistant-free modules (parser, api) without importing HA."""

import importlib
import sys
import types
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "aldi_timecontrol"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

_pkg = types.ModuleType("atc")
_pkg.__path__ = [str(PKG_DIR)]
sys.modules.setdefault("atc", _pkg)


@pytest.fixture
def parser():
    return importlib.import_module("atc.parser")


@pytest.fixture
def schedule_html() -> str:
    return (FIXTURES / "schedule.html").read_text(encoding="utf-8")
