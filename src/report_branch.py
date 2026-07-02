"""Подпись филиала / точки для Telegram-отчёта."""
from __future__ import annotations

import os
from urllib.parse import urlparse

from .events_parser import DishEvent


def branch_label_for_report(base_url: str) -> str:
    """IIKO_BRANCH_NAME / COURSE_REPORT_BRANCH или короткое имя из хоста (*.iiko.it)."""
    explicit = (os.environ.get("IIKO_BRANCH_NAME") or os.environ.get("COURSE_REPORT_BRANCH") or "").strip()
    if explicit:
        return explicit
    host = (urlparse(base_url).hostname or "").strip()
    if not host:
        return base_url.rstrip("/")
    if host.endswith(".iiko.it"):
        stem = host[: -len(".iiko.it")].strip(".")
        return stem or host
    return host


def branch_host_for_report(base_url: str) -> str:
    return (urlparse(base_url).hostname or "").strip() or base_url


def department_ids_summary(events: list[DishEvent]) -> str | None:
    # Служебная информация; для отчёта по курсам не нужна.
    return None


def build_report_subtitle(base_url: str, events: list[DishEvent]) -> str:
    """Строка для Telegram: филиал, хост, номера подразделений из журнала."""
    parts: list[str] = []
    label = branch_label_for_report(base_url)
    host = branch_host_for_report(base_url)
    parts.append(f"Филиал: {label}")
    if host and host != label:
        parts.append(host)
    ds = department_ids_summary(events)
    if ds:
        parts.append(ds)
    return " · ".join(parts)
