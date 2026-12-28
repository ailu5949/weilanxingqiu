# -*- coding: utf-8 -*-
"""杂项任务·擂鼓招募（使用者 2026-12-28：一直招到招募券不足）。

    首页 --商城--> 商城页 --擂鼓招募--> 招募动画 --> 「累计获得」
    「累计获得」--擂鼓招募--> 招募动画 …；券不足：点空白处关掉 → 商城页点「返回」→ 首页

一次运行只做这一趟，做完其余功能照常。**花的是招募券，所以读不出券数就不点**。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import (
    ACTION_UNKNOWN_EDGE_BLANK,
    ActionIntent,
    ActionKind,
    ActionOutcome,
)
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, ACTION_NAV_TERRITORY
from wechat_helper.drum_detector import DrumSnapshot
from wechat_helper.page_signatures import UNKNOWN_STATE

logger = logging.getLogger(__name__)

STATE_SHOP = "SHOP_RECRUIT"
STATE_ANIMATION = "DRUM_ANIMATION"
STATE_RESULT = "DRUM_RESULT"
#: 只有本引擎认得的页面。没开这个功能时也归它（关弹窗、退回首页）。
DRUM_STATES = frozenset({STATE_SHOP, STATE_ANIMATION, STATE_RESULT})
#: 开着时从这几页过去招募；后两页靠左下返回箭头退到领地页。
ENTRY_STATES = frozenset({"HOME", "MAIN_CITY", "COOP_IDLE", "TEAM_LOBBY_EMPTY"})

ACTION_OPEN_SHOP = "首页商城入口"
ACTION_LEAVE_SHOP = "商城返回按钮"
ACTION_DRUM = "擂鼓招募按钮"
ACTION_DRUM_AGAIN = "结果页擂鼓招募按钮"
ACTION_CLOSE_RESULT = "招募结果关闭空白处"
#: 要在 `runner.build` 登记坐标的动作。
DRUM_ACTIONS = (
    ACTION_OPEN_SHOP, ACTION_LEAVE_SHOP, ACTION_DRUM, ACTION_DRUM_AGAIN, ACTION_CLOSE_RESULT,
)
#: 路由判「同一页连点」时退一步点哪里。
ESCAPE_ACTIONS = {STATE_SHOP: ACTION_LEAVE_SHOP, STATE_RESULT: ACTION_CLOSE_RESULT}

#: 真正点出去之后这么久内不再点，等页面切换。
CLICK_SETTLE_SECONDS = 3.0
#: 点了擂鼓招募却没出动画，连着几下就收手。
MAX_FRUITLESS_CLICKS = 3
#: 券数连着几帧读不出就收手。
MAX_UNREADABLE_FRAMES = 3
#: 招募途中的过场（飞卡、弹道具）认不出是常态，先安静等这么久，之后才点上边缘空白。
UNKNOWN_CLICK_SECONDS = 20.0
#: 点过空白仍认不出，从头算起到这个时长就暂停。
UNKNOWN_PAUSE_SECONDS = 45.0
MAX_EDGE_CLICKS = 2


class DrumRecruitEngine:
    def __init__(self, *, enabled: bool, min_confidence: float = 0.88,
                 clock=time.monotonic) -> None:
        self.enabled = enabled
        self._min_confidence = min_confidence
        self._clock = clock
        self._state = ""
        self._state_version = 0
        self.reset_run()

    def reset_run(self) -> None:
        #: 不再招了（券不足或收手），正在往首页退。
        self.done = False
        #: 已经退回首页／领地页，这一趟彻底结束。
        self._finished = False
        self._clicked_at: float | None = None
        self.clicks_without_progress = 0
        self._unreadable = 0
        #: 最后一个认得出的页面；是招募这几页时，接着认不出的画面归本引擎。
        self._last_page = ""
        self._unknown_since: float | None = None
        self._edge_clicks = 0
        #: 过场久到该暂停了，由路由取走。
        self.stuck = False

    @property
    def expects_unknown(self) -> bool:
        return self.active and self._last_page in DRUM_STATES

    @property
    def active(self) -> bool:
        return self.enabled and not self._finished

    @property
    def current_state(self) -> str:
        return self._state

    @property
    def state_version(self) -> int:
        return self._state_version

    def finish(self, reason: str) -> None:
        if not self.done:
            logger.info("擂鼓招募做完了：%s", reason)
        self.done = True

    def observe(self, state: str) -> None:
        if state != UNKNOWN_STATE:
            self._last_page = state
            self._unknown_since = None
            self._edge_clicks = 0
        if self.done and state in ("HOME", "MAIN_CITY"):
            self._finished = True

    def step(self, state: str, confidence: float,
             page: DrumSnapshot | None = None) -> ActionIntent | None:
        previous = self._state
        if state != self._state:
            self._state = state
            self._state_version += 1
        self.observe(state)
        if state == UNKNOWN_STATE:
            # 点完画面变了，说明那一下起了作用。
            self.clicks_without_progress = 0
            return self._wait_unknown()
        if state == STATE_ANIMATION or (state == STATE_RESULT and previous == STATE_SHOP):
            self.clicks_without_progress = 0
        if confidence < self._min_confidence:
            return None
        if self._clicked_at is not None and self._clock() - self._clicked_at < CLICK_SETTLE_SECONDS:
            return None

        recruiting = self.enabled and not self.done
        if state == STATE_SHOP or state == STATE_RESULT:
            if recruiting:
                decided = self._recruit(state, confidence, page)
                if decided is not None or not self.done:
                    return decided
            return self._click(ESCAPE_ACTIONS[state], state, confidence)
        if not recruiting:
            return None
        if state == "HOME":
            return self._click(ACTION_OPEN_SHOP, state, confidence)
        if state == "MAIN_CITY":
            return self._click(ACTION_NAV_TERRITORY, state, confidence)
        if state in ENTRY_STATES:
            return self._click(ACTION_BACK_ARROW, state, confidence)
        return None

    def _wait_unknown(self) -> ActionIntent | None:
        now = self._clock()
        if self._unknown_since is None:
            self._unknown_since = now
        waited = now - self._unknown_since
        if waited >= UNKNOWN_PAUSE_SECONDS:
            # 清掉起点：人处理完再按开始时重新计时。
            self._unknown_since = None
            self._edge_clicks = 0
            self.stuck = True
            return None
        settled = self._clicked_at is None or now - self._clicked_at >= CLICK_SETTLE_SECONDS
        if waited >= UNKNOWN_CLICK_SECONDS and self._edge_clicks < MAX_EDGE_CLICKS and settled:
            return self._click(ACTION_UNKNOWN_EDGE_BLANK, UNKNOWN_STATE, 0.0)
        return None

    def _recruit(self, state: str, confidence: float,
                 page: DrumSnapshot | None) -> ActionIntent | None:
        """这一帧招不招。返回 ``None`` 且 `done` 没置位 = 再等一帧。"""
        enough = page.enough if page is not None else None
        if enough is None:
            self._unreadable += 1
            if self._unreadable >= MAX_UNREADABLE_FRAMES:
                logger.warning("招募券数读不出，不盲点")
                self.finish("招募券数读不出")
            return None
        self._unreadable = 0
        if not enough:
            self.finish("招募券不足 10 张")
            return None
        if self.clicks_without_progress >= MAX_FRUITLESS_CLICKS:
            logger.warning("点了 %d 下擂鼓招募都没开始招募", self.clicks_without_progress)
            self.finish("点了没反应")
            return None
        action = ACTION_DRUM if state == STATE_SHOP else ACTION_DRUM_AGAIN
        return self._click(action, state, confidence)

    def _click(self, action: str, state: str, confidence: float) -> ActionIntent:
        return ActionIntent(
            action=action, kind=ActionKind.CLICK, state=state,
            state_version=self._state_version, confidence=confidence,
        )

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        self._clicked_at = self._clock()
        if intent.action == ACTION_UNKNOWN_EDGE_BLANK:
            self._edge_clicks += 1
        if intent.action in (ACTION_DRUM, ACTION_DRUM_AGAIN):
            self.clicks_without_progress += 1
