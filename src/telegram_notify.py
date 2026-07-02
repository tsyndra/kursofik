from __future__ import annotations

import html
import re
import time
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .events_parser import split_dishes_lines
from .course_rules import CourseResolver, Violation
from .http_resilient import post_with_retries

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _h(text: str) -> str:
    """Экранирование для Telegram HTML."""
    return html.escape(text, quote=False)


def format_event_time_msk(dt: datetime) -> str:
    msk = ZoneInfo("Europe/Moscow")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(msk).strftime("%d.%m.%Y %H:%M")


def format_event_time_msk_for_report(at: datetime, report_day: date) -> str:
    """Дата в строке = календарный день отчёта; время — из журнала (МСК).

    В iiko в <date> иногда сдвиг относительно выбранного периода; в заголовке отчёта дата
    периода (например 06.04) должна совпадать с датой в строках нарушений.
    """
    msk = ZoneInfo("Europe/Moscow")
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    t = at.astimezone(msk)
    return f"{report_day:%d.%m.%Y} {t:%H:%M}"


def format_iso_utc_as_msk(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return format_event_time_msk(dt) + " МСК"
    except ValueError:
        return iso


def iiko_window_caption(from_time: str, to_time: str) -> str:
    """Human label for typical [from, to) day window from iiko query strings."""
    from datetime import date, timedelta

    f = date.fromisoformat(from_time[:10])
    t = date.fromisoformat(to_time[:10])
    if t - f == timedelta(days=1):
        return f.strftime("%d.%m.%Y")
    return f"{f:%d.%m.%Y} — {t:%d.%m.%Y}"


def poll_window_caption_msk(from_dt: datetime, to_dt: datetime) -> str:
    msk = ZoneInfo("Europe/Moscow")
    a = from_dt.astimezone(msk) if from_dt.tzinfo else from_dt.replace(tzinfo=timezone.utc).astimezone(msk)
    b = to_dt.astimezone(msk) if to_dt.tzinfo else to_dt.replace(tzinfo=timezone.utc).astimezone(msk)
    if a.date() == b.date():
        return f"{a:%d.%m.%Y} {a:%H:%M}—{b:%H:%M} МСК"
    return f"{a:%d.%m %H:%M} — {b:%d.%m %H:%M} МСК"


def resolve_waiter_display(
    raw: str | None,
    staff_id_to_name: dict[str, str] | None,
) -> str | None:
    """Имя официанта для отчёта: UUID → ФИО из staff map; иначе как в журнале.
    UUID без записи в карте — возвращаем сам UUID (в отчёте не бывает пустого официанта)."""
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    if _UUID_RE.match(s):
        if staff_id_to_name:
            name = staff_id_to_name.get(s.lower())
            if name:
                return name
        return s
    return s


def violation_waiter_line(
    v: Violation,
    staff_id_to_name: dict[str, str] | None,
) -> str:
    """Строка официанта для отчёта: всегда непустая (UUID без карты — как в журнале)."""
    w = resolve_waiter_display(v.waiter, staff_id_to_name)
    if w:
        return w
    if v.waiter and str(v.waiter).strip():
        return str(v.waiter).strip()
    return "не указан"


def send_telegram_message(
    token: str,
    chat_id: str,
    text: str,
    parse_mode: str | None = None,
    *,
    max_retries: int = 6,
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, str] = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    delay = 1.0
    for _ in range(max_retries):
        r = post_with_retries(url, json=payload)
        if r.status_code == 429:
            time.sleep(delay)
            delay = min(delay * 1.8, 30.0)
            continue
        if r.status_code >= 400:
            # Telegram часто возвращает детали ошибки в JSON: {"ok":false,"description":"..."}
            body_txt = (r.text or "").strip()
            try:
                body_json = r.json()
            except Exception:
                body_json = None
            raise RuntimeError(
                f"Telegram sendMessage HTTP {r.status_code}. "
                f"parse_mode={parse_mode!r} chat_id={chat_id!r}. "
                f"body_json={body_json!r} body_text={body_txt[:500]!r}"
            )
        body = r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API error: {body}")
        return
    raise RuntimeError("Telegram rate limit (429) after retries")


def chunk_telegram_blocks(blocks: list[str], max_len: int = 3800) -> list[str]:
    """Join blocks with --- without exceeding Telegram message size."""
    sep = "\n---\n"
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for b in blocks:
        piece = b if not cur else sep + b
        if cur_len + len(piece) > max_len and cur:
            chunks.append(sep.join(cur))
            cur = [b]
            cur_len = len(b)
        else:
            cur.append(b)
            cur_len += len(piece)
    if cur:
        chunks.append(sep.join(cur))
    return chunks


def send_telegram_blocks(
    token: str,
    chat_id: str,
    blocks: list[str],
    *,
    pause_sec: float = 0.65,
) -> None:
    for part in chunk_telegram_blocks(blocks):
        send_telegram_message(token, chat_id, part)
        time.sleep(pause_sec)


def format_violation_compact(
    idx: int,
    v: Violation,
    resolver: CourseResolver,
    staff_id_to_name: dict[str, str] | None,
    *,
    rich: bool = False,
    report_day: date | None = None,
) -> str:
    prev_l = resolver.rank_label(v.prev_step.rank)
    curr_l = resolver.rank_label(v.curr_step.rank)
    w = violation_waiter_line(v, staff_id_to_name)
    if report_day is not None:
        t = format_event_time_msk_for_report(v.curr_step.at, report_day)
    else:
        t = format_event_time_msk(v.curr_step.at)
    pd = v.prev_step.dish_normalized
    cd = v.curr_step.dish_normalized
    on = str(v.order_num)
    who = f" · {w}"
    who_h = f" · {_h(w)}"

    if not rich:
        return (
            f"{idx}. Заказ {on}{who}\n"
            f"   {pd} ({prev_l}) → {cd} ({curr_l})\n"
            f"   {t}"
        )

    return (
        f"{idx}. Заказ <b>{_h(on)}</b>{who_h}\n"
        f"{_h(pd)} <i>({_h(prev_l)})</i> → {_h(cd)} <i>({_h(curr_l)})</i> · {_h(t)}"
    )


def compute_period_stats(
    groups: dict[Any, list[Any]],
    resolver: CourseResolver,
) -> dict[str, int]:
    """Сколько заказов/событий и сколько строк dishes получили ранг (как в проверке цепочки)."""
    total_orders = len(groups)
    total_events = sum(len(evs) for evs in groups.values())
    total_lines = 0
    mapped_lines = 0
    mapped_events = 0
    orders_with_mapped = 0
    orders_with_chain_ge_2 = 0
    for evs in groups.values():
        mapped_in_order = 0
        evs_with_any = 0
        for ev in evs:
            parts = split_dishes_lines(ev.dish_raw)
            ev_mapped = False
            for part in parts:
                if resolver.is_ignored(part):
                    continue
                total_lines += 1
                if resolver.rank_for_dish(part) is not None:
                    mapped_lines += 1
                    mapped_in_order += 1
                    ev_mapped = True
            if ev_mapped:
                evs_with_any += 1
        mapped_events += evs_with_any
        if mapped_in_order > 0:
            orders_with_mapped += 1
        if mapped_in_order >= 2:
            orders_with_chain_ge_2 += 1
    return {
        "total_orders": total_orders,
        "total_events": total_events,
        "total_lines": total_lines,
        "mapped_lines": mapped_lines,
        "mapped_events": mapped_events,
        "orders_with_mapped": orders_with_mapped,
        "orders_with_chain_ge_2": orders_with_chain_ge_2,
        "unmapped_events": total_events - mapped_events,
        "unmapped_lines": total_lines - mapped_lines,
    }


def build_analytics_report(
    period_caption: str,
    stats: dict[str, int],
    violations_count: int,
    index_meta: dict[str, Any],
    *,
    subtitle: str | None = None,
    rich: bool = False,
    unmapped_top: list[tuple[str, int]] | None = None,
) -> str:
    """Второе сообщение в канал: цифры по журналу + состояние справочника блюд."""
    if not rich:
        lines: list[str] = [
            "Курсы — отчёт по проверке",
            f"Период: {period_caption}",
        ]
        if subtitle:
            lines.append(subtitle)
        lines.append("────────────")
        lines.append(f"Заказов с событиями: {stats['total_orders']}")
        lines.append(f"Событий addItemToOrder: {stats['total_events']}")
        lines.append(
            f"Строк в dishes (позиций): {stats['total_lines']}, с рангом курса: {stats['mapped_lines']}"
        )
        lines.append(f"Заказов с ≥2 смапленными позициями (можно ловить нарушения): {stats['orders_with_chain_ge_2']}")
        lines.append(f"Событий с ≥1 смапленной строкой: {stats['mapped_events']}")
        lines.append(f"Строк без ранга: {stats['unmapped_lines']}")
        if unmapped_top:
            lines.append("Топ несопоставленных:")
            for i, (name, cnt) in enumerate(unmapped_top[:10], start=1):
                lines.append(f"  {i}. {name} — {cnt}")
        lines.append(f"Заказов с ≥1 смапленной позицией: {stats['orders_with_mapped']}")
        lines.append(f"Нарушений порядка курсов: {violations_count}")
        lines.append("────────────")
        lines.append("Справочник блюд:")
        if not index_meta.get("index_exists"):
            lines.append(f"  нет файла индекса ({index_meta.get('index_path', '?')})")
        elif index_meta.get("index_read_error"):
            lines.append("  не удалось прочитать индекс")
        else:
            bits: list[str] = []
            msk_b = format_iso_utc_as_msk(index_meta.get("built_at"))
            if msk_b:
                bits.append(f"обновлён {msk_b}")
            if index_meta.get("dishes_in_index") is not None:
                bits.append(f"{index_meta['dishes_in_index']} блюд в базе курсов")
            lines.append("  " + ("; ".join(bits) if bits else "ок"))
        return "\n".join(lines)

    sub = f" · <i>{_h(subtitle)}</i>" if subtitle else ""
    line1 = (
        f"<b>Сводка журнала</b>{sub} · 📅 {_h(period_caption)} · "
        f"нарушений: <b>{violations_count}</b>"
    )
    line2 = (
        f"Заказов {stats['total_orders']}, addItem {stats['total_events']}, "
        f"строк dishes {stats['total_lines']}, с рангом {stats['mapped_lines']}, "
        f"заказов цепочка ≥2: {stats['orders_with_chain_ge_2']}"
    )
    lines_h = [line1, line2]
    if unmapped_top:
        parts3 = ["Не распознано блюд (топ):"]
        for name, cnt in unmapped_top[:5]:
            parts3.append(f"• {_h(name)} — <b>{cnt}</b>")
        # Telegram HTML: используем переносы строк, без <br/>, чтобы не ловить ошибки парсинга entities.
        lines_h.append("\n".join(parts3))
    if not index_meta.get("index_exists"):
        lines_h.append(f"Индекс: нет файла ({_h(str(index_meta.get('index_path', '?')))})")
    elif index_meta.get("index_read_error"):
        lines_h.append("Индекс: ошибка чтения")
    else:
        bits2: list[str] = []
        msk_b2 = format_iso_utc_as_msk(index_meta.get("built_at"))
        if msk_b2:
            bits2.append(_h(msk_b2))
        if index_meta.get("dishes_in_index") is not None:
            bits2.append(f"{index_meta['dishes_in_index']} блюд")
        lines_h.append("Индекс: " + ", ".join(bits2) if bits2 else "Индекс: ок")
    return "\n".join(lines_h)


def build_index_snapshot_report(index_meta: dict[str, Any], *, rich: bool = False) -> str:
    """Коротко: только метаданные индекса (для --index-only)."""
    if not rich:
        lines = ["Справочник блюд (служебно)"]
        if not index_meta.get("index_exists"):
            lines.append(f"Нет файла: {index_meta.get('index_path', '?')}")
            return "\n".join(lines)
        if index_meta.get("index_read_error"):
            lines.append("Ошибка чтения индекса")
            return "\n".join(lines)
        msk_b = format_iso_utc_as_msk(index_meta.get("built_at"))
        if msk_b:
            lines.append(f"Обновлён: {msk_b}")
        if index_meta.get("dishes_in_index") is not None:
            lines.append(f"Блюд с известным курсом: {index_meta['dishes_in_index']}")
        return "\n".join(lines)

    if not index_meta.get("index_exists"):
        return f"<b>Справочник</b> · нет файла · {_h(str(index_meta.get('index_path', '?')))}"
    if index_meta.get("index_read_error"):
        return "<b>Справочник</b> · ошибка чтения"
    msk_b = format_iso_utc_as_msk(index_meta.get("built_at"))
    n = index_meta.get("dishes_in_index")
    parts = ["<b>Справочник</b>"]
    if msk_b:
        parts.append(_h(msk_b))
    if n is not None:
        parts.append(f"{n} блюд")
    return " · ".join(parts)


def build_channel_digest(
    period_caption: str,
    violations: list[Violation],
    resolver: CourseResolver,
    staff: dict[str, str],
    *,
    subtitle: str | None = None,
    poll_window: bool = False,
    headline: str | None = None,
    headline_if_empty: str | None = None,
    rich: bool = False,
    report_day: date | None = None,
) -> str:
    """poll_window: короткие формулировки для онлайн-окна; иначе — полноценный отчёт за период."""
    n = len(violations)
    title_ok = headline or "Заказы с неверным порядком курсов"
    title_empty = headline_if_empty or "Порядок курсов"

    if not rich:
        lines: list[str] = [title_empty if n == 0 else title_ok, f"Период: {period_caption}"]
        if subtitle:
            lines.append(subtitle)
        if n == 0:
            lines.append("Нарушений не найдено.")
            return "\n".join(lines)
        if poll_window:
            lines.append(f"Новых нарушений: {n}")
        else:
            lines.append(f"Нарушений: {n}")
        lines.append("────────────")
        for i, v in enumerate(violations, start=1):
            lines.append(format_violation_compact(i, v, resolver, staff, report_day=report_day))
        return "\n".join(lines)

    t_ok = _h(title_ok)
    t_empty = _h(title_empty)
    sub = f" · <i>{_h(subtitle)}</i>" if subtitle else ""
    if n == 0:
        return (
            f"<b>{t_empty}</b>{sub} · 📅 {_h(period_caption)} · "
            f"<i>нарушений нет</i>"
        )

    cnt = f"новых: <b>{n}</b>" if poll_window else f"<b>{n}</b>"
    header = (
        f"<b>{t_ok}</b>{sub} · 📅 {_h(period_caption)} · {cnt}"
    )
    blocks = [
        format_violation_compact(i, v, resolver, staff, rich=True, report_day=report_day)
        for i, v in enumerate(violations, start=1)
    ]
    return header + "\n" + "\n".join(blocks)


def chunk_telegram_html(text: str, max_len: int = 3800) -> list[str]:
    """Делит длинный HTML, стараясь резать по пустым строкам (между кейсами)."""
    text = text.strip()
    if len(text) <= max_len:
        return [text]
    raw: list[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            raw.append(rest)
            break
        cut = rest.rfind("\n\n", 0, max_len + 1)
        if cut < max_len // 4:
            cut = rest.rfind("\n", 0, max_len + 1)
        if cut < max_len // 4:
            cut = max_len
        raw.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    if len(raw) > 1:
        total = len(raw)
        return [f"{chunk}\n\n<i>({i}/{total})</i>" for i, chunk in enumerate(raw, start=1)]
    return raw


def chunk_plain_message(text: str, max_len: int = 3900) -> list[str]:
    text = text.strip()
    if len(text) <= max_len:
        return [text]
    raw: list[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            raw.append(rest)
            break
        cut = rest.rfind("\n", 0, max_len)
        if cut < max_len // 4:
            cut = max_len
        raw.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    if len(raw) > 1:
        total = len(raw)
        return [f"{chunk}\n\n({i}/{total})" for i, chunk in enumerate(raw, start=1)]
    return raw


def send_channel_digest(
    token: str,
    chat_id: str,
    text: str,
    *,
    pause_sec: float = 0.65,
    parse_mode: str | None = None,
) -> None:
    if parse_mode == "HTML":
        parts = chunk_telegram_html(text)
    else:
        parts = chunk_plain_message(text)
    for i, part in enumerate(parts):
        send_telegram_message(token, chat_id, part, parse_mode=parse_mode)
        if i + 1 < len(parts):
            time.sleep(pause_sec)


def format_violation_message(
    v: Violation,
    resolver: CourseResolver,
    staff_id_to_name: dict[str, str] | None = None,
    *,
    report_day: date | None = None,
) -> str:
    prev_l = resolver.rank_label(v.prev_step.rank)
    curr_l = resolver.rank_label(v.curr_step.rank)
    lines = [
        "Курсы: нарушение порядка вбивки",
        f"Заказ: {v.order_num}",
    ]
    lines.append(f"Официант: {violation_waiter_line(v, staff_id_to_name)}")
    lines.append(
        f"После «{v.prev_step.dish_normalized}» ({prev_l}) "
        f"вбито «{v.curr_step.dish_normalized}» ({curr_l})."
    )
    if report_day is not None:
        t = format_event_time_msk_for_report(v.curr_step.at, report_day)
    else:
        t = format_event_time_msk(v.curr_step.at)
    lines.append(f"Время: {t}")
    return "\n".join(lines)


def notify_violation(
    token: str,
    chat_id: str,
    violation: Violation,
    resolver: CourseResolver,
    staff_id_to_name: dict[str, str] | None = None,
) -> None:
    text = format_violation_message(violation, resolver, staff_id_to_name)
    send_telegram_message(token, chat_id, text)
