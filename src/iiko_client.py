"""
Утилиты для работы со справочником блюд (для сборки dish_course_index).

Важно: отчёт по курсам использует iikoServer REST (см. `src/iiko_resto.py`) для получения
журнала операций. В самом журнале `addItemToOrder` нет `productId`, только текст блюда,
поэтому сопоставление делается через заранее собранный индекс `data/dish_course_index.json`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProductsDump:
    products: list[dict[str, Any]]
    groups: list[dict[str, Any]] | None = None


def load_products_dump(path: Path) -> ProductsDump:
    """Читает выгрузку справочника блюд из JSON (data/*).

    Ожидаемый формат:
      { "products": [...], "groups": [...] }
    """
    raw = json.loads(path.read_text(encoding="utf-8"))
    prods = raw.get("products") or []
    groups = raw.get("groups")
    if not isinstance(prods, list):
        raise ValueError("products_dump: expected 'products' as list")
    if groups is not None and not isinstance(groups, list):
        raise ValueError("products_dump: expected 'groups' as list")
    return ProductsDump(products=prods, groups=groups)
