"""Клиент iikoServer REST: авторизация и журнал событий (XML eventsList)."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from .http_resilient import get_with_retries

MSK = ZoneInfo("Europe/Moscow")


def auth_key(
    base_url: str,
    login: str,
    *,
    password_sha1_hex: str | None = None,
    password_plain: str | None = None,
    client: httpx.Client | None = None,
    timeout: float = 60.0,
) -> str:
    """GET /api/auth → токен (plain text UUID). Пароль — SHA1 hex или открытый (будет захеширован)."""
    import hashlib

    base = base_url.rstrip("/")
    if password_sha1_hex:
        pw = password_sha1_hex.strip().lower()
    elif password_plain:
        pw = hashlib.sha1(password_plain.encode("utf-8")).hexdigest()
    else:
        raise ValueError("password_sha1_hex or password_plain required")

    if client is not None:
        r = client.get(f"{base}/api/auth", params={"login": login, "pass": pw}, timeout=timeout)
    else:
        r = get_with_retries(f"{base}/api/auth", params={"login": login, "pass": pw}, timeout=timeout)
    r.raise_for_status()
    key = (r.text or "").strip()
    if not key:
        raise RuntimeError("iiko auth: empty response")
    return key


def logout(base_url: str, key: str, *, client: httpx.Client | None = None, timeout: float = 30.0) -> None:
    """GET /api/logout?key= — освободить слот лицензии."""
    base = base_url.rstrip("/")
    if client is not None:
        client.get(f"{base}/api/logout", params={"key": key}, timeout=timeout)
    else:
        get_with_retries(f"{base}/api/logout", params={"key": key}, timeout=timeout)


def fetch_events_xml(
    base_url: str,
    key: str,
    from_time: str,
    to_time: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 300.0,
) -> str:
    """GET /api/events?key=&from_time=&to_time= → XML eventsList."""
    base = base_url.rstrip("/")
    params = {"key": key, "from_time": from_time, "to_time": to_time}
    if client is not None:
        r = client.get(f"{base}/api/events", params=params, timeout=timeout)
    else:
        r = get_with_retries(f"{base}/api/events", params=params, timeout=timeout)
    r.raise_for_status()
    return r.text


def fetch_employees_xml(
    base_url: str,
    key: str,
    *,
    client: httpx.Client | None = None,
    timeout: float = 120.0,
) -> str:
    """GET /api/employees?key= → XML со списком сотрудников (типичный iikoServer REST)."""
    base = base_url.rstrip("/")
    params = {"key": key}
    if client is not None:
        r = client.get(f"{base}/api/employees", params=params, timeout=timeout)
    else:
        r = get_with_retries(f"{base}/api/employees", params=params, timeout=timeout)
    r.raise_for_status()
    return r.text


def msk_calendar_day_window(day: datetime.date) -> tuple[datetime, datetime]:
    """[start, end) для календарного дня в МСК (aware)."""
    start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=MSK)
    end = start + timedelta(days=1)
    return start, end


def format_iiko_time(dt: datetime) -> str:
    """Строка времени для запроса к iiko (локальное время МСК, без смещения)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=MSK)
    m = dt.astimezone(MSK)
    return m.strftime("%Y-%m-%dT%H:%M:%S")


