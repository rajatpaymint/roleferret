"""Builds FETCHERS by scanning pipeline.sources for modules that define ATS and fetch(token, company, client).

A module that fails to import (syntax error, missing dependency, ...) is skipped and recorded in BROKEN
(module name -> error), so one bad reader never takes down the fetch. Duplicate ATS names
are a programming error and still raise.
"""
from __future__ import annotations

import importlib
import pkgutil
from typing import Callable, Dict, Tuple


def build_registry(package_name: str) -> Tuple[Dict[str, Callable], Dict[str, str]]:
    pkg = importlib.import_module(package_name)
    fetchers: Dict[str, Callable] = {}
    broken: Dict[str, str] = {}
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name == "registry" or info.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{package_name}.{info.name}")
        except Exception as e:  # SyntaxError is an Exception subclass too
            broken[info.name] = f"{type(e).__name__}: {e}"[:300]
            continue
        ats, fn = getattr(mod, "ATS", None), getattr(mod, "fetch", None)
        if isinstance(ats, str) and callable(fn):
            if ats in fetchers:
                raise RuntimeError(f"duplicate ATS '{ats}' in {package_name}.{info.name}")
            fetchers[ats] = fn
    return fetchers, broken


FETCHERS: Dict[str, Callable]
BROKEN: Dict[str, str]
FETCHERS, BROKEN = build_registry("pipeline.sources")
