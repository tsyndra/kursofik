from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .iiko_nomenclature import (
    dish_menu_folder_ids,
    folder_ranks_from_config,
    group_id_chain_for_product,
    merge_product_groups,
    normalize_for_match,
)


def build_by_id(products: list[dict[str, Any]], groups: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for p in products:
        if p.get("id"):
            by_id[str(p["id"])] = p
    merge_product_groups(by_id, groups)
    return by_id


def build_dish_course_index_payload(
    products: list[dict[str, Any]],
    groups: list[dict[str, Any]] | None,
    courses_yaml: Path,
) -> dict[str, Any]:
    data = yaml.safe_load(courses_yaml.read_text(encoding="utf-8")) or {}
    nom = data.get("nomenclature") or {}
    user_ranks = nom.get("ranks_by_group_id") or {}
    if not isinstance(user_ranks, dict):
        user_ranks = {}
    by_folder = nom.get("ranks_by_folder_name") or {}
    if not isinstance(by_folder, dict):
        by_folder = {}

    by_id = build_by_id(products, groups)
    folder_ids = dish_menu_folder_ids(products, by_id)
    merged_ranks, unmapped_folders = folder_ranks_from_config(
        by_id,
        folder_ids,
        by_folder,
        user_ranks,
    )

    by_name: dict[str, int] = {}
    for p in products:
        if p.get("deleted"):
            continue
        t = (p.get("type") or "").upper()
        if t not in ("DISH", "PREPARED"):
            continue
        name = (p.get("name") or "").strip()
        if not name:
            continue
        rank: int | None = None
        for gid in group_id_chain_for_product(p, by_id):
            if gid in merged_ranks:
                rank = merged_ranks[gid]
                break
        if rank is None:
            continue
        key = normalize_for_match(name)
        if key not in by_name:
            by_name[key] = rank

    unmapped_names = sorted({n for _, n in unmapped_folders if n})

    return {
        "version": 1,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "by_normalized_name": by_name,
        "stats": {
            "dishes_in_index": len(by_name),
            "unmapped_folder_count": len(unmapped_folders),
            "folder_nodes_total": len(folder_ids),
        },
        "unmapped_folder_names": unmapped_names,
    }


def save_dish_index(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_dish_index_map(path: Path) -> dict[str, int]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    m = raw.get("by_normalized_name") or {}
    return {str(k): int(v) for k, v in m.items()}


def default_index_path(project_root: Path, courses_yaml: Path) -> Path:
    data = yaml.safe_load(courses_yaml.read_text(encoding="utf-8")) or {}
    nom = data.get("nomenclature") or {}
    rel = nom.get("dish_index_path") or "data/dish_course_index.json"
    p = Path(rel)
    return p if p.is_absolute() else (project_root / p)


def read_dish_index_meta(project_root: Path, courses_yaml: Path) -> dict[str, Any]:
    """Метаданные из dish_course_index.json для отчёта в Telegram."""
    p = default_index_path(project_root, courses_yaml)
    out: dict[str, Any] = {"index_path": str(p), "index_exists": p.is_file()}
    if not p.is_file():
        return out
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        out["index_read_error"] = True
        return out
    st = raw.get("stats") or {}
    out["built_at"] = raw.get("built_at")
    out["dishes_in_index"] = st.get("dishes_in_index")
    out["unmapped_folder_count"] = st.get("unmapped_folder_count")
    out["folder_nodes_total"] = st.get("folder_nodes_total")
    return out