def _from_to_for_msk_day(day: datetime.date) -> tuple[str, str]:
    """Параметры from_time/to_time для календарного дня day по МСК.

    IIKO_EVENTS_WINDOW (если не задан — см. IIKO_EVENTS_ISO_OFFSET для совместимости):
      - utc_z — границы суток МСК переведены в UTC и переданы с суффиксом Z (рекомендуется, если
        iiko крутится на хосте в UTC: иначе «2026-04-06T00:00:00» без TZ читается как UTC, и в окно
        попадает «чужой» календарный день по МСК).
      - msk_naive — как раньше: локальное время без смещения (подходит, если часовой пояс сервера = МСК).
      - msk_iso — ISO8601 с +03:00 (в URL httpx кодирует «+» безопасно).

    Устаревшее: IIKO_EVENTS_ISO_OFFSET=1 включает msk_iso, если IIKO_EVENTS_WINDOW пустой.
    """
    start, end = msk_calendar_day_window(day)
    mode = (os.environ.get("IIKO_EVENTS_WINDOW") or "").strip().lower()
    if not mode:
        if os.environ.get("IIKO_EVENTS_ISO_OFFSET", "").strip().lower() in ("1", "true", "yes", "on"):
            mode = "msk_iso"
        else:
            mode = "utc_z"
    if mode == "msk_naive":
        return format_iiko_time(start), format_iiko_time(end)
    if mode == "msk_iso":
        return start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")
    if mode in ("utc", "utc_z"):
        su = start.astimezone(timezone.utc)
        eu = end.astimezone(timezone.utc)
        return (
            su.strftime("%Y-%m-%dT%H:%M:%SZ"),
            eu.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    raise ValueError(
        f"Unknown IIKO_EVENTS_WINDOW={mode!r}; use utc_z, msk_naive, or msk_iso"
    )


def msk_day_api_window_strings(day: datetime.date) -> tuple[str, str]:
    """Те же from_time/to_time, что уйдут в GET /api/events (см. IIKO_EVENTS_WINDOW)."""
    return _from_to_for_msk_day(day)


def fetch_events_xml_for_msk_day(
    base_url: str,
    login: str,
    *,
    password_sha1_hex: str | None = None,
    password_plain: str | None = None,
    day: datetime.date,
    timeout: float = 300.0,
) -> str:
    """Авторизация → выгрузка событий за календарный день по МСК → logout."""
    from_s, to_s = _from_to_for_msk_day(day)
    # client=None — каждый запрос через http_resilient (повторы при временном DNS / обрыве)
    key = auth_key(
        base_url,
        login,
        password_sha1_hex=password_sha1_hex,
        password_plain=password_plain,
        client=None,
    )
    try:
        xml = fetch_events_xml(base_url, key, from_s, to_s, client=None, timeout=timeout)
    finally:
        try:
            logout(base_url, key, client=None)
        except OSError:
            pass
    return xml


def fetch_events_and_employees_xml_for_msk_day(
    base_url: str,
    login: str,
    *,
    password_sha1_hex: str | None = None,
    password_plain: str | None = None,
    day: datetime.date,
    events_timeout: float = 300.0,
    employees_timeout: float = 120.0,
) -> tuple[str, str]:
    """Одна сессия: журнал событий за календарный день МСК + выгрузка сотрудников (для ФИО в отчёте)."""
    from_s, to_s = _from_to_for_msk_day(day)
    print(
        f"iiko /api/events: календарный день отчёта {day:%Y-%m-%d} (МСК) → "
        f"from_time={from_s} to_time={to_s}",
        file=sys.stderr,
    )
    key = auth_key(
        base_url,
        login,
        password_sha1_hex=password_sha1_hex,
        password_plain=password_plain,
        client=None,
    )
    try:
        ev_xml = fetch_events_xml(base_url, key, from_s, to_s, client=None, timeout=events_timeout)
        emp_xml = ""
        try:
            emp_xml = fetch_employees_xml(base_url, key, client=None, timeout=employees_timeout)
        except httpx.HTTPStatusError:
            pass
        return ev_xml, emp_xml
    finally:
        try:
            logout(base_url, key, client=None)
        except OSError:
            pass


def fetch_employees_xml_only(
    base_url: str,
    login: str,
    *,
    password_sha1_hex: str | None = None,
    password_plain: str | None = None,
    timeout: float = 120.0,
) -> str:
    """Отдельная сессия: только /api/employees (например, при отчёте из COURSE_REPORT_XML)."""
    key = auth_key(
        base_url,
        login,
        password_sha1_hex=password_sha1_hex,
        password_plain=password_plain,
        client=None,
    )
    try:
        try:
            return fetch_employees_xml(base_url, key, client=None, timeout=timeout)
        except httpx.HTTPStatusError:
            return ""
    finally:
        try:
            logout(base_url, key, client=None)
        except OSError:
            pass


def resolve_report_day(arg: str | None) -> datetime.date:
    """yesterday | today | YYYY-MM-DD (календарь МСК)."""
    now = datetime.now(MSK).date()
    if not arg or arg.strip().lower() in ("", "yesterday", "вчера"):
        return now - timedelta(days=1)
    if arg.strip().lower() in ("today", "сегодня"):
        return now
    return datetime.strptime(arg.strip()[:10], "%Y-%m-%d").date()
