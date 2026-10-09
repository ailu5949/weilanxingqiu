# -*- coding: utf-8 -*-
"""被顶号之后重新登录：确定 → 关公告 → 点「进入游戏」。只产生 `ActionIntent`。

流程（使用者 2026-10-09 给的三张截图）：

    KICKED_OFFLINE      「当前角色已经在别处登录，你被迫下线。」 --等够 N 分钟，点确定-->
    LOGIN_ANNOUNCEMENT  登录页自动弹出的「公告」               --点顶部空白处-->
    LOGIN_PAGE          登录页                                 --点「进入游戏」-->  等 5~10 秒进游戏

**「进入游戏」的图案随活动变，但位置相对画面是固定的**，所以不认图案：认出登录页
（协议条、右侧图标、适龄标——全是不随活动变的壳）就点那个固定位置，没进去再点，
最多 `MAX_ENTER_CLICKS` 下（使用者：「可以多点两下」）。

没开「顶号重连」时，这三页**不静默**：暂停并说明原因。认得出、却没有任何动作也没有
暂停，就是「认得出却没人管」那个黑洞。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.policy.relogin_policy import ReloginSettings

logger = logging.getLogger(__name__)

STATE_KICKED = "KICKED_OFFLINE"
STATE_ANNOUNCEMENT = "LOGIN_ANNOUNCEMENT"
STATE_LOGIN = "LOGIN_PAGE"
#: 本模块认领的页面。**孤儿判定的依据之一**，只能有这一份。
RELOGIN_STATES = frozenset({STATE_KICKED, STATE_ANNOUNCEMENT, STATE_LOGIN})

ACTION_CONFIRM_KICKED = "顶号确定"
ACTION_CLOSE_ANNOUNCEMENT = "登录公告关闭空白处"
ACTION_ENTER_GAME = "登录进入游戏"
RELOGIN_ACTIONS = frozenset(
    {ACTION_CONFIRM_KICKED, ACTION_CLOSE_ANNOUNCEMENT, ACTION_ENTER_GAME}
)

#: 公告弹框最多点几下空白处。点不掉就是坐标或签名有问题，别一直点。
MAX_ANNOUNCEMENT_CLICKS = 6
#: 「进入游戏」最多点几下（含第一下）。点完要等 5~10 秒才进得去，所以两下之间隔 8 秒。
MAX_ENTER_CLICKS = 3
ENTER_WAIT_SECONDS = 8.0



class ReloginEngine:
    def __init__(self, *, controller=None, settings: ReloginSettings | None = None,
                 clock=time.monotonic) -> None:
        self._controller = controller
        self._settings = settings or ReloginSettings()
        self._clock = clock
        self._state_version = 0
        self._reset()

    def _reset(self) -> None:
        self._kicked_at: float | None = None
        self._wait_said = False
        self._announce_clicks = 0
        self._enter_clicks = 0
        self._last_enter_at: float | None = None

    def idle(self, state: str) -> None:
        """这一帧不在登录相关页面：认得出的别的页面说明已经回到游戏里，清掉。
        认不出（页面切换途中）不清——否则等待计时会被一帧闪烁重置。"""
        from wechat_helper.page_signatures import UNKNOWN_STATE

        if state != UNKNOWN_STATE and state not in RELOGIN_STATES:
            self._reset()

    def step(self, state: str, confidence: float) -> ActionIntent | None:
        if state not in RELOGIN_STATES:
            return None
        if not self._settings.enabled:
            logger.warning(
                "被别处登录顶下线了，而「顶号重连」没开——先暂停，要自动顶回去请在基本页打开它"
            )
            if self._controller is not None:
                self._controller.pause("pause_relogin_off")
            return None
        now = self._clock()
        if state == STATE_KICKED:
            if self._kicked_at is None:
                self._kicked_at = now
                logger.warning(
                    "被别处登录顶下线了，%s 分钟后自动重新登录", self._settings.wait_minutes
                )
            if now - self._kicked_at < self._settings.wait_minutes * 60:
                return None
            return self._intent(ACTION_CONFIRM_KICKED, state, confidence)
        if state == STATE_ANNOUNCEMENT:
            if self._announce_clicks >= MAX_ANNOUNCEMENT_CLICKS:
                return None
            return self._intent(ACTION_CLOSE_ANNOUNCEMENT, state, confidence)
        # 登录页
        if self._enter_clicks >= MAX_ENTER_CLICKS:
            if (
                self._last_enter_at is not None
                and now - self._last_enter_at >= ENTER_WAIT_SECONDS
            ):
                logger.warning("点了 %s 下「进入游戏」仍停在登录页", self._enter_clicks)
                if self._controller is not None:
                    self._controller.pause("pause_relogin_failed")
            return None
        if self._last_enter_at is not None and now - self._last_enter_at < ENTER_WAIT_SECONDS:
            return None
        return self._intent(ACTION_ENTER_GAME, state, confidence)

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """次数跟随执行结果：门控拒绝的那一下根本没发出去。"""
        if outcome is not ActionOutcome.EXECUTED:
            return
        if intent.action == ACTION_CONFIRM_KICKED:
            logger.info("已点「确定」，等登录页出来")
        elif intent.action == ACTION_CLOSE_ANNOUNCEMENT:
            self._announce_clicks += 1
        elif intent.action == ACTION_ENTER_GAME:
            self._enter_clicks += 1
            self._last_enter_at = self._clock()
            logger.info("已点「进入游戏」（第 %s 下），等 %.0f 秒", self._enter_clicks, ENTER_WAIT_SECONDS)

    def _intent(self, action: str, state: str, confidence: float) -> ActionIntent:
        self._state_version += 1
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
        )
