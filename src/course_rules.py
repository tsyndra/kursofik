from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .events_parser import split_dishes_lines
from .iiko_nomenclature import (
    IikoNomenclatureContext,
    dish_menu_folder_ids,
    folder_ranks_from_config,
    merge_product_groups,
    normalize_dish_line_for_index,
    normalize_for_match,
)


def _index_entries_longest_first(dish_index: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(dish_index.items(), key=lambda kv: len(kv[0]), reverse=True)


@dataclass
class CourseResolver:
    rank_labels: dict[int, str]
    ignore_unmapped: bool
    _ignore_contains: tuple[str, ...]
    _ignore_regex: tuple[re.Pattern[str], ...]
    _rules: list[tuple[int, dict[str, Any]]]
    _dish_index: dict[str, int] | None
    """Ключи индекса по убыванию длины — для поиска вхождения ключа в строку журнала."""
    _index_substring: list[tuple[str, int]]
    _iiko: IikoNomenclatureContext | None
    _legacy_fallback: bool

    @classmethod
    def from_yaml(
        cls,
        path: Path,
        products: list[dict[str, Any]] | None = None,
        product_groups: list[dict[str, Any]] | None = None,
        *,
        dish_index_map: dict[str, int] | None = None,
    ) -> CourseResolver:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        rank_labels = {int(k): str(v) for k, v in (data.get("rank_labels") or {}).items()}
        ignore_unmapped = bool(data.get("ignore_unmapped", True))

        ignore_block = data.get("ignore_dishes") or {}
        ignore_contains_raw = ignore_block.get("contains") if isinstance(ignore_block, dict) else None
        ignore_contains = tuple(str(x).casefold() for x in (ignore_contains_raw or []) if str(x).strip())
        ignore_regex_raw = ignore_block.get("regex") if isinstance(ignore_block, dict) else None
        ignore_regex = tuple(re.compile(str(p), re.IGNORECASE) for p in (ignore_regex_raw or []) if str(p).strip())

        rules_raw = data.get("rules") or []
        compiled: list[tuple[int, dict[str, Any]]] = []
        for r in rules_raw:
            rank = int(r["rank"])
            entry: dict[str, Any] = {}
            if r.get("exact"):
                entry["exact"] = [str(x).casefold() for x in r["exact"]]
            if r.get("contains"):
                entry["contains"] = [str(x).casefold() for x in r["contains"]]
            if r.get("regex"):
                entry["regex"] = [re.compile(p, re.IGNORECASE) for p in r["regex"]]
            compiled.append((rank, entry))

        nom = data.get("nomenclature") or {}
        legacy_fallback = bool(nom.get("legacy_fallback", False))
        user_ranks_raw = nom.get("ranks_by_group_id") or {}
        if not isinstance(user_ranks_raw, dict):
            user_ranks_raw = {}
        by_folder_raw = nom.get("ranks_by_folder_name") or {}
        if not isinstance(by_folder_raw, dict):
            by_folder_raw = {}

        iiko_ctx: IikoNomenclatureContext | None = None
        dish_index: dict[str, int] | None = dish_index_map

        if dish_index is not None:
            return cls(
                rank_labels=rank_labels,
                ignore_unmapped=ignore_unmapped,
                _ignore_contains=ignore_contains,
                _ignore_regex=ignore_regex,
                _rules=compiled,
                _dish_index=dish_index,
                _index_substring=_index_entries_longest_first(dish_index),
                _iiko=None,
                _legacy_fallback=legacy_fallback,
            )

        if nom.get("enabled"):
            if not products:
                raise ValueError(
                    "Включена nomenclature, но нет справочника блюд и нет выгрузки продуктов. "
                    "Выполните: python -m src.main build-dish-index "
                    "(или cache-products, затем build-dish-index --from-cache)."
                )
            by_id: dict[str, dict[str, Any]] = {}
            for p in products:
                if p.get("id"):
                    by_id[str(p["id"])] = p
            merge_product_groups(by_id, product_groups)
            folder_ids = dish_menu_folder_ids(products, by_id)
            merged_ranks, _ = folder_ranks_from_config(
                by_id,
                folder_ids,
                by_folder_raw,
                user_ranks_raw,
            )
            iiko_ctx = IikoNomenclatureContext.build(
                products,
                merged_ranks,
                ignore_unmapped,
            )
            iiko_ctx.merge_groups(product_groups)

        return cls(
            rank_labels=rank_labels,
            ignore_unmapped=ignore_unmapped,
            _ignore_contains=ignore_contains,
            _ignore_regex=ignore_regex,
            _rules=compiled,
            _dish_index=None,
            _index_substring=[],
            _iiko=iiko_ctx,
            _legacy_fallback=legacy_fallback,
        )

    def is_ignored(self, dish_normalized: str) -> bool:
        """True если позицию нужно игнорировать целиком (допники, служебные строки и т.п.)."""
        s = (dish_normalized or "").strip()
        if not s:
            return True
        label = s.casefold()
        for sub in self._ignore_contains:
            if sub and sub in label:
                return True
        for rx in self._ignore_regex:
            if rx.search(s):
                return True
        return False

    def _rank_from_dish_index(self, dish_normalized: str) -> int | None:
        if not self._dish_index:
            return None
        base = normalize_dish_line_for_index(dish_normalized)
        k = normalize_for_match(base)
        if k in self._dish_index:
            return self._dish_index[k]
        if ">" in base:
            tail = base.split(">")[-1].strip()
            k2 = normalize_for_match(tail)
            if k2 in self._dish_index:
                return self._dish_index[k2]
        # Строка журнала часто длиннее названия в номенклатуре («Суп Фо Бо, - Шрирача» vs «суп фо бо»).
        min_key = 8
        for key, rank in self._index_substring:
            if len(key) < min_key:
                continue
            if key in k:
                return rank
        return None

    def _rank_from_rules(self, dish_normalized: str) -> int | None:
        label = dish_normalized.casefold()
        for rank, rule in self._rules:
            for ex in rule.get("exact", []):
                if label == ex:
                    return rank
            for sub in rule.get("contains", []):
                if sub in label:
                    return rank
            for rx in rule.get("regex", []):
                if rx.search(dish_normalized):
                    return rank
        return None

    def rank_for_dish(self, dish_normalized: str) -> int | None:
        if self.is_ignored(dish_normalized):
            return None
        if self._dish_index is not None:
            r = self._rank_from_dish_index(dish_normalized)
            if r is not None:
                return r
            if not self._legacy_fallback:
                return None

        if self._iiko is not None:
            r = self._iiko.rank_for_dish(dish_normalized)
            if r is not None:
                return r
            if not self._legacy_fallback:
                return None

        return self._rank_from_rules(dish_normalized)

    def rank_label(self, rank: int) -> str:
        return self.rank_labels.get(rank, str(rank))


@dataclass(frozen=True)
class SequenceStep:
    dish_normalized: str
    dish_raw: str
    rank: int
    at: Any  # datetime
    event_id: str


@dataclass(frozen=True)
class Violation:
    order_num: int
    order_id: str | None
    prev_step: SequenceStep
    curr_step: SequenceStep
    waiter: str | None
    terminal: str | None


def _steps_for_event(ev: Any, resolver: CourseResolver) -> list[SequenceStep]:
    """Смапленные шаги в одной операции (несколько строк в dishes — несколько шагов)."""
    out: list[SequenceStep] = []
    for part in split_dishes_lines(ev.dish_raw):
        rank = resolver.rank_for_dish(part)
        if rank is None:
            if resolver.ignore_unmapped:
                continue
            continue
        out.append(
            SequenceStep(
                dish_normalized=part,
                dish_raw=ev.dish_raw,
                rank=rank,
                at=ev.at,
                event_id=ev.event_id,
            )
        )
    return out


def _waiter_for_event(order_events: list[Any], event_id: str) -> tuple[str | None, str | None]:
    for ev in order_events:
        if ev.event_id == event_id:
            return (ev.waiter or ev.user), ev.terminal
    return None, None


def build_sequence_and_violations(
    order_events: list[Any],
    resolver: CourseResolver,
) -> tuple[list[SequenceStep], list[Violation]]:
    """Порядок вбивки по заказу: операции addItemToOrder в порядке журнала XML (journal_seq), не по <date>.

    В выгрузке iiko время события не всегда совпадает с фактическим порядком вбивки; порядок в файле — источник истины.
    Внутри одной операции — строки dishes сверху вниз.

    Цепочка только из смапленных на курс блюд. Нарушение: следующий ранг меньше предыдущего
    (числовой rank в rank_labels: 0=VIP суп/салат, 1–4 курсы; пример: Курс_2→Курс_1 или Курс_1→VIP).
    """
    if not order_events:
        return [], []

    sorted_evs = sorted(order_events, key=lambda e: e.journal_seq)
    steps: list[SequenceStep] = []
    for ev in sorted_evs:
        steps.extend(_steps_for_event(ev, resolver))

    violations: list[Violation] = []
    prev: SequenceStep | None = None
    for st in steps:
        if prev is not None and st.rank < prev.rank:
            w, term = _waiter_for_event(order_events, st.event_id)
            violations.append(
                Violation(
                    order_num=order_events[0].order_num,
                    order_id=order_events[0].order_id,
                    prev_step=prev,
                    curr_step=st,
                    waiter=w,
                    terminal=term,
                )
            )
        prev = st

    return steps, violations
