# -*- coding: utf-8 -*-
"""接受战斗邀请的状态机。判定在 `policy/invite_policy`，这里只管计数与放弃。

流程只有三步，一步一个动作意图::

    任意非战斗页面
      └─ 右侧中部浮出「合作邀请（N）」挂件
           └─ 点它 → 「战斗邀请」弹框
                └─ 点第一条的「接受」→ MEMBER_WAITING（队员已匹配页）
                     └─ **既有队员路线接管**，本引擎不再插手

最后那一步不用写新流程：队员等待页已经在队员路线里处理，彩虹层还会先点「准备」。
`MEMBER_WAITING` 也在盲区名单里，所以到那一页本引擎自动收手。

## 为什么要有「放弃本轮」

两种没有反馈的循环都必须挡住：

- 队伍已满 / 邀请过期时，反复点同一个「接受」；
- 挂件底下压着别的弹框时，点挂件 → 落在弹框外面把它关掉 → 下一帧再点。后者与
  `MINE_HOME` 那一课同源：模板匹配对亮度线性变化免疫，被压暗的挂件照样拿高分。

放弃是**这一轮**不试了，不是这次运行不再接邀请——歇 `INVITE_RETRY_SECONDS` 之后
重开一轮。邀请是限时的，永久停手等于把功能关掉。
"""
from __future__ import annotations

import logging

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.policy.invite_policy import (
    MAX_INVITE_ATTEMPTS,
    InviteAction,
    InviteSnapshot,
    next_invite_action,
)

logger = logging.getLogger(__name__)

#: 点右侧那个「合作邀请（N）」挂件。坐标由意图自带——它是浮层，不在任何页面的
#: 固定坐标表里。
ACTION_OPEN_BATTLE_INVITE = "邀请挂件"
#: 点弹框里第一条的「接受」。坐标由意图自带：一屏 1~3 条，位置随条数变。
ACTION_ACCEPT_INVITE = "接受邀请"
#: 点弹框右上角红叉关掉它。
ACTION_CLOSE_BATTLE_INVITE = "战斗邀请弹框关闭"

#: 放弃本轮之后歇多久再重开一轮（秒）。
INVITE_RETRY_SECONDS = 60.0

_ACTION_NAMES = {
    InviteAction.OPEN_DIALOG: ACTION_OPEN_BATTLE_INVITE,
    InviteAction.ACCEPT: ACTION_ACCEPT_INVITE,
    InviteAction.CLOSE: ACTION_CLOSE_BATTLE_INVITE,
}

#: 表示「这一下确实发生了」的结果。
#:
#: **`DRY_RUN` 也算**：演练模式下动作确实产生了，只是没发真输入，不计数会让演练
#: 永远停不下来。而门控拒绝（窗口失焦、冷却未到）那一下**根本没发出去**，照它
#: 计数的话窗口失焦几秒就能把次数耗光——矿区那边踩过这个坑（`c5a9ccc`）。
_COUNTED_OUTCOMES = frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN})


