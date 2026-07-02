#!/usr/bin/env python3
"""
Отчёт в Telegram: заказы официанта — сгруппировано по официанту, внутри заказа все addItemToOrder.

Каждый запуск: GET /api/events → свежий XML с iiko, парсинг только из него (локальные файлы журнала не читаются).

По умолчанию: календарные сутки отчётного дня по МСК; в отчёт входят addItem из этой выгрузки после фильтра по дате.

  ORDER_OPS_REQUIRE_WAITER=0 — включать события без waiter (доставка и т.п.)
  ORDER_OPS_FILTER_BY_EVENT_DATE=0 — не фильтровать по календарной дате операции в МСК (по умолчанию 1)
  ORDER_OPS_DAY — yesterday | today | YYYY-MM-DD (по умолчанию вчера по МСК).
    Не использует COURSE_REPORT_DAY (иначе today для курсов тянет «сегодня» и сюда).
  IIKO_EVENTS_WINDOW — см. iiko_resto (по умолчанию utc_z: сутки МСК как UTC…Z; msk_naive — если сервер в МСК)
  IIKO_BASE_URL — хост с журналом addItem

  PYTHONPATH=. python scripts/send_order_operations_telegram.py
"""
from __future__ import annotations

import html
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from zoneinfo import ZoneInfo

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.config import Settings, env_bool
from src.events_parser import DishEvent, OrderKey, group_by_order, parse_dish_events
from src.iiko_staff import load_staff_json_override, parse_employees_xml
from src.iiko_resto import fetch_events_and_employees_xml_for_msk_day, resolve_report_day
from src.report_branch import branch_label_for_report, branch_host_for_report, department_ids_summary
from src.telegram_notify import (
    format_event_time_msk_for_report,
    iiko_window_caption,
    resolve_waiter_display,
    send_channel_digest,
)


def _h(s: str) -> str:
    return html.escape(s, quote=False)


def _filter_events_by_msk_day(events: list[DishEvent], day: date) -> list[DishEvent]:
    """Только события, у которых время операции (поле <date> в XML → at) в календарный день day по МСК."""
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


def _msk_bounds(events: list[DishEvent]) -> tuple[datetime | None, datetime | None]:
    """Минимальное и максимальное время событий в МСК (игнор мусорных дат парсера)."""
    msk = ZoneInfo("Europe/Moscow")
    times: list[datetime] = []
    for e in events:
        t = e.at
        if t.tzinfo is None:
            t = t.replace(tzinfo=msk)
        t = t.astimezone(msk)
        if t.year < 2000:
            continue
        times.append(t)
    if not times:
        return None, None
    return min(times), max(times)


def _ops_range_label(t0: datetime, t1: datetime, report_day: date) -> str:
    return f"{format_event_time_msk_for_report(t0, report_day)} — {format_event_time_msk_for_report(t1, report_day)}"


def _resolve_report_day_arg() -> str | None:
    # Только ORDER_OPS_DAY: COURSE_REPORT_DAY часто = today для другого отчёта и ломает «вчера» здесь.
    return (os.environ.get("ORDER_OPS_DAY") or "").strip() or None


