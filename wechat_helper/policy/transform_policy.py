# -*- coding: utf-8 -*-
"""变身术：挑哪一格去变。纯逻辑，不含识别。

游戏规则（使用者 2026-09-30）：点棋盘上的英雄，头顶出现「变身术」，点了之后
**随机**变成别的 3 星英雄；**每局 2 次**。打法是：场上有了非主C的 3 星、而主C
还没有 3 星时，就把它变掉——变出来还不是主C就接着用第二次。

与「冲三星」（`battle_policy.MergeRules.main_carry`）读的是**同一个主C**：两条都在
回答「怎么最快拿到 3 星主C」，各配一份的话迟早对不上。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

#: 每局能变几次。游戏规则，不是个人打法，不进配置（与「4 星不可合成」同类）。
MAX_TRANSFORMS_PER_BATTLE = 2

@dataclass(frozen=True)
class HeroDetailSnapshot:
    """英雄详情页上那颗「变身术」按钮。放在纯逻辑层，引擎不必为它拉 OpenCV。"""

    #: 按钮圆心；runner 交给引擎之前已换算回实际客户区。没找到为 ``None``。
    button_point: tuple[int, int] | None
    score: float = 0.0


#: 变身术只管 3 星：规则就是「变成别的 3 星」。
TRANSFORM_STAR = 3


def pick_transform_slot(
    slots: Sequence[tuple[str, int | None] | None], main_carry: str
) -> int | None:
    """返回该变身的格位下标；不该变时返回 ``None``。

    - 没设主C：不变（不知道要变成谁，变了也说不出好坏）；
    - 主C已经有读得出的 3 星（或更高）：不变；
    - 只挑**星级读得出、正好 3 星、不是主C** 的格子。星级读不出的不算——次数只有
      两次，白用一次的代价不小。

    有多格可选时取下标最小的一格：谁先变都一样，而固定的挑法让日志好对。
    """
    if not main_carry:
        return None
    for slot in slots:
        if slot is not None and slot[0] == main_carry and (slot[1] or 0) >= TRANSFORM_STAR:
            return None
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        hero, star = slot
        if star == TRANSFORM_STAR and hero != main_carry:
            return index
    return None
