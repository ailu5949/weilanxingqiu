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
from dataclasses import dataclass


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
    merge_available: bool
    can_afford_summon: bool
    can_afford_upgrade: bool
    summon_cost: int | None = None
    upgrade_cost: int | None = None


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
