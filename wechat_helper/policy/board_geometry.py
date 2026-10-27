# -*- coding: utf-8 -*-
"""棋盘格位的几何：谁与谁相邻。纯逻辑，不含识别。

「相连」用在逐英雄的 `需要相连` 开关上（使用者 2026-10-08，雷神的电弧只在相连时才有）：
**上下左右相邻**才算相连（斜向不算）。行列坐标与 `board_detector.CANDIDATE_SLOTS` 同一份
（有测试逐项核对）——这里抄一份是因为策略层不该 import 识别层（那会把 OpenCV 拖进来）。
镜像（队员的右侧棋盘）只改屏幕上的横坐标，格位下标与相邻关系不变，所以不用管朝向。
"""
from __future__ import annotations

from typing import Collection, Sequence

#: (行, 列)，下标即格位号。与 `board_detector.CANDIDATE_SLOTS` 逐项相同。
POSITIONS = (
    (0, 0),
    (1, 0), (1, 1),
    (2, 0), (2, 1),
    (3, 0), (3, 1), (3, 2),
    (4, 0), (4, 1), (4, 2),
    (5, 1),
)

_INDEX_AT = {position: index for index, position in enumerate(POSITIONS)}


def neighbours(index: int) -> tuple[int, ...]:
    """与第 `index` 格上下左右相邻的格位下标。"""
    row, column = POSITIONS[index]
    found = (
        _INDEX_AT.get((row + dr, column + dc))
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
    )
    return tuple(i for i in found if i is not None)


def connected_indexes(
    slots: Sequence[tuple[str, int | None] | None], hero: str
) -> frozenset[int]:
    """场上**相连**的该英雄的格位：旁边（上下左右）至少还有一个同英雄。

    不看星级——星级读不出的格子（`(英雄, None)`）同样算在场、同样能连着别人。
    """
    mine = {i for i, slot in enumerate(slots) if slot is not None and slot[0] == hero}
    return frozenset(i for i in mine if any(n in mine for n in neighbours(i)))


def largest_group(indexes: Collection[int]) -> int:
    """这些格位里最大的一块上下左右连着的有几格（空集为 0）。

    合成雷神时拿它比「拿掉这一对之后最长的一串还剩多长」：动链条末端的只短一格，
    动中间的会把一串断成两截（使用者 2026-10-28）。
    """
    left = set(indexes)
    best = 0
    while left:
        stack = [left.pop()]
        size = 0
        while stack:
            index = stack.pop()
            size += 1
            for n in neighbours(index):
                if n in left:
                    left.remove(n)
                    stack.append(n)
        best = max(best, size)
    return best
