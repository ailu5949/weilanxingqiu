# -*- coding: utf-8 -*-
"""合作券（使用者叫它**队长票**）不够就别再当队长了。纯逻辑，不含图像识别。

## 游戏规则（使用者 2026-08-10 给出，截图印证）

一局扣 1 张，「挑战」按钮上就印着 `🎫 1`；顶栏印的是「29/30」，左边才是拥有量。
**队员不花这个**——`MEMBER_WAITING` 那一页的锚点写着「合作券由队长提供」，所以
「改当队员」是一条真的走得通的退路，不是换个姿势继续耗同一样东西。

这个数写死成常量、不进配置，与「4 星不可合成」同类：多一项配置就多一处能配错，
而配错了没有任何提示。

## 读不出来算「不够」——与体力那条方向相反

体力读不出按「够用」处理，因为判错最多白点一次匹配，而判成「不够」会让程序
彻底不打副本。这边反过来：判错的代价是**招来了队友却开不了局**，耗掉的是别人
的时间；而退路（改当队员）本身没有损失，照样在打副本。

## 降级不可逆（本次运行内），所以要连续两帧确认

使用者要的是「本次运行不再执行队长邀请」。票券会随时间恢复，判据若来回翻，
程序就会在两条路线之间反复横跳——而换路线要**整套换角色设置**（合成规则、
技能优先级、坐骑波次），横跳的代价远大于少打几局队长。重启即恢复，那是明确的
人工动作。

正因为不可逆，「读不出＝不够」这一条乘上它，等于**一次误读就把整晚锁死在队员
模式**。所以要连续两帧都判定不够才落闩——连续帧确认是本项目反复用的手法（僵局
破例 3 帧、页面识别、难度列表拖不动 3 帧），代价只是多等一帧，而那一帧本来也
什么都不会发生。
"""
from __future__ import annotations

#: 打一局要几张。游戏规则。
CAPTAIN_TICKET_COST = 1

#: 连续几帧判定不够才真的降级。见模块说明「降级不可逆」。
DEMOTE_CONFIRM_FRAMES = 2


class CaptainTicketGate:
    """喂进每一帧的票数读数，回答「现在还能不能当队长」。

    `barred` 一旦为真就不再变回去（本次运行内）。
    """

    def __init__(self, *, confirm_frames: int = DEMOTE_CONFIRM_FRAMES) -> None:
        self._confirm_frames = confirm_frames
        self._short_frames = 0
        self._barred = False

    @property
    def barred(self) -> bool:
        """本次运行内是否已经不再当队长。"""
        return self._barred

    def observe(self, tickets: int | None) -> bool:
        """喂一帧读数，返回**本帧之后**是否已被拦下。

        `tickets` 为 ``None``（读不出）按不够处理，见模块说明。
        """
        if self._barred:
            return True
        enough = tickets is not None and tickets >= CAPTAIN_TICKET_COST
        if enough:
            # **必须清零**：不连续的两次「不够」说明其中至少有一次是读错了，
            # 而累计计数会把它们攒成一次降级。
            self._short_frames = 0
            return False
        self._short_frames += 1
        if self._short_frames >= self._confirm_frames:
            self._barred = True
        return self._barred
