"""One module object per source file, even when a package is reached through a compatibility alias.

The compatibility shims (app/intelligence.py, app/payments.py, app/domain/__init__.py, ...) register
old package names in ``sys.modules``, e.g. ``sys.modules["app.intelligence.geo"] = app.geo``. That
aliases the package, but Python would still load ``app.intelligence.geo.metrics`` as a *second*
module from ``app/geo/metrics.py``: its caches, locks, registries and singletons would exist twice,
and patching one copy would not affect the other.

This finder resolves a submodule of an aliased package to the canonical module instead: importing
``app.intelligence.geo.metrics`` returns the very object ``app.geo.metrics``.
"""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import sys
from types import ModuleType
from typing import Dict, Optional, Sequence


class _AliasFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self) -> None:
        self._canonical_specs: Dict[str, Optional[importlib.machinery.ModuleSpec]] = {}

    def find_spec(
        self, fullname: str, path: Optional[Sequence[str]] = None, target: Optional[ModuleType] = None
    ) -> Optional[importlib.machinery.ModuleSpec]:
        parent_name, _, child = fullname.rpartition(".")
        if not parent_name.startswith("app"):
            return None
        parent = sys.modules.get(parent_name)
        real_parent = getattr(parent, "__name__", None)
        if not real_parent or real_parent == parent_name:
            return None  # the parent is not an alias
        canonical = f"{real_parent}.{child}"
        if importlib.util.find_spec(canonical) is None:
            return None
        return importlib.machinery.ModuleSpec(fullname, self, origin=canonical)

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType:
        module = importlib.import_module(str(spec.origin))
        # The import system overwrites __spec__ on the returned module; keep the canonical one.
        self._canonical_specs[spec.name] = getattr(module, "__spec__", None)
        return module

    def exec_module(self, module: ModuleType) -> None:
        # Already executed under its canonical name; only restore the spec the import system replaced.
        for alias, spec in list(self._canonical_specs.items()):
            if spec is not None and sys.modules.get(alias) is module:
                module.__spec__ = spec
                del self._canonical_specs[alias]


def install() -> None:
    if not any(isinstance(f, _AliasFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AliasFinder())
