# -*- coding: utf-8 -*-
"""机关技能（定格时钟、爆燃改装）：什么时候放。纯逻辑，不含图像识别。

使用者 2026-12-13 的要求：不按波次放（波次是每一波开始、怪刚刷出来），而按**威胁**放。
目前只有「城墙血量」这个信号验证达标（与游戏里的数字对得上：血条 69%≈25323/36610），
所以触发条件只用它：
- 血量低于某个比例，或
- 最近 `drop_window` 秒内掉了不少。
怪物前锋位置、「×N」密度两项还没在留档里验证达标，**没有接进来**。

读不出（`wall_hp is None`）一律不放；刚开局前 `opening_guard` 秒不放（怪少、英雄还没铺开）；
同一个技能放出去后 `retry_guard` 秒内不重复判断。定格时钟一局一次（图标用后消失，
且放出后不再点）。整节可缺 = 一个都不放，与「坐骑技能波次可以整节缺」同一条。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Mapping

FIRE = "爆燃改装"
CLOCK = "定格时钟"
SKILLS = (FIRE, CLOCK)


@dataclass(frozen=True)
class MechanismRule:
    #: 城墙血量比例低于它就放（0~1）；``None`` 不用这一条。
    hp_below: float | None = None
    #: `drop_window` 秒内血量比例下降超过它就放；``None`` 不用这一条。
    hp_drop: float | None = None


@dataclass(frozen=True)
class MechanismPlan:
    rules: Mapping[str, MechanismRule] = field(default_factory=dict)
    opening_guard: float = 20.0
    retry_guard: float = 3.0
    drop_window: float = 10.0

    def enabled(self) -> bool:
        return bool(self.rules)


#: 方案没写具体数时的推荐值（界面「恢复推荐」与解析缺省共用）。
DEFAULT_RULES: dict[str, MechanismRule] = {
    FIRE: MechanismRule(hp_below=0.95, hp_drop=0.03),
    CLOCK: MechanismRule(hp_below=0.60, hp_drop=0.10),
}


class MechanismTracker:
    """记血量历史、已放过的技能与开局时刻；每局 `reset()`。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._started: float | None = None
        self._history: deque[tuple[float, float]] = deque()
        self._last_release: dict[str, float] = {}
        self.released: set[str] = set()

    def observe(self, now: float, wall_hp: float | None) -> None:
        if self._started is None:
            self._started = now
        if wall_hp is not None:
            self._history.append((now, wall_hp))

    def mark_released(self, skill: str, now: float) -> None:
        self._last_release[skill] = now
        if skill == CLOCK:
            self.released.add(CLOCK)

    def _drop(self, now: float, window: float) -> float:
        while self._history and now - self._history[0][0] > window:
            self._history.popleft()
        if len(self._history) < 2:
            return 0.0
        peak = max(hp for _, hp in self._history)
        return peak - self._history[-1][1]

    def decide(
        self,
        plan: MechanismPlan,
        now: float,
        *,
        wall_hp: float | None,
        fire_ready: bool,
        clock_present: bool,
    ) -> tuple[str, str] | None:
        """返回 ``(技能名, 理由)`` 或 ``None``。先时钟后爆燃：时钟更稀缺，条件也更严。"""
        if not plan.enabled() or wall_hp is None or self._started is None:
            return None
        if now - self._started < plan.opening_guard:
            return None
        drop = self._drop(now, plan.drop_window)
        candidates = ((CLOCK, clock_present and CLOCK not in self.released),
                      (FIRE, fire_ready))
        for skill, available in candidates:
            rule = plan.rules.get(skill)
            if rule is None or not available:
                continue
            if now - self._last_release.get(skill, -1e9) < plan.retry_guard:
                continue
            if rule.hp_below is not None and wall_hp <= rule.hp_below:
                return skill, f"城墙血量 {wall_hp:.0%} ≤ {rule.hp_below:.0%}"
            if rule.hp_drop is not None and drop >= rule.hp_drop:
                return skill, f"{plan.drop_window:.0f} 秒内城墙血量掉了 {drop:.0%}"
        return None
