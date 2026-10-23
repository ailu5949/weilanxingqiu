# -*- coding: utf-8 -*-
"""合成后的棋盘回看；只处理格位与识别结果，不执行鼠标动作。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

Slot = tuple[str, int | None] | None
Pair = tuple[int, int]
MERGE_CONFIRM_FRAMES = 3
MERGE_MAX_WAIT_FRAMES = 5


def _changed(before: Slot, after: Slot) -> bool:
    """缺失读数不是变化；读到新身份、新星级或补齐未知星级才是新证据。"""
    return before is not None and after is not None and (
        before[0] != after[0] or (after[1] is not None and before[1] != after[1])
    )


@dataclass
class _Attempt:
    pair: Pair
    before: tuple[Slot, Slot]
    frames: int = 0
    empty_frames: int = 0
    unchanged_frames: int = 0


class MergeFeedback:
    """实际拖动后等待画面；失败组合只在其内容有新证据、或新局开始时解禁。"""

    def __init__(self) -> None:
        self._attempt: _Attempt | None = None
        self._blocked: dict[Pair, tuple[Slot, Slot]] = {}
        self._blocked_empty_frames: dict[Pair, int] = {}

    @property
    def pending(self) -> bool:
        return self._attempt is not None

    @property
    def pending_pair(self) -> Pair | None:
        return self._attempt.pair if self._attempt else None

    def attempt(self, pair: Pair, slots: Sequence[Slot]) -> None:
        self._attempt = _Attempt(pair, (slots[pair[0]], slots[pair[1]]))

    def observe(self, slots: Sequence[Slot], states: Sequence[str]) -> str | None:
        for pair in list(self._blocked):
            empty = any(index < len(states) and states[index] == "empty" for index in pair)
            count = self._blocked_empty_frames.get(pair, 0) + 1 if empty else 0
            self._blocked_empty_frames[pair] = count
            if count >= 2:
                del self._blocked[pair]
                self._blocked_empty_frames.pop(pair, None)
        attempt = self._attempt
        if attempt is None:
            return None
        attempt.frames += 1
        source, target = attempt.pair
        # 不能把 LOCKED 或身份未知当成空格，动画闪一下也不算成功。
        attempt.empty_frames = attempt.empty_frames + 1 if states[source] == "empty" else 0
        if attempt.empty_frames >= 2:
            self._attempt = None
            return "merged"
        current = (slots[source], slots[target])
        unchanged = all(
            states[index] == "occupied" and old is not None and now is not None
            and old[0] == now[0] and not _changed(old, now)
            for index, old, now in zip(attempt.pair, attempt.before, current)
        )
        attempt.unchanged_frames = attempt.unchanged_frames + 1 if unchanged else 0
        if attempt.unchanged_frames < MERGE_CONFIRM_FRAMES and attempt.frames < MERGE_MAX_WAIT_FRAMES:
            return None
        pair = tuple(sorted(attempt.pair))
        before = attempt.before if pair == attempt.pair else attempt.before[::-1]
        self._blocked[pair] = before
        self._attempt = None
        return "blocked"

    def excluded_pairs(self, slots: Sequence[Slot]) -> set[Pair]:
        for pair, before in list(self._blocked.items()):
            if any(_changed(old, slots[index]) for old, index in zip(before, pair)):
                del self._blocked[pair]
                self._blocked_empty_frames.pop(pair, None)
        return set(self._blocked)

    def reset(self) -> None:
        self._attempt = None
        self._blocked.clear()
        self._blocked_empty_frames.clear()
