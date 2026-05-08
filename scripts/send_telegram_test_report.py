#!/usr/bin/env python3
"""Устарело в пользу send_course_report_telegram.py (реальный журнал iiko). Оставлено для совместимости."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_real = Path(__file__).resolve().parent / "send_course_report_telegram.py"
spec = importlib.util.spec_from_file_location("_course_report", _real)
if spec is None or spec.loader is None:
    raise RuntimeError("cannot load send_course_report_telegram.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
raise SystemExit(mod.main())
