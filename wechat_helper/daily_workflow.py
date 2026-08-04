# -*- coding: utf-8 -*-
"""日常任务状态机：主城 → 矿鼠之家 → 收矿 → 雇佣 → 回主城。只产生 `ActionIntent`。

使用者描述的一轮::

    「一键收矿之后，应该马上一键雇佣。一键雇佣后会有狂鼠动画，就可以直接离开。」

状态转移::

    MAIN_CITY         --气泡不是「无」，点矿鼠之家入口-->  MINE_HOME
    MAIN_CITY         --没有气泡/自动采矿关着-->           （这一轮做完，不产生动作）
    MINE_HOME         --底部按钮是「一键收矿」，点它-->     MINE_HOME
    MINE_HOME         --底部按钮是「一键雇佣」，点它-->     MINE_HIRE_DIALOG
    MINE_HIRE_DIALOG  --点弹框自己那颗「一键雇佣」-->       MINE_HOME（雇完了）
    MINE_HOME         --雇完了 / 没有按钮，点返回-->        MAIN_CITY（这一轮做完）

## 三条容易写反的地方

**一、「一键雇佣」是两步。** 页面上那颗只是把弹框打开，弹框里那颗才真正执行。
把 `MINE_HIRE_DIALOG` 写成「关掉它」的话，程序会开→关→再开，永远雇不上一只矿鼠。

**二、雇完就走，不回头看按钮。** 那 5~10 秒狂鼠动画期间，页面上的按钮还停在
「一键雇佣」。回头再看一眼就会把它再点一次、又把弹框开出来。所以 `hired` 一旦
置位，`MINE_HOME` 只剩「走人」这一个分支。

**三、走完要把 `finished` 焊死。** 离开时落在主城，而气泡可能还没消（收矿动画、
缓存）。不设这道闸的话会当场再进去一轮，无限循环。

## 为什么这一段偏向跳过而不是暂停

矿区是**可选日常**。合作模式那边「拿不准就暂停」是对的——停一次的代价是人工按
一次 F8，而盲点的代价可能是一张挑战票。这边反过来：停一次的代价是整条挂机断掉，
而收益只是一轮矿。所以认不出快照就出去，等下一个间隔再来。
"""
from __future__ import annotations

import logging
from dataclasses import replace

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.policy.mine_policy import (
    MineAction,
    MineBadge,
    MineSnapshot,
    next_mine_action,
    should_visit_mine,
)

logger = logging.getLogger(__name__)

#: 主城里「矿鼠之家」那个入口。
ACTION_ENTER_MINE = "矿鼠之家入口"
#: 矿区底部那颗按钮显示「一键收矿」时点它。坐标由视觉层现场给（`CLICK_AT`）——
#: 按钮本身位置固定，但走同一条路是为了让「点的就是刚认出来的那颗」不言自明。
ACTION_COLLECT_ORE = "一键收矿"
#: 同一颗按钮显示「一键雇佣」时点它。**这一下只是把弹框打开。**
ACTION_OPEN_HIRE = "一键雇佣"
#: 弹框里那颗大按钮——真正执行雇佣的是它。
ACTION_CONFIRM_HIRE = "弹框一键雇佣"
#: 左下角那个返回箭头。
#:
#: **合作模式待机页、组队大厅、矿区页三处的它在完全相同的相对位置**（实测三张截图
#: 裁同一块区域，箭头都在），所以只登记一个动作名、一处坐标。分成「矿区返回」
#: 「合作页返回」两个动作的话，坐标就有了两处来源——而它们指的是同一个像素。
#:
#: 用途因此有两种：矿区里点它回领地页（主城）；绕道出发时在合作模式那几页点它，
#: 一层层退到主城。退几层不预设，落到哪一页由状态机接着判。
ACTION_BACK_ARROW = "左下返回箭头"

#: 一轮里最多点多少下就强制收工。
#:
#: 罗盘用光时「一键雇佣」点了不会有任何反应——页面不变、按钮还在，没有上限就会
#: 永远点下去。12 下足够走完「收矿 → 雇佣 → 弹框确认 → 离开」还留一倍余量。
MAX_MINE_ACTIONS = 12

#: 本引擎认得的页面。其余一律返回 None，交给既有的未知页面宽限逻辑。
_KNOWN_STATES = frozenset({"MAIN_CITY", "MINE_HOME", "MINE_HIRE_DIALOG"})