class InviteEngine:
    """「有人邀请我打副本」这一条支路。

    与 `TeamWorkflowEngine`/`DailyTaskEngine` 并列，但**不碰运行状态**：这条路
    认不出东西时只是不动，不暂停。暂停的代价是整条挂机断掉，而收益只是一次邀请。
    """

    def __init__(self, *, clock=None, daily_progress=None, stamina=None) -> None:
        import time

        self._clock = clock or time.monotonic
        #: 当日局数计数器（鸭子类型，只要求 `reached_limit` 与 `describe()`）。
        self._daily_progress = daily_progress
        #: 体力计数器（`policy.stamina_policy.StaminaTracker`）。`None` = 不设闸。
        #:
        #: 接邀请同样进副本、同样扣体力，所以它与「今日局数已满」是**同类**
        #: 的第二条：都是「这一轮别接了」。漏掉这条的话，「体力不够就不打」
        #: 会从侧门漏掉——而且邀请限时，接了却进不去等于白点。
        self._stamina = stamina
        self._attempts = 0
        self._gave_up_at: float | None = None
        self._state_version = 0

    @property
    def attempts(self) -> int:
        return self._attempts

    def step(
        self, state: str, confidence: float, *, snapshot: InviteSnapshot | None
    ) -> ActionIntent | None:
        if self._resting():
            return None

        action = next_invite_action(
            state=state,
            snapshot=snapshot,
            attempts=self._attempts,
            daily_limit_reached=self._limit_reached(),
        )
        if action is None:
            if snapshot is not None and snapshot.widget_present:
                # 有挂件却什么都不做，只可能是次数用完了——记下来并开始歇。
                self._give_up()
            return None

        point = self._point_for(action, snapshot)
        if point is None:
            return None

        if action is InviteAction.ACCEPT:
            # **必须说出来**：本期不按难度筛选，接的是列表里第一条，所以可能被
            # 拉进没勾的层。静默跳过一个有后果的决定是本项目一直在防的失效模式。
            logger.info(
                "接受战斗邀请（列表第一条）——本期不按难度筛选，可能进到没勾的层"
            )
        elif action is InviteAction.CLOSE:
            logger.info("关掉战斗邀请弹框：%s", self._close_reason())
            self._give_up()

        self._state_version += 1
        return ActionIntent(
            action=_ACTION_NAMES[action],
            kind=ActionKind.CLICK_AT,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
            point=point,
        )

    def notify_result(self, intent: ActionIntent | None, outcome: ActionOutcome) -> None:
        """回填执行结果。**次数跟随执行结果，不跟随意图产生。**"""
        if intent is None or outcome not in _COUNTED_OUTCOMES:
            return
        if intent.action == ACTION_CLOSE_BATTLE_INVITE:
            return
        self._attempts += 1

    def reset_round(self) -> None:
        """重开一轮：次数清零、不再歇着。"""
        self._attempts = 0
        self._gave_up_at = None

    # ------------------------------------------------------------------ 内部

    def _limit_reached(self) -> bool:
        """这一轮该不该收手。两条并列：今日局数已满，或体力不够开一局。"""
        return self._daily_limit_reached() or self._stamina_short()

    def _daily_limit_reached(self) -> bool:
        return bool(
            self._daily_progress is not None and self._daily_progress.reached_limit
        )

    def _stamina_short(self) -> bool:
        return self._stamina is not None and not self._stamina.verdict().can_match

    def _resting(self) -> bool:
        if self._gave_up_at is None:
            return False
        if self._clock() - self._gave_up_at < INVITE_RETRY_SECONDS:
            return True
        self.reset_round()
        return False

    def _give_up(self) -> None:
        if self._gave_up_at is not None:
            return
        self._gave_up_at = self._clock()
        logger.info(
            "这一轮邀请点了 %s 下仍没进队，先放下，%.0f 秒后再看——"
            "多半是队伍已满或邀请过期",
            self._attempts,
            INVITE_RETRY_SECONDS,
        )

    def _close_reason(self) -> str:
        # 两条都会让 `_limit_reached` 成立，但要说清楚是**哪一条**——
        # 「今日打满了」与「体力不够」要采取的行动完全不同（一个等明天、
        # 一个等几十分钟），共用一句话等于把排查引向错误方向。
        if self._daily_limit_reached():
            return f"今日已完成 {self._daily_progress.describe()} 局，达到上限"
        if self._stamina_short():
            verdict = self._stamina.verdict()
            return (
                f"体力只剩 {verdict.points} 点，打一局要 20 点，"
                f"还差 {verdict.missing} 点（约 {verdict.wait_seconds // 60} 分钟）"
            )
        if self._attempts >= MAX_INVITE_ATTEMPTS:
            return f"点了 {self._attempts} 下仍停在这一页"
        return "列表里一条邀请都没有"

    @staticmethod
    def _point_for(action: InviteAction, snapshot: InviteSnapshot | None):
        if snapshot is None:
            return None
        if action is InviteAction.OPEN_DIALOG:
            return snapshot.widget_point
        if action is InviteAction.ACCEPT:
            return snapshot.accept_points[0] if snapshot.accept_points else None
        return snapshot.close_point
