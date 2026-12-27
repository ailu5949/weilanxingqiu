# -*- coding: utf-8 -*-
"""召唤与强化的分段节奏（使用者 2026-12-25）。合作与主线／历史关卡共用。纯逻辑。

原先「棋盘有空格就召唤」，而合成不断腾出空格，钱就一直花在召唤上、轮不到强化。分三段：

1. **铺场**（棋盘还没招满过、主C没成型）：只招募，不强化；
2. **过渡**（招满过一次）：每召唤 N 次强化 1 次；
3. **成型**（主C到过指定星级，本局内不回退）：每强化 M 次召唤 1 次。

三段里场上英雄少于下限一律先招；轮到强化而钱不够就攒着（召唤更便宜，不攒永远够不着）。
没配主C的打法停在第 2 段。合成不归这里管。

**主线／历史关卡另一套节奏**（`opening_heroes` > 0，使用者 2026-12-26）：场上到 6 个人就强化，
之后第 n 次与第 n+1 次强化之间招 n 次（最多 6 次，主C成型后减半）。依据是实拍的费用：
强化 100→200→400→600→1K→1.5K→1.8K→2.5K→3K，召唤最多涨到 290，两次强化之间招的次数
跟着费用比走，钱大致对半花。不靠「招满过一次」分段——这张棋盘很少招得满。
**主C在场且强化买得起时一律先强化**（使用者 2026-12-27），上面的节奏只在其余情况生效。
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

#: 主线：场上到这么多人就开始强化。
CAMPAIGN_OPENING_HEROES = 6
#: 主线：两次强化之间最多招几次。
MAX_SUMMON_GAP = 6


@dataclass(frozen=True)
class SpendSettings:
    formed_star: int = 3
    #: 过渡段：每召唤几次强化一次。0 = 过渡段不强化。
    summons_per_upgrade: int = 4
    #: 成型段：每强化几次召唤一次。0 = 成型后只强化。
    upgrades_per_summon: int = 3
    #: 主线节奏的开局人数；0 = 上面那套分段节奏（合作）。
    opening_heroes: int = 0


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
        self._total_upgrades = 0
        self._opened = False
        self._saving_since: float | None = None

    @property
    def phase(self) -> str:
        return "成型" if self.formed else "过渡" if self.filled else "铺场"

    def observe(self, *, board_full: bool, star: int) -> None:
        self.filled = self.filled or board_full
        self.formed = self.formed or star >= self.settings.formed_star

    def decide(self, *, can_summon: bool, can_upgrade: bool, has_empty: bool,
               below_min: bool, heroes: int = 0, carry_present: bool = False) -> str:
        """`can_summon` 是「招得起且有空格」；`heroes`、`carry_present`（主C在场上）只有主线节奏用。"""
        if self.settings.opening_heroes and carry_present and can_upgrade:
            action = UPGRADE
        elif self.settings.opening_heroes:
            action = self._decide_by_count(can_summon, can_upgrade, has_empty, heroes)
        else:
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

    def _decide_by_count(self, can_summon, can_upgrade, has_empty, heroes) -> str:
        upgrade_or_wait = UPGRADE if can_upgrade else WAIT
        if not has_empty:
            return upgrade_or_wait
        opening = self.settings.opening_heroes
        self._opened = self._opened or heroes >= opening
        # 开局铺场；之后合成把人吃得太少了也先补回来。
        if not self._opened or heroes < opening - 2:
            return SUMMON if can_summon else WAIT
        gap = min(self._total_upgrades, MAX_SUMMON_GAP)
        if self.formed:
            gap = (gap + 1) // 2
        if self._summons >= gap:
            return upgrade_or_wait
        return SUMMON if can_summon else upgrade_or_wait

    def note(self, action: str) -> None:
        """一次召唤／强化真的点出去了。"""
        if action == SUMMON:
            self._summons += 1
            self._upgrades = 0
        elif action == UPGRADE:
            self._upgrades += 1
            self._total_upgrades += 1
            self._summons = 0
