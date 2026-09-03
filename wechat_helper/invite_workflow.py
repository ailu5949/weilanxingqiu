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
    pick_invite_row,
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

#: 这台引擎认领的页面——**只有弹框那一页**。
#:
#: 挂件是浮层，能盖在任意非战斗页面上（连 `UNKNOWN` 都检测，那是一次有意的破例），
#: 所以「挂件在哪些页面上工作」不是页面归属；真正只有它才处理得了的是弹框自己。
#: 少了这一条，`engine_router` 的孤儿判定会把 `BATTLE_INVITE_DIALOG` 判成没有主人。
INVITE_STATES = frozenset({"BATTLE_INVITE_DIALOG"})

#: 「这一页怎么退出去」——**只给 `engine_router` 的孤儿自愈用**，理由见
#: `team_workflow.ESCAPE_ACTIONS` 上方那段。关掉一个没打算接的邀请没有代价：
#: 邀请本来就限时，接不接是使用者在配置里拍板的事。
ESCAPE_ACTIONS = {"BATTLE_INVITE_DIALOG": ACTION_CLOSE_BATTLE_INVITE}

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

    def __init__(
        self, *, clock=None, daily_progress=None, stamina=None, wanted_layers=()
    ) -> None:
        import time

        self._clock = clock or time.monotonic
        #: 只接这几层的邀请。**复用队员那份难度层名单**（使用者拍板）——接邀请
        #: 就是以队员身份开打，另配一份的话两份不一致时没有任何提示。
        #:
        #: 空 = 不限难度，接第一条。与队员路线「勾了 `[]` 就是我要不限」同一条。
        self._wanted_layers = tuple(wanted_layers)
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
        #: 「被外部条件挡着」这件事说过没有，存的是那句理由本身。
        #:
        #: 存理由而不是布尔，是为了让**理由变了要重新说**：从「体力不够」变成
        #: 「今日局数满」是两件事，共用一个已说过标记会把后一条整个吞掉。
        self._holding_reason: str | None = None

    @property
    def attempts(self) -> int:
        return self._attempts

    def step(
        self, state: str, confidence: float, *, snapshot: InviteSnapshot | None
    ) -> ActionIntent | None:
        if self._resting():
            return None

        limit_reached = self._limit_reached()
        if not limit_reached:
            # 挡住它的条件解除了（体力回满、跨天）。下次再被挡住时重新说一遍。
            self._holding_reason = None

        action = next_invite_action(
            state=state,
            snapshot=snapshot,
            attempts=self._attempts,
            daily_limit_reached=limit_reached,
            wanted_layers=self._wanted_layers,
        )
        if action is None:
            if snapshot is not None and snapshot.widget_present:
                # 有挂件却什么都不做，只有两种可能，**说法完全不同**：
                if limit_reached:
                    # 一、外部条件挡着（体力不够 / 今日局数满）。这**不是**
                    # 「点了没反应」——一下都没点过。而且它要等几十分钟甚至
                    # 到明天，套上「60 秒后再看」那句话等于每分钟喊一次
                    # 「多半是队伍已满」，而真实原因一个字都没有（实机
                    # 2026-08-09 19:52~20:14 就是这样，连喊了七次）。
                    self._hold_once()
                else:
                    # 二、这一轮点满了预算还停在原地。那才是「先放下歇一会儿」。
                    self._give_up()
            return None

        point = self._point_for(action, snapshot)
        if point is None:
            return None

        if action is InviteAction.ACCEPT:
            # **接的是哪一层要说出来。** 这是一个有后果的决定（这一局就打那层），
            # 而「筛选到底生没生效」光看动作是分不出来的。
            logger.info("接受战斗邀请：%s", self._accept_reason(snapshot))
        elif action is InviteAction.CLOSE:
            filtered = self._no_wanted_layer_reason(snapshot)
            logger.info("关掉战斗邀请弹框：%s", filtered or self._close_reason())
            # 理由刚说完，`_give_up` 别再用它自己那句去重复一遍。
            self._give_up(quiet=True)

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

    def _hold_once(self) -> None:
        """外部条件挡着，说一次就够。

        **不设 60 秒重试计时器**：那个计时器是给「点了没反应」用的（列表几秒
        刷新一轮，值得再试），而体力要几十分钟、局数要到明天，重试只是把同一句
        话再喊一遍。这里等的是条件自己变，而条件一变 `_holding_reason` 就清掉，
        下次被挡住会重新说。
        """
        reason = self._close_reason()
        if reason == self._holding_reason:
            return
        self._holding_reason = reason
        logger.info("有人邀请，但这一轮不接：%s", reason)

    def _give_up(self, *, quiet: bool = False) -> None:
        """这一轮点满了预算，歇一会儿再来。

        `quiet` 给「刚刚已经把理由说过一遍」的调用方用（关弹框那条支路）——
        同一件事说两遍，第二遍还用的是一句**猜出来的**理由，比不说更糟。
        """
        if self._gave_up_at is not None:
            return
        self._gave_up_at = self._clock()
        if quiet:
            return
        logger.info(
            "这一轮邀请点了 %s 下仍没进队，先放下，%.0f 秒后再看：%s",
            self._attempts,
            INVITE_RETRY_SECONDS,
            self._close_reason(),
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

    def _no_wanted_layer_reason(self, snapshot: InviteSnapshot | None) -> str | None:
        """「有邀请，但没有一条是勾了的层」——这一条要单独说。

        与「一条都没有」共用一句话的话，「筛选把它们全筛掉了」会被读成「没人
        邀请我」，而这两件事要采取的行动完全相反（一个是放宽勾选，一个是等）。
        """
        if snapshot is None or not snapshot.accept_points or not self._wanted_layers:
            return None
        if pick_invite_row(snapshot=snapshot, wanted=self._wanted_layers) is not None:
            return None
        seen = "、".join(layer or "读不出" for layer in snapshot.layers) or "读不出"
        return f"这一屏 {len(snapshot.accept_points)} 条都不在勾选的层里（看见 {seen}）"

    def _accept_reason(self, snapshot: InviteSnapshot | None) -> str:
        row = pick_invite_row(snapshot=snapshot, wanted=self._wanted_layers)
        if not self._wanted_layers:
            return "一层都没勾 = 不限难度，接列表第一条"
        layer = snapshot.layers[row] if snapshot and row is not None else None
        return f"第 {row + 1} 条是「{layer}」，在勾选的层里" if row is not None else "？"

    def _point_for(self, action: InviteAction, snapshot: InviteSnapshot | None):
        if snapshot is None:
            return None
        if action is InviteAction.OPEN_DIALOG:
            return snapshot.widget_point
        if action is InviteAction.ACCEPT:
            # **下标必须与 `next_invite_action` 用的是同一个**，所以两边调同一个
            # 纯函数。各算各的话，「判定接得了」与「点哪一条」会在筛选生效的那天
            # 悄悄错位——而错位的结果正是「接了一条被筛掉的」。
            row = pick_invite_row(snapshot=snapshot, wanted=self._wanted_layers)
            if row is None or row >= len(snapshot.accept_points):
                return None
            return snapshot.accept_points[row]
        return snapshot.close_point
