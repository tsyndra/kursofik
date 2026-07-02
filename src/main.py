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


def _cmd_build_dish_index(args: argparse.Namespace) -> int:
    _ensure_project_root_on_syspath()
    from src.dish_index import build_dish_course_index_payload, default_index_path, save_dish_index
    from src.iiko_client import load_products_dump

    root = Path(__file__).resolve().parents[1]
    courses_yaml = (root / args.courses_yaml).resolve() if not Path(args.courses_yaml).is_absolute() else Path(args.courses_yaml)
    dump_path = (root / args.products_dump).resolve() if not Path(args.products_dump).is_absolute() else Path(args.products_dump)
    out_path = default_index_path(root, courses_yaml) if not args.output else (
        (root / args.output).resolve() if not Path(args.output).is_absolute() else Path(args.output)
    )

    if not dump_path.is_file():
        print(f"Нет файла выгрузки справочника: {dump_path}", file=sys.stderr)
        return 2
    if not courses_yaml.is_file():
        print(f"Нет конфига курсов: {courses_yaml}", file=sys.stderr)
        return 2

    dump = load_products_dump(dump_path)
    payload = build_dish_course_index_payload(dump.products, dump.groups, courses_yaml)
    save_dish_index(out_path, payload)
    print(f"OK: индекс сохранён: {out_path}")
    st = payload.get("stats") or {}
    print(
        f"  dishes_in_index={st.get('dishes_in_index')} "
        f"unmapped_folder_count={st.get('unmapped_folder_count')} "
        f"folder_nodes_total={st.get('folder_nodes_total')}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kursofik", description="Отчёты iiko → Telegram")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("course-report", help="Отчёт по порядку курсов (за день по МСК)")
    c.set_defaults(func=_cmd_course_report)

    o = sub.add_parser("order-ops", help="Отчёт: заказы официантов (addItemToOrder)")
    o.set_defaults(func=_cmd_order_ops)

    b = sub.add_parser("build-dish-index", help="Собрать data/dish_course_index.json из выгрузки справочника блюд")
    b.add_argument(
        "--products-dump",
        default="data/products_dump.json",
        help="JSON с ключами products/groups (по умолчанию: data/products_dump.json)",
    )
    b.add_argument(
        "--courses-yaml",
        default="config/courses.yaml",
        help="Путь к config/courses.yaml (по умолчанию: config/courses.yaml)",
    )
    b.add_argument(
        "--output",
        default="",
        help="Куда сохранить индекс (по умолчанию берётся из nomenclature.dish_index_path в courses.yaml)",
    )
    b.set_defaults(func=_cmd_build_dish_index)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