def build_order_operations_html(
    period_caption: str,
    day_label_msk: str,
    by_waiter: dict[str, list[tuple[OrderKey, list]]],
    staff: dict[str, str],
    *,
    subtitle: str | None,
    report_day: date,
    ops_range_msk: str | None = None,
) -> str:
    n_orders = sum(len(v) for v in by_waiter.values())
    parts: list[str] = [
        f"<b>Заказы официантов · addItemToOrder</b>"
        + (f" · <i>{_h(subtitle)}</i>" if subtitle else "")
        + f" · 📅 <b>{_h(day_label_msk)}</b> {_h(period_caption)} · <b>{n_orders}</b> заказов"
    ]
    if ops_range_msk:
        parts.append(f"<i>Время операций (МСК): {_h(ops_range_msk)}</i>")
    for who in sorted(by_waiter.keys(), key=lambda s: s.casefold()):
        parts.append("")
        parts.append(f"<b>Официант</b> {_h(who)}")
        for oid, evs in sorted(by_waiter[who], key=lambda x: str(x[0])):
            evs = sorted(evs, key=lambda e: e.journal_seq)
            # В отчёте человеку проще видеть привычный orderNum, даже если группировка по составному ключу.
            on = evs[0].order_num if evs else "?"
            parts.append(f"  <b>Заказ {_h(str(on))}</b>")
            for ev in evs:
                t = format_event_time_msk_for_report(ev.at, report_day)
                dish = (ev.dish_raw or "").strip()
                dish_h = _h(dish).replace("\n", "<br/>")
                parts.append(f"  • {_h(t)} — {dish_h}")
    return "\n".join(parts)


def build_empty_export_html(period_caption: str, day_label_msk: str, *, subtitle: str | None) -> str:
    parts = [
        f"<b>Заказы официантов · addItemToOrder</b>"
        + (f" · <i>{_h(subtitle)}</i>" if subtitle else "")
        + f" · 📅 <b>{_h(day_label_msk)}</b> {_h(period_caption)}",
        "",
        "В выгрузке iiko за этот период нет событий <b>addItemToOrder</b> "
        "(или все отсеяны из‑за <code>ORDER_OPS_REQUIRE_WAITER</code>).",
    ]
    return "\n".join(parts)


def build_empty_after_date_filter_html(
    period_caption: str,
    day_label_msk: str,
    report_day: date,
    *,
    subtitle: str | None,
    parsed_min_max_msk: tuple[datetime | None, datetime | None],
) -> str:
    p0, p1 = parsed_min_max_msk
    extra = ""
    if p0 and p1:
        extra = (
            f" В выгрузке время в журнале (МСК): <b>{_h(_ops_range_label(p0, p1, report_day))}</b> — "
            f"ни одна строка не попала в календарный день <b>{report_day:%d.%m.%Y}</b> по МСК."
        )
    parts = [
        f"<b>Заказы официантов · addItemToOrder</b>"
        + (f" · <i>{_h(subtitle)}</i>" if subtitle else "")
        + f" · 📅 <b>{_h(day_label_msk)}</b> {_h(period_caption)}",
        "",
        f"После фильтра <code>ORDER_OPS_FILTER_BY_EVENT_DATE=1</code> не осталось строк.{extra}",
    ]
    return "\n".join(parts)


def _group_orders_by_waiter_name(
    groups: dict[OrderKey, list],
    staff: dict[str, str],
) -> dict[str, list[tuple[OrderKey, list]]]:
    """Имя официанта (из карты или UUID) → список (order_num, события)."""
    out: dict[str, list[tuple[OrderKey, list]]] = {}
    for oid in sorted(groups.keys(), key=lambda k: str(k)):
        evs = groups[oid]
        w_raw = None
        for ev in sorted(evs, key=lambda e: e.journal_seq):
            w_raw = ev.waiter or ev.user
            if (w_raw or "").strip():
                break
        who = resolve_waiter_display(w_raw, staff) or "не указан"
        out.setdefault(who, []).append((oid, evs))
    return out


