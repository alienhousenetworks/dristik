"""Compatibility aliases must not load a second copy of a module (duplicate caches and singletons)."""
import collections
import importlib
import sys


def test_alias_submodule_is_the_canonical_module():
    canonical = importlib.import_module("app.geo.agent_readiness")
    aliased = importlib.import_module("app.intelligence.geo.agent_readiness")
    assert aliased is canonical
    assert aliased.__spec__.name == "app.geo.agent_readiness"


def test_payments_store_is_loaded_once():
    a = importlib.import_module("app.payments.store")
    b = importlib.import_module("app.domain.commercial.payments.store")
    c = importlib.import_module("app.commercial.payments.store")
    assert a is b is c


def test_no_source_file_is_loaded_twice_by_the_app():
    importlib.import_module("app.main")
    by_file = collections.defaultdict(set)
    for name, module in list(sys.modules.items()):
        # Only modules the app imports by package name; tests may load a file under a private name on purpose.
        if name != "app" and not name.startswith("app."):
            continue
        path = getattr(module, "__file__", None) or ""
        if path:
            by_file[path].add(id(module))
    duplicated = sorted(p for p, ids in by_file.items() if len(ids) > 1)
    assert duplicated == []
