# -*- coding: utf-8 -*-
"""主线历史关卡的设置与战斗决策。纯逻辑，不含识别。

合成规则与选卡优先级**都用合作模式当前那份方案**（使用者 2026-12-24：「战斗技能强化
优先级要重用合作的技能优先级设置」），这里不另设一份，也就没有对应的配置项。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from wechat_helper.policy.battle_policy import MergeRules

ACT_MERGE = "合成"
ACT_SUMMON = "召唤"
ACT_UPGRADE = "强化"
ACT_WAIT = "等待"

#: 连点几下召唤场上英雄都没多出来，就当棋盘满了，先停召唤。
#: 召唤很密时英雄落地慢半拍，给小了会每隔几下就停一次等它。满格时多点几下没有后果。
MAX_FRUITLESS_SUMMONS = 6

#: 「推图方式」两种取值。
MODE_HISTORY = "历史关卡"
MODE_MAIN = "主线"
MODES = (MODE_HISTORY, MODE_MAIN)


#: 机关技能的放法。
TRIGGER_OFF = "不放"
TRIGGER_WAVE = "按波次"
TRIGGER_NEAR4 = "怪物靠近城墙4格"
TRIGGER_NEAR8 = "怪物靠近城墙8格"
TRIGGERS = (TRIGGER_OFF, TRIGGER_WAVE, TRIGGER_NEAR4, TRIGGER_NEAR8)
#: 4／8 格内至少几块地上有怪才算「靠近了」。给 1 的话一只落单的小怪就把技能骗出去。
NEAR4_MIN_CELLS = 4
NEAR8_MIN_CELLS = 5


@dataclass(frozen=True)
class SkillTrigger:
    when: str = TRIGGER_OFF
    #: 「按波次」时从第几波起放。
    wave: int = 3


def skill_due(trigger: SkillTrigger, *, wave: int | None, monsters4: int, monsters8: int) -> bool:
    # 读不出波次多半是画面被面板压暗了，那种帧上「深色像素」满屏都是，一律不放。
    if wave is None:
        return False
    if trigger.when == TRIGGER_WAVE:
        return wave >= trigger.wave
    if trigger.when == TRIGGER_NEAR4:
        return monsters4 >= NEAR4_MIN_CELLS
    if trigger.when == TRIGGER_NEAR8:
        return monsters8 >= NEAR8_MIN_CELLS
    return False


SCHEME_FOLLOW = "跟随合作模式"
SCHEME_CHOICES = (SCHEME_FOLLOW, "队长", "队员")


@dataclass(frozen=True)
class CampaignSettings:
    """用户设置「历史关卡」一节。整节可缺 = 关。"""

    enabled: bool = False
    #: 同一关最多打几次（推主线时是连着输几次就停）。满血通不了的关会一直排在第一行，不设上限就会一直烧体力。
    attempts_per_level: int = 3
    #: 这次运行最多打几局（每局 10 点体力），0 = 不限制。
    max_battles: int = 0
    #: 「历史关卡」= 回头补没满血通关的关；「主线」= 首页直接往后推，能打赢就行。
    mode: str = MODE_HISTORY
    #: 选卡与合成用哪个角色的方案："队长"／"队员"；空 = 跟随合作模式当前角色。
    scheme_role: str = ""
    #: 结算页领不领双倍（每天 5 次，胜负都领）。还要用户设置里开着「广告会员」。
    claim_double: bool = False
    fire: SkillTrigger = SkillTrigger()
    clock: SkillTrigger = SkillTrigger()
    #: 第几波起把宠物技能全放掉，0 = 不放。
    pet_wave: int = 0


def campaign_merge_rules(rules: MergeRules) -> MergeRules:
    """合作方案的合成规则搬到这个棋盘上：只去掉「需要相连」。

    那一条按合作棋盘的 12 格几何算相邻，套在 7+7 的棋盘上是错答。
    """
    return replace(
        rules,
        heroes={k: replace(v, need_connected=False) for k, v in rules.heroes.items()},
        default_hero=replace(rules.default_hero, need_connected=False),
    )


def choose_campaign_action(
    *,
    merge_pair: tuple[int, int] | None,
    hero_count: int,
    min_heroes: int,
    can_summon: bool,
    can_upgrade: bool,
    board_full: bool,
) -> str:
    """先合成；没满就先招满；满了或招不起再强化。与合作模式同一个次序。"""
    if merge_pair is not None:
        return ACT_MERGE
    if not board_full:
        if can_summon:
            return ACT_SUMMON
        if hero_count < min_heroes:
            return ACT_WAIT
    return ACT_UPGRADE if can_upgrade else ACT_WAIT


class SlotMemory:
    """被特效盖住的格子沿用前几帧认出来的英雄。露出空台座就清掉。"""

    MAX_AGE = 4

    def __init__(self, size: int) -> None:
        self._size = size
        self.reset()

    def reset(self) -> None:
        self._slots: list = [None] * self._size
        self._age = [0] * self._size

    def forget(self, indexes: Sequence[int]) -> None:
        for i in indexes:
            self._slots[i] = None
            self._age[i] = 0

    def update(self, slots, states) -> tuple:
        for i, (slot, state) in enumerate(zip(slots, states)):
            old = self._slots[i]
            if slot is not None:
                if slot[1] is None and old is not None and old[0] == slot[0]:
                    slot = old
                self._slots[i], self._age[i] = slot, 0
            elif state == "empty":
                self.forget([i])
            elif old is not None:
                self._age[i] += 1
                if self._age[i] > self.MAX_AGE:
                    self.forget([i])
        return tuple(self._slots)
