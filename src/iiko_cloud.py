"""
Заглушка iikoCloud.

В этом проекте отчёты берут события из iikoServer (on‑prem) через `src/iiko_resto.py`.
Модуль оставлен, чтобы импорт `src.iiko_cloud` не ломал окружение, даже если старый
код/инструкции где‑то его упоминают.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IikoCloudConfig:
    api_login: str
    base_url: str = "https://api-ru.iiko.services/api/1"


class IikoCloudClient:
    def __init__(self, _config: IikoCloudConfig):
        raise RuntimeError(
            "iikoCloud не используется в этом проекте. "
            "Используйте iikoServer REST (см. src/iiko_resto.py)."
        )

    def organizations(self) -> list[dict[str, Any]]:  # pragma: no cover
        raise NotImplementedError

    def nomenclature(self, organization_id: str) -> dict[str, Any]:  # pragma: no cover
        raise NotImplementedError