class DailyTaskEngine:
    """跑一轮矿鼠之家。一轮结束后 `finished` 置位，由调用方决定何时开下一轮。"""

    def __init__(self, *, controller, settings, min_confidence: float = 0.88) -> None:
        self._controller = controller
        self._settings = settings
        self._min_confidence = min_confidence
        self._state = ""
        self._state_version = 0
        self.reset_round()

    # ------------------------------------------------------------------ 状态

    def reset_round(self) -> None:
        """开一轮新的。调用方在决定「该去看一眼了」时调它。"""
        self._finished = False
        self._hired = False
        self._actions_taken = 0

    @property
    def finished(self) -> bool:
        """这一轮做完了没有。做完之后调用方应该把控制权交回去。"""
        return self._finished

    @property
    def current_state(self) -> str:
        return self._state

    @property
    def state_version(self) -> int:
        return self._state_version

    # ------------------------------------------------------------------ 决策

    def step(
        self,
        state: str,
        confidence: float,
        *,
        mine: MineSnapshot | None = None,
        badge: MineBadge = MineBadge.NONE,
    ) -> ActionIntent | None:
        if state != self._state:
            self._state = state
            self._state_version += 1

        if state not in _KNOWN_STATES:
            return None
        if confidence < self._min_confidence:
            # **不暂停**，只是这一帧不动。矿区是可选日常，为它停掉整条挂机不划算。
            return None

        if state == "MAIN_CITY":
            return self._decide_main_city(state, confidence, badge)
        if state == "MINE_HIRE_DIALOG":
            return self._make_intent(ACTION_CONFIRM_HIRE, state, confidence)
        return self._decide_mine_home(state, confidence, mine)

    def _decide_main_city(
        self, state: str, confidence: float, badge: MineBadge
    ) -> ActionIntent | None:
        if self._finished:
            # 走完那一轮之后落在主城，而气泡可能还没消（收矿动画、缓存）。
            # 没这道闸就会当场再进去一轮，无限循环。
            return None
        if not should_visit_mine(badge=badge, auto_mine=self._settings.mine.auto_mine):
            # 不进去也是「做完了」。省掉一次没意义的进出，也让调用方立刻拿回控制权。
            self._finished = True
            return None
        return self._make_intent(ACTION_ENTER_MINE, state, confidence)

    def _decide_mine_home(
        self, state: str, confidence: float, mine: MineSnapshot | None
    ) -> ActionIntent | None:
        if self._hired:
            # 雇完就走。动画期间按钮还停在「一键雇佣」，回头看一眼就会再点一次。
            return self._leave(state, confidence, "雇佣已完成")
        if self._actions_taken >= MAX_MINE_ACTIONS:
            logger.warning(
                "矿区连点 %s 下仍没走完这一轮，强制收工——多半是罗盘用光了，"
                "「一键雇佣」点了不会有任何反应",
                MAX_MINE_ACTIONS,
            )
            return self._leave(state, confidence, "点击次数到上限")
        if mine is None:
            return self._leave(state, confidence, "这一帧读不出矿区内容")

        action = next_mine_action(mine)
        if action is MineAction.LEAVE:
            return self._leave(state, confidence, "底部没有可点的按钮，没事可做")

        name = ACTION_COLLECT_ORE if action is MineAction.COLLECT else ACTION_OPEN_HIRE
        return replace(
            self._make_intent(name, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=mine.button_point,
        )

    def _leave(self, state: str, confidence: float, reason: str) -> ActionIntent:
        return replace(
            self._make_intent(ACTION_BACK_ARROW, state, confidence), reason=reason
        )

    def _make_intent(self, action: str, state: str, confidence: float) -> ActionIntent:
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
        )

    # ------------------------------------------------------------------ 回填

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """回填执行结果。**状态变更跟随执行结果，不跟随意图产生。**

        这是 `c5a9ccc` 那次修复留下的规矩：意图产生就置位等于假定动作必然成功，
        而门控拒绝（窗口失焦、冷却未到）时那次点击根本没发出去。这里若照意图计数，
        窗口失焦几秒就能把 `MAX_MINE_ACTIONS` 耗光，然后什么都没做就走人。
        """
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        self._actions_taken += 1
        if intent.action == ACTION_CONFIRM_HIRE:
            self._hired = True
        elif intent.action == ACTION_BACK_ARROW:
            self._finished = True
