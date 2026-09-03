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

**唯一的例外是「挡着别人」**（`_blocks_someone_due`）：波次小的技能只要排在波次大的
后面就永远轮不到，那时提前放掉挡路的那个，比整局一个都放不出去强。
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


def should_release(
    snapshot: MountSnapshot,
    plan: MountPlan,
    released: tuple[str, ...] | frozenset[str] = (),
) -> bool:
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
        # **没配 = 使用者不想要它，那就不点**——哪怕它挡着别人。为了让路而释放一个
        # 不想要的技能，是拿一次不可逆的操作去换，方向不对；这种堵塞由日志点名。
        return False
    if snapshot.wave >= planned:
        return True
    return _blocks_someone_due(snapshot, plan, released)


def _blocks_someone_due(
    snapshot: MountSnapshot,
    plan: MountPlan,
    released: tuple[str, ...] | frozenset[str] = (),
) -> bool:
    """当前这个还没到点，但它**挡着**一个已经到点的技能吗？

    **为什么需要这一条**（使用者拍板 2026-08-28：「按波数从小到大释放」）：游戏一次
    只给一个图标、用掉前一个后一个才出现，而顺序在「国王皮肤设置」里定死。于是配置
    里波次小的技能只要排在波次大的后面，就**永远轮不到**——实机连报两次「仙人天降
    配第 7 波从没放出来」，因为排在它前面的幽冥践踏配的是第 10 波。

    真正的「按波数排序释放」在游戏那边做不到（第 7 波时后面那个的图标根本不在屏幕
    上，没有东西可点），能做的最接近的事就是：**把挡路的这个提前放掉，让队列往前走**。

    **不需要知道队列顺序**：一个已经到点、却还没轮到露面的技能，只可能排在当前这个
    后面——排在前面的话，轮到它的时候就已经放掉了。所以判据只用「有没有别的技能
    已经到点」。

    **`released` 是这一局已经放过的技能，少了它会帮倒忙**：使用者本来就按游戏顺序
    把波次从小到大配（雄鹦4 → 喜从4 → 仙人7 → 幽冥10），第 4 波时雄鹦、喜从刚放完，
    而不看「放没放过」的话规则仍认为「有到点的技能被挡着」，把配第 7 波的仙人天降
    也一起提前放掉——**递增配置下本来一次提前放都不该有**。
    中途接管时没有这份记忆，最坏多疏通一次；这与本模块「不记已经放了几个」不冲突：
    这里记的是**发生过的事实**（我放过谁），不是**推算**出来的位置。

    **代价**：挡路的那个会比它自己配的波次更早放掉。这个模块的既定取舍是「技能不占
    任何资源，晚放也比不放强」，早放同理——比整局一个都放不出去强。
    """
    return any(
        wave <= snapshot.wave
        for skill, wave in plan.items()
        if skill != snapshot.skill and skill not in released
    )
