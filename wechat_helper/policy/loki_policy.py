# -*- coding: utf-8 -*-
"""特殊洛基同星复制；与随机合成、账号变身术分别决策和回看。"""
from __future__ import annotations

from typing import Collection, Sequence

SPECIAL_LOKI = "幻洛基"
Slot = tuple[str, int | None] | None
Pair = tuple[int, int]


def slots_for_loki_merge(slots: Sequence[Slot], main_carry: str, *, copy_enabled: bool = True) -> list[Slot]:
    """无同星主C可复制时，幻洛基按普通洛基参与合成；保留原格号。"""
    carry_stars = {slot[1] for slot in slots if slot is not None and slot[0] == main_carry}
    return [
        slot if slot is None or slot[0] != SPECIAL_LOKI else
        ("洛基", slot[1]) if not copy_enabled or (slot[1] is not None and slot[1] not in carry_stars) else None
        for slot in slots
    ]


def pick_copy_pair(
    slots: Sequence[Slot], main_carry: str, *, excluded_pairs: Collection[Pair] = (), enabled: bool = True,
) -> Pair | None:
    """特殊洛基作为源格，复制同星主C；优先高星，其次按格位稳定排序。"""
    if not enabled or not main_carry or main_carry == SPECIAL_LOKI:
        return None
    candidates = [
        (-source[1], i, j)
        for i, source in enumerate(slots)
        if source is not None and source[0] == SPECIAL_LOKI
        and source[1] is not None and 1 <= source[1] <= 4
        for j, target in enumerate(slots)
        if j < 12 and target == (main_carry, source[1]) and (i, j) not in excluded_pairs
    ]
    if not candidates:
        return None
    _, source, target = min(candidates)
    return source, target


class CopyFeedback:
    """源格连续两帧变成同星目标才确认，最多等待五帧；失败组合有向暂避。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.pending_pair: Pair | None = None
        self._before: tuple[Slot, Slot] | None = None
        self._frames = 0
        self._confirmed = 0
        self._blocked: dict[Pair, tuple[Slot, Slot]] = {}

    @property
    def pending(self) -> bool:
        return self.pending_pair is not None

    def attempt(self, pair: Pair, slots: Sequence[Slot]) -> None:
        self.pending_pair = pair
        self._before = (slots[pair[0]], slots[pair[1]])
        self._frames = self._confirmed = 0

    def observe(self, slots: Sequence[Slot]) -> str | None:
        if self.pending_pair is None:
            return None
        pair, before = self.pending_pair, self._before
        self._frames += 1
        expected = before[1]
        success = (
            expected is not None and expected[1] is not None
            and all(index < len(slots) and slots[index] == expected for index in pair)
        )
        self._confirmed = self._confirmed + 1 if success else 0
        if self._confirmed >= 2:
            self.pending_pair = None
            return "copied"
        if self._frames >= 5:
            self._blocked[pair] = before
            self.pending_pair = None
            return "blocked"
        return None

    def excluded_pairs(self, slots: Sequence[Slot]) -> set[Pair]:
        for pair, before in list(self._blocked.items()):
            if any(
                index < len(slots) and slots[index] is not None and old is not None
                and (slots[index][0] != old[0] or (
                    slots[index][1] is not None and slots[index][1] != old[1]
                ))
                for index, old in zip(pair, before)
            ):
                del self._blocked[pair]
        return set(self._blocked)
