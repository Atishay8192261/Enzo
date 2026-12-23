"""Packages that load when they are first used, not when Enzo starts."""

import importlib.util
import sys
from types import ModuleType


def later(name: str) -> ModuleType:
    """``import name``, put off until something is asked of it.

    For the few big packages that most starts never need (another provider's SDK). Type checkers
    need the real import beside it, under ``TYPE_CHECKING``.
    """
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.find_spec(name)
    if spec is None or spec.loader is None:
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)
    spec.loader = importlib.util.LazyLoader(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
