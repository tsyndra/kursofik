#!/usr/bin/env python3
"""
Отчёт в Telegram по журналу операций iikoServer (GET /resto/api/events).

По умолчанию: только живой API, календарный **вчера** по московскому времени (без демо и без локальных XML).

Переменные окружения:
  COURSE_REPORT_DAY   — по умолчанию не задавать (= вчера по МСК); иначе: today | YYYY-MM-DD
  Каждый запуск: журнал только из GET /api/events (свежий XML). Локальный файл не используется.
  COURSE_REPORT_IIKO_USE_LOCAL_XML=1 и COURSE_REPORT_XML=/путь — только отладка без запроса журнала к iiko
  COURSE_REPORT_FILTER_BY_MSK_DAY=1 — отфильтровать события по календарному дню отчёта в МСК (по умолчанию выкл.:
    иначе при сдвиге <date> в журнале относительно суток отчёта отбрасываются все события и в Telegram «нарушений нет» при реальных нарушениях)
  COURSE_REPORT_STAFF_JSON — опционально: путь к JSON { "uuid": "ФИО" } для подстановки имён (поверх /api/employees)
  IIKO_BRANCH_NAME / COURSE_REPORT_BRANCH — явное название филиала для подписи в Telegram (иначе берётся из хоста IIKO_BASE_URL)

Запуск (каждый день за вчера):
  cd /path/to/kursofik && PYTHONPATH=. python scripts/send_course_report_telegram.py
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from zoneinfo import ZoneInfo

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.config import Settings, env_bool
from src.course_rules import CourseResolver, Violation, build_sequence_and_violations
from src.dish_index import load_dish_index_map, read_dish_index_meta
from src.events_parser import DishEvent, group_by_order, parse_dish_events
from src.iiko_staff import load_staff_json_override, parse_employees_xml
from src.iiko_resto import (
    fetch_employees_xml_only,
    fetch_events_and_employees_xml_for_msk_day,
    resolve_report_day,
)
from src.report_branch import build_report_subtitle
from src.telegram_notify import (
    build_analytics_report,
    build_channel_digest,
    compute_period_stats,
    iiko_window_caption,
    send_channel_digest,
)


def _filter_events_by_msk_day(events: list[DishEvent], day: date) -> list[DishEvent]:
    """Календарный день по МСК. Время без TZ в журнале считаем локальным временем МСК."""
    msk = ZoneInfo("Europe/Moscow")
    start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=msk)
    end = start + timedelta(days=1)
    start_u = start.astimezone(timezone.utc)
    end_u = end.astimezone(timezone.utc)
    out: list[DishEvent] = []
    for e in events:
        t = e.at
        if t.tzinfo is None:
            t = t.replace(tzinfo=msk)
        tu = t.astimezone(timezone.utc)
        if start_u <= tu < end_u:
            out.append(e)
    return out


def main() -> int:
    root = _ROOT
    settings = Settings.load(root)

    use_local_xml = env_bool("COURSE_REPORT_IIKO_USE_LOCAL_XML", False)
    xml_path = (os.environ.get("COURSE_REPORT_XML", "").strip() if use_local_xml else "")
    if use_local_xml and not xml_path:
        print("Нужен COURSE_REPORT_XML при COURSE_REPORT_IIKO_USE_LOCAL_XML=1", file=sys.stderr)
        return 1
    if os.environ.get("COURSE_REPORT_XML", "").strip() and not use_local_xml:
        print(
            "Подсказка: COURSE_REPORT_XML задан, но игнорируется (живой API). "
            "Для файла задайте COURSE_REPORT_IIKO_USE_LOCAL_XML=1.",
            file=sys.stderr,
        )
    staff_json_path = os.environ.get("COURSE_REPORT_STAFF_JSON", "").strip()
    day = resolve_report_day(os.environ.get("COURSE_REPORT_DAY"))

    emp_xml = ""
    if xml_path:
        p = Path(xml_path).expanduser().resolve()
        if not p.is_file():
            print(f"Нет файла COURSE_REPORT_XML={p}", file=sys.stderr)
            return 1
        xml_text = p.read_text(encoding="utf-8")
        subtitle_src = f"файл {p.name}"
        sha1 = settings.iiko_password_sha1
        plain = settings.iiko_password
        if sha1 or plain:
            emp_xml = fetch_employees_xml_only(
                settings.iiko_base_url,
                settings.iiko_login,
                password_sha1_hex=sha1,
                password_plain=plain,
            )
    else:
        sha1 = settings.iiko_password_sha1
        plain = settings.iiko_password
        if not sha1 and not plain:
            print("Нужен IIKO_PASSWORD_SHA1 или IIKO_PASSWORD в .env", file=sys.stderr)
            return 1
        xml_text, emp_xml = fetch_events_and_employees_xml_for_msk_day(
            settings.iiko_base_url,
            settings.iiko_login,
            password_sha1_hex=sha1,
            password_plain=plain,
            day=day,
        )
        subtitle_src = "журнал iikoServer (REST)"

    raw_add_item = xml_text.count("addItemToOrder")
    if raw_add_item == 0 and len(xml_text) > 5000:
        print(
            "ОШИБКА КОНФИГУРАЦИИ: в XML журнала нет ни одного события addItemToOrder. "
            "Часто журнал вбивки блюд есть на сервере конкретной точки (RMS), "
            "а на групповом/центральном URL iiko в /api/events приходят только репликация, учёт и т.п. "
            "Смените IIKO_BASE_URL на тот хост, где в выгрузке реально есть addItemToOrder.",
            file=sys.stderr,
        )

    parsed = parse_dish_events(
        xml_text,
        settings.event_types,
        require_waiter_attribute=settings.require_waiter_attribute,
    )
    # По умолчанию все события из выгрузки (файл или API): окно from_time/to_time уже задаёт iiko.
    # Фильтр по календарю МСК в <date> опционален — при сдвиге даты в журнале он обнуляет отчёт и даёт ложное «нарушений нет».
    if env_bool("COURSE_REPORT_FILTER_BY_MSK_DAY", False):
        events = _filter_events_by_msk_day(parsed, day)
        if not events and parsed:
            print(
                "Предупреждение: COURSE_REPORT_FILTER_BY_MSK_DAY=1 отбросил все события "
                f"для {day:%d.%m.%Y} МСК — нарушений в отчёте не будет. Проверьте <date> в XML или отключите фильтр.",
                file=sys.stderr,
            )
    else:
        events = parsed

    staff: dict[str, str] = parse_employees_xml(emp_xml) if emp_xml else {}
    staff.update(load_staff_json_override(Path(staff_json_path)) if staff_json_path else {})
    report_subtitle = build_report_subtitle(settings.iiko_base_url, events)
    groups = group_by_order(events)

    index_path = root / "data/dish_course_index.json"
    dish_map = load_dish_index_map(index_path) if index_path.is_file() else None
    resolver = CourseResolver.from_yaml(settings.courses_config, dish_index_map=dish_map)

    violations: list[Violation] = []
    for _on, evs in sorted(groups.items()):
        _, vs = build_sequence_and_violations(evs, resolver)
        violations.extend(vs)
    violations.sort(key=lambda v: (v.curr_step.at, v.order_num))

    stats = compute_period_stats(groups, resolver)
    index_meta = read_dish_index_meta(root, settings.courses_config)

    from_str = f"{day:%Y-%m-%d}T00:00:00"
    to_str = f"{day + timedelta(days=1):%Y-%m-%d}T00:00:00"
    caption = iiko_window_caption(from_str, to_str)

    digest = build_channel_digest(
        period_caption=caption,
        violations=violations,
        resolver=resolver,
        staff=staff,
        subtitle=report_subtitle,
        rich=True,
        report_day=day,
    )
    analytics = build_analytics_report(
        period_caption=caption,
        stats=stats,
        violations_count=len(violations),
        index_meta=index_meta,
        subtitle=report_subtitle,
        rich=True,
    )

    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        print("Нет TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    # Два сообщения в HTML как в канале: нарушения, затем сводка.
    send_channel_digest(
        settings.telegram_bot_token,
        settings.telegram_chat_id,
        digest,
        parse_mode="HTML",
        pause_sec=0.65,
    )
    send_channel_digest(
        settings.telegram_bot_token,
        settings.telegram_chat_id,
        analytics,
        parse_mode="HTML",
        pause_sec=0.65,
    )
    print(f"Отправлено: день {day:%d.%m.%Y} ({subtitle_src}), нарушений={len(violations)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
