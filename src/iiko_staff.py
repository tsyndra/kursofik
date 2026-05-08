"""Разбор выгрузки сотрудников iikoServer (GET /api/employees → XML)."""
from __future__ import annotations

import json
from pathlib import Path

from lxml import etree


def _local_tag(el: etree._Element) -> str:
    t = el.tag or ""
    return t.split("}")[-1]


def _child_text(el: etree._Element, *names: str) -> str | None:
    want = {n.casefold() for n in names}
    for ch in el:
        if _local_tag(ch).casefold() in want:
            s = (ch.text or "").strip()
            if s:
                return s
    return None


def parse_employees_xml(xml_text: str) -> dict[str, str]:
    """UUID (lower) → отображаемое имя. Пустой словарь при невалидном XML."""
    if not (xml_text or "").strip():
        return {}
    try:
        root = etree.fromstring(
            xml_text.encode("utf-8"),
            parser=etree.XMLParser(resolve_entities=False, huge_tree=True),
        )
    except etree.XMLSyntaxError:
        return {}

    out: dict[str, str] = {}
    for el in root.iter():
        if _local_tag(el).casefold() != "employee":
            continue
        uid = (el.get("id") or "").strip() or _child_text(el, "id")
        if not uid:
            continue
        name = (
            _child_text(el, "name", "displayName", "fullName")
            or _name_from_parts(el)
            or ""
        ).strip()
        if name:
            out[uid.strip().lower()] = name
    return out


def _name_from_parts(el: etree._Element) -> str:
    fn = _child_text(el, "firstName", "first_name", "nameFirst") or ""
    ln = _child_text(el, "lastName", "last_name", "nameLast") or ""
    mn = _child_text(el, "middleName", "middle_name") or ""
    parts = [p for p in (fn, mn, ln) if p]
    return " ".join(parts) if parts else ""


def load_staff_json_override(path: Path) -> dict[str, str]:
    """JSON-объект uuid → имя; ключи приводятся к lower."""
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        kk = k.strip().lower()
        vv = v.strip()
        if kk and vv:
            out[kk] = vv
    return out
