"""Загрузка модуля из .pyc (восстановление при потере .py)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def load_module_from_pyc(module_name: str, pyc_path: Path) -> object:
    spec = importlib.util.spec_from_file_location(module_name, str(pyc_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {pyc_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


def expose_module(globals_dict: dict[str, object], loaded: object) -> None:
    for k, v in loaded.__dict__.items():
        globals_dict[k] = v
