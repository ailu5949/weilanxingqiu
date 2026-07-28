# -*- coding: utf-8 -*-
"""战斗内的召唤 / 合成 / 强化决策，纯逻辑，不含任何图像识别代码。

**可支付性是输入，不是算出来的。** 直觉上应该拿「银币 ≥ 费用」去比大小，但
视觉层给不了这个保证：费用超过千位时游戏会缩写成 ``1.0K``，精确值无从得知
（见 :mod:`wechat_helper.resource_detector` 的实测表）。好在画面自己标好了
答案——买不起时费用数字变红，买得起是白色。因此本模块直接接收
`can_afford_summon` / `can_afford_upgrade` 两个标志，比自己做算术更稳，也
不会因为读不出数字就整局卡死。

费用数值（`summon_cost`/`upgrade_cost`）仍然保留，但**允许为 ``None``**，
且只服务于「召唤比强化贵时先强化」这一条规则；读不出来时该规则整条跳过，
绝不猜测谁更贵。

决策优先级（对应计划正文「战斗规则」一节，自上而下短路）：

1. 有可合成组合就合成——合成不花钱且直接提升战力，永远最优先；
2. 召唤费用高于强化费用、且强化买得起时先强化，避免把钱花在更贵的召唤上
   （费用未识别时跳过，见上）；
3. 英雄不足 5 个、有空的已解锁格子且买得起时优先召唤，先把场面铺开；
4. 强化买得起就强化——英雄够 5 个之后以强化为主；
5. 强化买不起但召唤买得起（且有空格）时改为召唤，而不是干等着攒钱；
6. 都买不起就等待。

第 5 条来自实战反馈：英雄够 5 个后本应以强化为主，但强化费用涨得比召唤快，
只认强化会让程序在「攒够强化费」之前长时间空闲，白白浪费银币产出。
"""
from collections import defaultdict
from dataclasses import dataclass
from typing import Sequence

#: 英雄星级的默认上限。4 星是游戏里的终态，两个 4 星放在一起也不会合并。
DEFAULT_MAX_STAR = 4

#: 可以合成的最高星级（= 默认上限减一）。保留该名字是因为它表达的是
#: 「几星还能往上合」，与 `DEFAULT_MAX_STAR`「最高能到几星」是同一件事的两种说法。
MAX_MERGEABLE_STAR = DEFAULT_MAX_STAR - 1


def find_merge_pair(
    slots: Sequence[tuple[str, int] | None],
    max_star_by_hero: dict[str, int] | None = None,
) -> tuple[int, int] | None:
    """在「每格是哪个英雄、几星」中找出一对可合成的格子下标。

    `slots` 的元素为 ``(英雄, 星级)``，``None`` 表示该格没有英雄**或**星级
    没认出来。两者在这里同等对待：星级不确定的格子一律不参与合成——拖错
    英雄的代价远高于漏掉一次合成（见 `star_detector` 的同一取舍）。

    有多对可选时**先合低星**：低星合成便宜、能滚雪球，高星留着等更多同伴。

    `max_star_by_hero` 按英雄单独设定「最高合到几星」，未列出的英雄用
    :data:`DEFAULT_MAX_STAR`。设成 3 表示该英雄停在 3 星、不再往 4 星合。
    这条规则的用处在于**合成结果是随机的**：两个 3 星安妮不一定合出 4 星
    安妮，也可能合出 4 星的别的英雄；不想要 4 星的英雄与其赌一把，不如把
    资源留给真正想堆的那个。上限设成 1 等于该英雄完全不参与合成。
    """
    caps = max_star_by_hero or {}
    by_kind: dict[tuple[str, int], list[int]] = defaultdict(list)
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        hero, star = slot
        # 合成会把星级 +1，因此「已经到达上限」就不能再合了。
        if star >= caps.get(hero, DEFAULT_MAX_STAR):
            continue
        by_kind[(hero, star)].append(index)

    pairs = [
        (star, indexes[0], indexes[1])
        for (_hero, star), indexes in by_kind.items()
        if len(indexes) >= 2
    ]
    if not pairs:
        return None
    _star, first, second = min(pairs)
    return first, second


@dataclass(frozen=True)
class BattleSnapshot:
    """一帧战斗画面里做决策所需的全部信息。

    `hero_count` 与 `occupied_slots` 在本游戏中恒等（一格一个英雄），拆成两个
    字段是为了让「英雄少于 5 个」与「还有空格」两条规则各自读自己的语义。
    `summon_cost`/`upgrade_cost` 为 ``None`` 表示数值未识别（费用被缩写成
    ``1.0K`` 之类），此时只有依赖它们的第 2 条规则失效，其余决策照常。
    """

    hero_count: int
    unlocked_slots: int
    occupied_slots: int
    can_afford_summon: bool
    can_afford_upgrade: bool
    #: 可合成的一对格位下标，由 :func:`find_merge_pair` 得出；``None`` 表示
    #: 没有可合成组合（也包括「星级没认出来所以不敢合」）。
    merge_pair: tuple[int, int] | None = None
    summon_cost: int | None = None
    upgrade_cost: int | None = None

    @property
    def merge_available(self) -> bool:
        """是否有可合成组合。刻意做成派生属性而不是独立字段——两者若能各写
        各的，早晚会出现「说有可合成但拿不出是哪两格」的不一致状态。"""
        return self.merge_pair is not None


def _summon_costs_more(snapshot: BattleSnapshot) -> bool:
    """召唤是否确实比强化贵。任一费用未识别时返回 ``False``（不猜）。"""
    if snapshot.summon_cost is None or snapshot.upgrade_cost is None:
        return False
    return snapshot.summon_cost > snapshot.upgrade_cost


def choose_battle_action(snapshot: BattleSnapshot) -> str:
    can_upgrade = snapshot.can_afford_upgrade
    can_summon = (
        snapshot.can_afford_summon
        and snapshot.occupied_slots < snapshot.unlocked_slots
    )

    if snapshot.merge_available:
        return "merge"
    if can_upgrade and _summon_costs_more(snapshot):
        return "upgrade"
    if snapshot.hero_count < 5 and can_summon:
        return "summon"
    if can_upgrade:
        return "upgrade"
    if can_summon:
        return "summon"
    return "wait"