def main() -> int:
    root = _ROOT
    settings = Settings.load(root)
    day = resolve_report_day(_resolve_report_day_arg())
    staff_json = os.environ.get("COURSE_REPORT_STAFF_JSON", "").strip()
    # По умолчанию только строки журнала с официантом (заказы официанта)
    require_w = env_bool("ORDER_OPS_REQUIRE_WAITER", True)

    sha1 = settings.iiko_password_sha1
    plain = settings.iiko_password
    if not sha1 and not plain:
        print("Нужен IIKO_PASSWORD_SHA1 или IIKO_PASSWORD", file=sys.stderr)
        return 1

    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        print("Нет TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID", file=sys.stderr)
        return 1

    branches = list(settings.iiko_base_urls)
    total_orders = 0
    total_events = 0
    for base_url in branches:
        xml_text, emp_xml = fetch_events_and_employees_xml_for_msk_day(
            base_url,
            settings.iiko_login,
            password_sha1_hex=sha1,
            password_plain=plain,
            day=day,
        )

        parsed = parse_dish_events(
            xml_text,
            settings.event_types,
            require_waiter_attribute=require_w,
        )
        # Отчёт = выгрузка за сутки отчётного дня по МСК (окно from_time/to_time); не пересекаем с календарём по <date>.
        events = list(parsed)
        if env_bool("ORDER_OPS_FILTER_BY_EVENT_DATE", True):
            events = _filter_events_by_msk_day(parsed, day)
            if not events and parsed:
                p0, p1 = _msk_bounds(parsed)
                print(
                    f"Предупреждение: ORDER_OPS_FILTER_BY_EVENT_DATE=1 убрал все события для {day:%d.%m.%Y} МСК.",
                    file=sys.stderr,
                )
                if p0 and p1:
                    print(
                        f"  В выгрузке API: min–max по времени (МСК): {_ops_range_label(p0, p1, day)}",
                        file=sys.stderr,
                    )

        groups = group_by_order(events)

        staff = parse_employees_xml(emp_xml) if emp_xml else {}
        staff.update(load_staff_json_override(Path(staff_json)) if staff_json else {})
        by_waiter = _group_orders_by_waiter_name(groups, staff)

        explicit = (os.environ.get("IIKO_BRANCH_NAME") or os.environ.get("COURSE_REPORT_BRANCH") or "").strip()
        sub_parts = [f"Филиал: {explicit or branch_label_for_report(base_url)}"]
        bh = branch_host_for_report(base_url)
        if bh and bh not in sub_parts[0]:
            sub_parts.append(bh)
        ds = department_ids_summary(events)
        if ds:
            sub_parts.append(f"подразделения: {ds}")
        subtitle = " · ".join(sub_parts)

        from_str = f"{day:%Y-%m-%d}T00:00:00"
        to_str = f"{day + timedelta(days=1):%Y-%m-%d}T00:00:00"
        caption = iiko_window_caption(from_str, to_str)

        msk_now = datetime.now(ZoneInfo("Europe/Moscow")).date()
        if day == msk_now - timedelta(days=1):
            day_label = "вчера (МСК)"
        elif day == msk_now:
            day_label = "сегодня (МСК)"
        else:
            day_label = f"{day:%d.%m.%Y} (МСК)"

        tmin, tmax = _msk_bounds(events)
        ops_range = _ops_range_label(tmin, tmax, day) if (tmin and tmax) else None
        if events:
            body = build_order_operations_html(
                caption,
                day_label,
                by_waiter,
                staff,
                subtitle=subtitle,
                report_day=day,
                ops_range_msk=ops_range,
            )
        elif env_bool("ORDER_OPS_FILTER_BY_EVENT_DATE", True) and parsed:
            body = build_empty_after_date_filter_html(
                caption,
                day_label,
                day,
                subtitle=subtitle,
                parsed_min_max_msk=_msk_bounds(parsed),
            )
        else:
            body = build_empty_export_html(caption, day_label, subtitle=subtitle)

        send_channel_digest(
            settings.telegram_bot_token,
            settings.telegram_chat_id,
            body,
            parse_mode="HTML",
            pause_sec=0.65,
        )

        n_ord = sum(len(v) for v in by_waiter.values())
        print(
            f"Отправлено: {base_url}: день отчёта МСК {day:%d.%m.%Y}, официантов={len(by_waiter)}, заказов={n_ord}, событий={len(events)}"
        )
        total_orders += n_ord
        total_events += len(events)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
