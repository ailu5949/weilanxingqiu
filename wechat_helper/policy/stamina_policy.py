# -*- coding: utf-8 -*-
"""体力够不够：够就打，不够只做日常。纯逻辑，不含任何图像识别。

## 游戏事实（使用者 2026-08-07 给出）

体力显示在顶栏那个**鸡腿图标**后面。每局消耗 20 点，**领双倍奖励额外再要
20 点**（合计 40），每 6 分钟自动恢复 1 点。

这三个数是**游戏规则不是个人打法**，所以写死成常量、不进配置——与「4 星不可
合成」同类。多一项配置就多一处能配错，而配错了没有任何提示：只会在错误的时机
停手或硬打。

## 三档判定

    体力 ≥ 40      打，照配置领双倍
    体力 20 ~ 39   **照常打**，这一局跳过双倍
    体力 < 20      不匹配，只做日常

**中间那一档是关键**：体力不足以领双倍时不该连副本也不打——20 点就能打一局，
凭什么因为领不了双倍而整局放弃。最初的提法是「开了双倍就要 40」，那会让
20~39 这一整段停摆。

## 为什么要跨页记住读数

体力数字**只在合作模式那四页读得出**（COOP_IDLE / TEAM_LOBBY_EMPTY /
TEAM_READY / MEMBER_WAITING，实测 13/13，其余 22 类页面 0 误读），而**队员点
「加入」是在招募频道**——那一页读不到。所以读数必须跨页记住，并按恢复速度
往上补估。

**只往上补，不往下减**：恢复是游戏自己做的、确定发生；消耗则由本程序发起，
`spend_battle` 当场记账，不必靠估。

## 读不出来当作够用

使用者拍板。那四页实测 13/13 都读得出，读不出属罕见；而判成「不够」会让程序
**彻底不打副本**，代价远大于白点一次匹配，何况游戏那边本来就会拦住体力不足的
开局。这与「钻石读不出就一个都不买」方向**相反**，因为那边花掉的是不可逆的
硬通货，这边最多白点一下。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

#: 打一局要多少体力。游戏规则。
STAMINA_PER_BATTLE = 20
#: 领一次双倍奖励**额外**要多少体力（所以想两样都要，开局得有 40）。
STAMINA_PER_DOUBLE_REWARD = 20
#: 自动恢复 1 点要多少秒。
RECOVER_SECONDS_PER_POINT = 360


@dataclass(frozen=True)
class StaminaVerdict:
    """这一刻体力允许做什么。

    `points` 为 ``None`` 表示一次都没读到过——此时两项都放行（见模块说明）。
    """

    #: 当前体力（含恢复估算）。``None`` = 从没读到过。
    points: int | None
    #: 能不能去匹配／抢队／接邀请。
    can_match: bool
    #: 这一局能不能领双倍奖励。**在匹配那一刻就定下来**，不留到结算页
    #: ——结算页读不到体力（实测 0/4），留到那时只能靠推算。
    can_claim_double: bool
    #: 还差多少点才够打一局。够了就是 0。
    missing: int
    #: 按恢复速度估计还要等多少秒。够了就是 0。
    wait_seconds: int


class StaminaTracker:
    """记住最近一次读数，并按恢复速度往上补估。

    `clock` 返回单调秒数（`time.monotonic`），测试注入假时钟。
    """

    def __init__(self, *, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._points: int | None = None
        self._read_at: float | None = None

    def observe(self, points: int | None) -> None:
        """喂一帧的读数。**读不出（``None``）时什么都不做**。

        不能拿 ``None`` 去覆盖上一次的读数：读不出说明不了任何事，而覆盖掉
        之后「体力不够」就会退化成「当作够用」，闸门形同虚设。
        """
        if points is None:
            return
        self._points = max(0, points)
        self._read_at = self._clock()

    def spend_battle(self, *, claimed_double: bool) -> None:
        """开局那一下的消耗**当场记账**，别等下一次读数。

        队员进战斗后要过好几分钟才会再经过读得到体力的页面，中间如果还按
        旧读数判断，会以为还够、又去抢一局。

        **一次都没读到过就不记账**：没有基数可减，凭空记账等于编一个数出来。
        """
        if self._points is None:
            return
        cost = STAMINA_PER_BATTLE + (
            STAMINA_PER_DOUBLE_REWARD if claimed_double else 0
        )
        self._points = max(0, self.current() - cost)
        self._read_at = self._clock()

    def spend_double_reward(self) -> None:
        """领了一次双倍奖励，额外再扣一笔。

        与 `spend_battle` 分成两次而不是一次算清：领不领双倍要到结算页才见
        分晓（按钮可能整个不在），而开局那一笔在进战斗时就已经发生了。
        """
        if self._points is None:
            return
        self._points = max(0, self.current() - STAMINA_PER_DOUBLE_REWARD)
        self._read_at = self._clock()

    def current(self) -> int | None:
        """含恢复估算的当前体力；一次都没读到过则为 ``None``。"""
        if self._points is None or self._read_at is None:
            return None
        elapsed = max(0.0, self._clock() - self._read_at)
        return self._points + int(elapsed // RECOVER_SECONDS_PER_POINT)

    def verdict(self) -> StaminaVerdict:
        points = self.current()
        if points is None:
            # 从没读到过：两项都放行，见模块说明。
            return StaminaVerdict(
                points=None,
                can_match=True,
                can_claim_double=True,
                missing=0,
                wait_seconds=0,
            )
        missing = max(0, STAMINA_PER_BATTLE - points)
        return StaminaVerdict(
            points=points,
            can_match=points >= STAMINA_PER_BATTLE,
            can_claim_double=points >= STAMINA_PER_BATTLE + STAMINA_PER_DOUBLE_REWARD,
            missing=missing,
            wait_seconds=missing * RECOVER_SECONDS_PER_POINT,
        )
