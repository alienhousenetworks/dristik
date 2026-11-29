"""Static gate: no module may reference an undefined name.

An undefined name only fails when its line runs, which is often an error handler or a rare branch,
so it ships unnoticed. Six such bugs crashed real features (claim ingestion in every specialist,
PDF publishing fallbacks, the final validation gate, GA4 connect, the KI graph endpoint).
"""
from __future__ import annotations

import io
import os

import pytest

pyflakes_api = pytest.importorskip("pyflakes.api")
from pyflakes import messages  # noqa: E402
from pyflakes.reporter import Reporter  # noqa: E402

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")

# Names resolved lazily through a module-level __getattr__ (compatibility shims).
LAZY_EXPORTS = {
    ("analyzers.py", "CroAnalyzer"),
    ("analyzers.py", "analyze_cro"),
}


class _Collector(Reporter):
    def __init__(self):
        super().__init__(io.StringIO(), io.StringIO())
        self.undefined = []

    def flake(self, message):
        if isinstance(message, (messages.UndefinedName, messages.UndefinedExport, messages.UndefinedLocal)):
            rel = os.path.relpath(message.filename, APP_DIR)
            name = message.message_args[0]
            if (rel, name) not in LAZY_EXPORTS:
                self.undefined.append(f"{rel}:{message.lineno} undefined name '{name}'")


def test_backend_has_no_undefined_names():
    collector = _Collector()
    pyflakes_api.checkRecursive([APP_DIR], collector)
    assert not collector.undefined, "Undefined names (runtime NameError):\n" + "\n".join(collector.undefined)
