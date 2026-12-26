# -*- coding: utf-8 -*-
"""变身术：挑哪一格去变。纯逻辑，不含识别。

游戏规则（使用者 2026-09-30）：点棋盘上的英雄，头顶出现「变身术」，点了之后
**随机**变成别的同星英雄；每局次数与可变星级按账号设置。打法是：场上有符合
设置星级的非主C，就优先把它变掉——变出来还不是主C就接着用剩余次数。

与「冲三星」（`battle_policy.MergeRules.main_carry`）读的是**同一个主C**：两条都在
使用同一个英雄目标，各配一份的话迟早对不上。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Sequence

from wechat_helper.policy.board_geometry import connected_indexes
from wechat_helper.policy.loki_policy import SPECIAL_LOKI

#: 每局能变几次。游戏规则，不是个人打法，不进配置（与「4 星不可合成」同类）。
MAX_TRANSFORMS_PER_BATTLE = 2

@dataclass(frozen=True)
class HeroDetailSnapshot:
    """英雄详情页上那颗「变身术」按钮。放在纯逻辑层，引擎不必为它拉 OpenCV。"""

    #: 按钮圆心；runner 交给引擎之前已换算回实际客户区。没找到为 ``None``。
    button_point: tuple[int, int] | None
    score: float = 0.0
    #: 面板左上角立绘认出来是谁；认不出为 ``None``。
    hero: str | None = None
    #: 有立绘素材、因而「认得出」的英雄。
    known: frozenset[str] = frozenset()


def panel_disagrees(detail: HeroDetailSnapshot | None, planned: str) -> bool:
    """详情面板是不是**别人**的（使用者 2026-12-27：主C被变掉不能接受）。

    立绘认出是另一个英雄，或打算变的那个本该认得出却认不出（多半是主C，没有它的
    立绘），都算对不上。那个英雄没有立绘素材时不拦。
    """
    if detail is None or not planned:
        return False
    if detail.hero is not None:
        return detail.hero != planned
    return planned in detail.known


@dataclass(frozen=True)
class TransformSettings:
    """用户设置「变身术」一节（使用者 2026-10-04）。

    **变身术是账号能力，因人而异**：有的玩家没有，有的每局只能变 1 次；能变的星级也
    不同（1 星及以下 / 2 星及以下 / 3 星及以下 / 4 星以下都能变）。变身是**同星级**
    随机换成别的英雄。默认值就是加这几项之前的行为：启用、每局 2 次、3 星到 3 星。
    """

    enabled: bool = True
    #: 每局最多用几次。0~`MAX_TRANSFORMS_PER_BATTLE`（游戏上限）。
    per_battle: int = MAX_TRANSFORMS_PER_BATTLE
    #: 这个账号最高能变几星（1~4）。
    max_star: int = 3
    #: 从几星开始才去变（1~`max_star`）：防开局场上全是 1 星时把次数一口气用掉。
    min_star: int = 3

    @property
    def active(self) -> bool:
        return self.enabled and self.per_battle > 0


def maybe_pair_keys(slots) -> frozenset[tuple[str, int]]:
    """同英雄在场有星级读不出的格时，那个英雄已读出的星级先不拿去变身。

    读不出的那一格可能正是同星的另一半（星级识别常被动画压下去）；这时把读得出的
    那一只变掉，就等于拆了一对本该合成的（使用者 2026-12-21：两个 3 星妲己该先合
    成 4 星，不是先变身）。下一帧星级读出来了，要么成对被留着合成，要么放行变身。
    """
    unknown = {s[0] for s in slots if s is not None and s[1] is None}
    return frozenset(
        (s[0], s[1]) for s in slots if s is not None and s[1] is not None and s[0] in unknown
    )


def pick_transform_slot(
    slots: Sequence[tuple[str, int | None] | None],
    main_carry: str,
    *,
    min_star: int = 3,
    max_star: int = 3,
    priority: Sequence[str] = (),
    need_connected: Collection[str] = (),
    eligible_indexes: Collection[int] | None = None,
    reserved: Collection[tuple[str, int]] = (),
) -> int | None:
    """返回该变身的格位下标；不该变时返回 ``None``。

    规则（使用者 2026-10-19）：在「`min_star` ≤ 星级 ≤ `max_star`、不是主C、星级
    读得出」的格子里，挑星级最高的那一格；主C当前星级不限制变身。

    - 没设主C：不变（不知道要变成谁，变了也说不出好坏）；
    - 星级读不出的不算——次数只有一两次，白用一次的代价不小；
    - **星级相同时按合成优先级从后往前挑**（使用者 2026-10-05）：排得越靠前的越要保留
      （如天使，辅助，除主C外最该留着），排得越靠后的越先拿去变；不在优先级里的最先变。
      还并列就取下标最小的一格，固定的挑法让日志好对。

    `need_connected`：开着「需要相连」的英雄名（使用者 2026-10-08，雷神）。**它们里已经
    相连的个体最后才变**——相连排在星级与合成优先级之前，先变不相连的；只剩相连的才变
    相连的。没传就与从前逐字相同。

    `reserved`：留着要合成的「(英雄, 星级)」（`battle_policy.pending_merge_keys`，使用者
    2026-11-30：两只 2 星妲己应该先合成，不是先拿去变）。

    默认 `min_star = max_star = 3` 时只挑非主C的 3 星。
    """
    if not main_carry:
        return None
    顺位 = {hero: i for i, hero in enumerate(priority)}
    相连 = {hero: connected_indexes(slots, hero) for hero in need_connected}
    best: tuple[int, int, int, int] | None = None  # (不相连, 星级, 越靠后越大的顺位, 下标)
    for index, slot in enumerate(slots):
        if eligible_indexes is not None and index not in eligible_indexes:
            continue
        if slot is None:
            continue
        hero, star = slot
        if hero in (main_carry, SPECIAL_LOKI) or star is None:
            continue
        if not min_star <= star <= max_star or (hero, star) in reserved:
            continue
        不相连 = 0 if index in 相连.get(hero, ()) else 1
        候选 = (不相连, star, 顺位.get(hero, len(priority)), index)
        if best is None or 候选[:3] > best[:3]:
            best = 候选
    return None if best is None else best[3]
