# -*- coding: utf-8 -*-
"""召唤与强化的分段节奏（使用者 2026-12-25）。合作与主线／历史关卡共用。纯逻辑。

原先「棋盘有空格就召唤」，而合成不断腾出空格，钱就一直花在召唤上、轮不到强化。分三段：

1. **铺场**（棋盘还没招满过、主C没成型）：只招募，不强化；
2. **过渡**（招满过一次）：每召唤 N 次强化 1 次；
3. **成型**（主C到过指定星级，本局内不回退）：每强化 M 次召唤 1 次。

三段里场上英雄少于下限一律先招；轮到强化而钱不够就攒着（召唤更便宜，不攒永远够不着）。
没配主C的打法停在第 2 段。合成不归这里管。

**主线／历史关卡另一套节奏**（`opening_summons` > 0，使用者 2026-12-27）：开局固定先招 5 次；之后
主C在场且强化买得起就强化，主C没出来只招募（合成不归这里管）、不强化。坐满招不了时才不管主C。
连着强化 `MAX_BLIND_UPGRADES` 次都没弹出选卡面板，当作没点中，先招一次。
"""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Iterable

SUMMON = "summon"
UPGRADE = "upgrade"
WAIT = "wait"

#: 攒钱最多攒这么久就放一次召唤：强化按钮万一被特效盖住、一直读成买不起，不能就此干等。
MAX_SAVE_SECONDS = 20.0

#: 主线：开局固定招这么多次，之后才考虑强化。
CAMPAIGN_OPENING_SUMMONS = 5
#: 点召唤后这么快就弹出选卡面板，按「这一下没点上」算。
SWALLOWED_SECONDS = 1.5
#: 主线：连着点这么多次强化都没弹选卡面板，就当没点中。
MAX_BLIND_UPGRADES = 3


@dataclass(frozen=True)
class SpendSettings:
    formed_star: int = 3
    #: 过渡段：每召唤几次强化一次。0 = 过渡段不强化。
    summons_per_upgrade: int = 4
    #: 成型段：每强化几次召唤一次。0 = 成型后只强化。
    upgrades_per_summon: int = 3
    #: 主线节奏的开局召唤次数；0 = 上面那套分段节奏（合作）。
    opening_summons: int = 0


def carry_star(slots: Iterable, carry: str | None) -> int:
    """场上主C的最高星级；没配主C、不在场或星级读不出为 0。"""
    return max((s[1] or 0 for s in slots if s is not None and s[0] == carry), default=0)


class SpendPacer:
    def __init__(self, settings: SpendSettings | None = None, *, clock=time.monotonic) -> None:
        self.settings = settings or SpendSettings()
        self._clock = clock
        self.reset()

    def reset(self) -> None:
        """新的一局。"""
        self.filled = False
        self.formed = False
        self._summons = 0
        self._upgrades = 0
        self._total_summons = 0
        self._summoned_at: float | None = None
        self._saving_since: float | None = None

    @property
    def phase(self) -> str:
        return "成型" if self.formed else "过渡" if self.filled else "铺场"

    def observe(self, *, board_full: bool, star: int) -> None:
        self.filled = self.filled or board_full
        self.formed = self.formed or star >= self.settings.formed_star

    def decide(self, *, can_summon: bool, can_upgrade: bool, has_empty: bool,
               below_min: bool, carry_present: bool = False) -> str:
        """`can_summon` 是「招得起且有空格」；`carry_present`（主C在场上）只有主线节奏用。"""
        if self.settings.opening_summons:
            return self._decide_campaign(can_summon, can_upgrade, has_empty, carry_present)
        action = self._decide(can_summon, can_upgrade, has_empty, below_min)
        if action != WAIT:
            self._saving_since = None
            return action
        if can_summon:
            now = self._clock()
            if self._saving_since is None:
                self._saving_since = now
            elif now - self._saving_since >= MAX_SAVE_SECONDS:
                self._saving_since = None
                return SUMMON
        return WAIT

    def _decide(self, can_summon, can_upgrade, has_empty, below_min) -> str:
        upgrade_or_wait = UPGRADE if can_upgrade else WAIT
        if not has_empty:
            return upgrade_or_wait
        if below_min:
            return SUMMON if can_summon else WAIT
        if self.formed:
            every = self.settings.upgrades_per_summon
            if every and self._upgrades >= every:
                return SUMMON if can_summon else WAIT
            return upgrade_or_wait
        if self.filled:
            every = self.settings.summons_per_upgrade
            if every and self._summons >= every:
                return upgrade_or_wait
        return SUMMON if can_summon else WAIT

    def _decide_campaign(self, can_summon, can_upgrade, has_empty, carry_present) -> str:
        summon_or_wait = SUMMON if can_summon else WAIT
        if has_empty and self._total_summons < self.settings.opening_summons:
            return summon_or_wait
        if can_upgrade and (carry_present or not has_empty):
            if not (can_summon and self._upgrades >= MAX_BLIND_UPGRADES):
                return UPGRADE
        return summon_or_wait

    def card_shown(self) -> None:
        """弹出了选卡面板：上一下强化确实点中了。

        刚点完召唤就弹面板，那一下多半被弹出中的面板吞掉了（实机 2026-12-27：开局只
        召出 4 个就去强化，而强化要召满 5 次才能用），开局计数里不算它。算少了只是
        多招一次。
        """
        self._upgrades = 0
        if self._summoned_at is not None and self._clock() - self._summoned_at <= SWALLOWED_SECONDS:
            self._total_summons -= 1
        self._summoned_at = None

    def note(self, action: str) -> None:
        """一次召唤／强化真的点出去了。"""
        if action == SUMMON:
            self._summons += 1
            self._total_summons += 1
            self._summoned_at = self._clock()
            self._upgrades = 0
        elif action == UPGRADE:
            self._summoned_at = None
            self._upgrades += 1
            self._summons = 0
