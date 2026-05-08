from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any


def normalize_for_match(name: str) -> str:
    s = (name or "").casefold()
    s = re.sub(r"\s*\([^)]*зал[^)]*\)\s*", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_dish_line_for_index(name: str) -> str:
    """Строка из журнала addItemToOrder: как в split_dishes_lines + убираем «2 x » без «>»."""
    s = html.unescape((name or "").strip())
    s = re.sub(r"^\d+\s*x\s*>\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^\d+\s*x\s*", "", s, flags=re.IGNORECASE)
    return s.strip()


_TYPE_PRIORITY: dict[str, int] = {
    "DISH": 0,
    "PREPARED": 1,
    "GOODS": 2,
    "MODIFIER": 99,
}


def _pick_best_product(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not candidates:
        return None
    active = [p for p in candidates if not p.get("deleted")]
    pool = active or candidates

    def key(p: dict[str, Any]) -> tuple[int, str]:
        t = (p.get("type") or "").upper()
        return (_TYPE_PRIORITY.get(t, 50), p.get("name") or "")

    return min(pool, key=key)


def _lookup_by_id(by_id: dict[str, dict[str, Any]], fid: str) -> dict[str, Any] | None:
    s = str(fid).strip()
    if s in by_id:
        return by_id[s]
    sl = s.lower()
    for k, v in by_id.items():
        if str(k).strip().lower() == sl:
            return v
    return None


def merge_rank_maps(
    auto_ranks: dict[str, int],
    user_ranks: dict[str, int],
) -> dict[str, int]:
    out = dict(auto_ranks)
    out.update({str(k).strip().lower(): int(v) for k, v in user_ranks.items()})
    return out


def folder_candidate_ids(
    products: list[dict[str, Any]],
    groups: list[dict[str, Any]] | None,
) -> set[str]:
    s: set[str] = set()
    if groups:
        for g in groups:
            if g.get("id"):
                s.add(str(g["id"]))
    for p in products:
        if p.get("deleted"):
            continue
        t = (p.get("type") or "").upper()
        if t == "GROUP" and p.get("id"):
            s.add(str(p["id"]))
        if t in ("DISH", "PREPARED", "GOODS"):
            if p.get("parent"):
                s.add(str(p["parent"]))
            if p.get("category"):
                s.add(str(p["category"]))
    return s


def dish_menu_folder_ids(
    products: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
) -> set[str]:
    out: set[str] = set()
    for p in products:
        if p.get("deleted"):
            continue
        if (p.get("type") or "").upper() not in ("DISH", "PREPARED"):
            continue
        for key in ("category", "parent"):
            v = p.get(key)
            if v:
                out.add(str(v).strip())
    queue = list(out)
    seen_walk: set[str] = set()
    while queue:
        uid = queue.pop()
        lk = uid.lower()
        if lk in seen_walk:
            continue
        seen_walk.add(lk)
        e = _lookup_by_id(by_id, uid)
        if not e:
            continue
        par = e.get("parent")
        if not par:
            continue
        ps = str(par).strip()
        if ps.lower() not in {x.lower() for x in out}:
            out.add(ps)
            queue.append(ps)
    return out


def folder_ranks_from_config(
    by_id: dict[str, dict[str, Any]],
    folder_ids: set[str],
    ranks_by_folder_name: dict[str, Any] | None,
    ranks_by_group_id: dict[str, Any] | None,
) -> tuple[dict[str, int], list[tuple[str, str]]]:
    name_to_rank: dict[str, int] = {}
    raw_names = ranks_by_folder_name if isinstance(ranks_by_folder_name, dict) else {}
    for k, v in raw_names.items():
        name_to_rank[str(k).strip().casefold()] = int(v)
    ranks: dict[str, int] = {}
    for fid in folder_ids:
        e = _lookup_by_id(by_id, fid)
        nm = (e.get("name") or "").strip() if e else ""
        ck = nm.casefold()
        if ck in name_to_rank:
            ranks[str(fid).strip().lower()] = name_to_rank[ck]
    raw_uuid = ranks_by_group_id if isinstance(ranks_by_group_id, dict) else {}
    uuid_ranks = {str(k).strip().lower(): int(v) for k, v in raw_uuid.items()}
    merged = merge_rank_maps(ranks, uuid_ranks)
    unmapped: list[tuple[str, str]] = []
    for fid in sorted(folder_ids, key=lambda x: x.lower()):
        lk = str(fid).strip().lower()
        if lk not in merged:
            e = _lookup_by_id(by_id, fid)
            nm = (e.get("name") or "").strip() if e else ""
            unmapped.append((str(fid), nm))
    return merged, unmapped


def group_id_chain_for_product(
    product: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
) -> list[str]:
    out: list[str] = []
    cat = product.get("category")
    if cat:
        out.append(str(cat).strip().lower())
    pid = product.get("parent")
    seen: set[str] = set()
    while pid:
        s = str(pid).strip().lower()
        if s in seen:
            break
        seen.add(s)
        out.append(s)
        parent = _lookup_by_id(by_id, str(pid))
        if not parent:
            break
        pid = parent.get("parent")
    return out


def merge_product_groups(
    by_id: dict[str, dict[str, Any]],
    groups: list[dict[str, Any]] | None,
) -> None:
    if not groups:
        return
    for g in groups:
        gid = g.get("id")
        if gid and str(gid) not in by_id:
            if g.get("parentGroup") is not None and not g.get("parent"):
                g["parent"] = g["parentGroup"]
            by_id[str(gid)] = g


def collect_group_rows(
    products: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
) -> list[tuple[str, str, str]]:
    seen: set[str] = set()
    rows: list[tuple[str, str, str]] = []

    def add_row(gid: str | None, source: str) -> None:
        if not gid:
            return
        s = str(gid).strip().lower()
        if s in seen:
            return
        seen.add(s)
        info = by_id.get(str(gid))
        name = (info.get("name") or "?") if info else "?"
        rows.append((str(gid), name, source))

    for p in products:
        if p.get("deleted"):
            continue
        if (p.get("type") or "").upper() not in ("DISH", "PREPARED", "GOODS"):
            continue
        add_row(str(p.get("category")) if p.get("category") else None, "category")
        add_row(str(p.get("parent")) if p.get("parent") else None, "parent")
    return rows


@dataclass
class IikoNomenclatureContext:
    by_id: dict[str, dict[str, Any]]
    ranks_by_group_id: dict[str, int]
    by_normalized_name: dict[str, list[dict[str, Any]]]
    ignore_unmapped: bool

    @classmethod
    def build(
        cls,
        products: list[dict[str, Any]],
        ranks_by_group_id: dict[str, int],
        ignore_unmapped: bool,
    ) -> IikoNomenclatureContext:
        by_id: dict[str, dict[str, Any]] = {}
        for p in products:
            pid = p.get("id")
            if pid:
                by_id[str(pid)] = p

        by_name: dict[str, list[dict[str, Any]]] = {}
        for p in products:
            n = p.get("name")
            if not n:
                continue
            k = normalize_for_match(str(n))
            by_name.setdefault(k, []).append(p)

        ranks_lower = {str(k).strip().lower(): int(v) for k, v in ranks_by_group_id.items()}

        return cls(
            by_id=by_id,
            ranks_by_group_id=ranks_lower,
            by_normalized_name=by_name,
            ignore_unmapped=ignore_unmapped,
        )

    def merge_groups(self, groups: list[dict[str, Any]] | None) -> None:
        merge_product_groups(self.by_id, groups)

    def _group_id_chain(self, p: dict[str, Any]) -> list[str]:
        return group_id_chain_for_product(p, self.by_id)

    def rank_for_dish(self, dish_normalized: str) -> int | None:
        k = normalize_for_match(dish_normalized)
        cands = self.by_normalized_name.get(k, [])
        p = _pick_best_product(cands)
        if not p:
            return None
        for gid in self._group_id_chain(p):
            gl = str(gid).strip().lower()
            if gl in self.ranks_by_group_id:
                return self.ranks_by_group_id[gl]
        return None
