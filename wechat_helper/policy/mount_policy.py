# -*- coding: utf-8 -*-
"""坐骑技能：这一帧要不要放，放的是哪一个。

**这一层薄得出奇，是游戏规则送的**（使用者确认）：四个坐骑技能的顺序在
「国王皮肤设置」里就定死了、战斗中改不了；而且**用掉第一个，第二个的图标才会
出现**。所以屏幕右侧那个位置任何时刻最多只有一个图标，它就是「下一个能放的
技能」——不需要状态机，也不需要记「已经放了几个」。

不记数是有意的：那个数在**中途接管**（程序启动或 F8 恢复时人已经在战斗里）会
从 0 起算，于是把「第 3 个技能」误当成「第 1 个」，按第 1 个的波次立刻放掉。
屏幕上那个图标从来不会骗人。与「已解锁格数取自视觉识别而不是按召唤次数推算」
是同一条。

判据失效时一律不放（`wave is None`）。方向是不对称的：**放早了这一局就没得放**
（每个技能一局一次），而不放只是少一次收益。与「钻石读不出就一个都不买」同理。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

#: 技能名 → 从第几波起可以放。缺席的技能永远不放。
MountPlan = Mapping[str, int]


@dataclass(frozen=True)
class MountSnapshot:
    """屏幕右侧坐骑技能图标区域这一帧的样子。

    `skill` 为 ``None`` 有三种可能，本层不去区分——四个都放完了、这个账号没有
    坐骑、或者认不出。三者的正确动作完全一样（不动），区分它们只会多出一条
    永远走不到的分支。
    """

    skill: str | None
    wave: int | None
    #: 图标中心的点击坐标（客户区像素）。决策不看它，执行才用。
    point: tuple[int, int] | None = None


def should_release(snapshot: MountSnapshot, plan: MountPlan) -> bool:
    """这一帧要不要点那个坐骑技能图标。

    条件全部成立才放：图标认得出、波次读得出、这个技能配了波次、且当前波次
    **已经到了或已经过了**配置的那一波。

    「过了也放」是刻意的：中途接管时配的波次很可能早就过去了，作废的话这一局
    四个技能一个都不会放。技能不占任何资源，晚放也比不放强。
    """
    if snapshot.skill is None or snapshot.wave is None:
        return False
    planned = plan.get(snapshot.skill)
    if planned is None:
        return False
    return snapshot.wave >= planned
