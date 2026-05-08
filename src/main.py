"""
CLI точка входа для локального запуска.

Исторически тут был загрузчик `.pyc` на случай потери исходников, но такой подход
ломается, если `.pyc` скомпилирован из самого загрузчика. Сейчас держим
самодостаточный CLI, который вызывает уже существующие скрипты из `scripts/`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _ensure_project_root_on_syspath() -> None:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _cmd_course_report(_args: argparse.Namespace) -> int:
    _ensure_project_root_on_syspath()
    from scripts.send_course_report_telegram import main as course_main

    return int(course_main() or 0)


def _cmd_order_ops(_args: argparse.Namespace) -> int:
    _ensure_project_root_on_syspath()
    from scripts.send_order_operations_telegram import main as ops_main

    return int(ops_main() or 0)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kursofik", description="Отчёты iiko → Telegram")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("course-report", help="Отчёт по порядку курсов (за день по МСК)")
    c.set_defaults(func=_cmd_course_report)

    o = sub.add_parser("order-ops", help="Отчёт: заказы официантов (addItemToOrder)")
    o.set_defaults(func=_cmd_order_ops)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
