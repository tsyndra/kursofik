from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from lxml import etree

_MSK = ZoneInfo("Europe/Moscow")


@dataclass(frozen=True)
class DishEvent:
    event_id: str
    at: datetime
    # Порядок в выгрузке XML среди addItemToOrder; для цепочки блюд важнее, чем <date> (часто расходится).
    journal_seq: int
    event_type: str
    order_num: int
    order_id: str | None
    dish_raw: str
    dish_normalized: str
    waiter: str | None
    user: str | None
    terminal: str | None
    department_id: str | None


@dataclass(frozen=True)
class OrderKey:
    """Ключ заказа для группировки событий.

    Предпочтительно группировать по стабильному `order_id` (если он присутствует в атрибутах события).
    Иначе используем составной ключ, чтобы не склеивать одинаковые `orderNum` из разных точек/терминалов.
    """

    order_id: str | None
    department_id: str | None
    terminal: str | None
    order_num: int | None


def make_order_key(event: DishEvent) -> OrderKey:
    if event.order_id:
        return OrderKey(order_id=event.order_id, department_id=None, terminal=None, order_num=None)
    return OrderKey(
        order_id=None,
        department_id=event.department_id,
        terminal=event.terminal,
        order_num=event.order_num,
    )


_QTY_PREFIX = re.compile(r"^\d+\s*x\s*>\s*", re.IGNORECASE)


def normalize_dish_label(raw: str) -> str:
    s = html.unescape((raw or "").strip())
    s = _QTY_PREFIX.sub("", s)
    return s.strip()


def split_dishes_lines(raw: str) -> list[str]:
    """Несколько строк в одном атрибуте dishes — отдельные позиции в порядке ввода."""
    parts = [normalize_dish_label(line) for line in (raw or "").splitlines() if line.strip()]
    if parts:
        return parts
    if (raw or "").strip():
        return [normalize_dish_label(raw)]
    return []


def _parse_order_num(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value.strip()))
    except ValueError:
        return None


def _attr_map(event_el: etree._Element) -> dict[str, str]:
    out: dict[str, str] = {}
    for attr in event_el.findall("attribute"):
        name_el = attr.find("name")
        val_el = attr.find("value")
        if name_el is not None and name_el.text and val_el is not None:
            out[name_el.text.strip()] = (val_el.text or "").strip()
    return out


def _parse_date(text: str | None) -> datetime:
    if not text:
        return datetime.min.replace(tzinfo=timezone.utc)
    text = text.strip()
    # e.g. 2026-04-06T10:19:27.373+03:00
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    # Без смещения в журнале часто локальное время сервера/МСК, не UTC.
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_MSK)
    return dt


def parse_dish_events(
    xml_text: str,
    event_types: Iterable[str],
    *,
    require_waiter_attribute: bool = False,
) -> list[DishEvent]:
    types_set = frozenset(event_types)
    root = etree.fromstring(
        xml_text.encode("utf-8"),
        parser=etree.XMLParser(resolve_entities=False, huge_tree=True),
    )
    if root.tag != "eventsList":
        raise ValueError(f"Expected eventsList root, got {root.tag!r}")

    events: list[DishEvent] = []
    journal_seq = 0
    for ev in root.findall("event"):
        etype = (ev.findtext("type") or "").strip()
        if etype not in types_set:
            continue
        am = _attr_map(ev)
        dishes = am.get("dishes")
        if not dishes:
            continue
        # Без непустого атрибута waiter событие не берём — в отчёте только заказы с официантом.
        if require_waiter_attribute and not (am.get("waiter") or "").strip():
            continue
        order_num = _parse_order_num(am.get("orderNum"))
        if order_num is None:
            continue
        eid = (ev.findtext("id") or "").strip() or "unknown"
        date_s = ev.findtext("date")
        dept_el = ev.find("departmentId")
        department_id = dept_el.text.strip() if dept_el is not None and dept_el.text else None
        norm = normalize_dish_label(dishes)
        events.append(
            DishEvent(
                event_id=eid,
                at=_parse_date(date_s),
                journal_seq=journal_seq,
                event_type=etype,
                order_num=order_num,
                order_id=am.get("orderId") or None,
                dish_raw=dishes,
                dish_normalized=norm,
                waiter=am.get("waiter") or None,
                user=am.get("user") or None,
                terminal=am.get("terminal") or None,
                department_id=department_id,
            )
        )
        journal_seq += 1
    events.sort(key=lambda e: (e.order_num, e.journal_seq))
    return events


def group_by_order(events: list[DishEvent]) -> dict[OrderKey, list[DishEvent]]:
    g: dict[OrderKey, list[DishEvent]] = {}
    for e in events:
        g.setdefault(make_order_key(e), []).append(e)
    for lst in g.values():
        lst.sort(key=lambda x: x.journal_seq)
    return g
