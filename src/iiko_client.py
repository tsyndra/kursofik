"""Восстановление из __pycache__ (исходник мог быть удалён)."""
from __future__ import annotations

from pathlib import Path

from ._load_pyc import expose_module, load_module_from_pyc

_pyc = Path(__file__).parent / "__pycache__" / "iiko_client.cpython-310.pyc"
if not _pyc.is_file():
    raise ImportError(f"Нет {_pyc} — восстановите iiko_client.py вручную.")
_ld = load_module_from_pyc(__name__, _pyc)
expose_module(globals(), _ld)
