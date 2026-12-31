# -*- coding: utf-8 -*-
"""点了「退队」页面还停在队员等待页。

实机 2026-12-31 14:50~15:03：退队 → 2 秒后又点「准备」→ 3 下没反应 → 退队，空转 113 圈；
12-27 同样转了 417 圈，最后游戏黑屏。日志里「退队」一次都没有生效过。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.pause_reasons import describe_pause_reason
from wechat_helper.policy.member_policy import ReadyButton
from wechat_helper.runtime import RuntimeState
from wechat_helper.team_workflow import (
    ACTION_BACK_ARROW,
    ACTION_LEAVE_TEAM,
    ACTION_PRESS_READY,
    LEAVE_SETTLE_SECONDS,
    MAX_READY_ATTEMPTS,
)

from tests.test_ready_stall_blacklist import _Clock, _engine, _waiting


class 退队没反应Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = _Clock()
        self.engine = _engine(self.clock)

    def _step(self, state: str = "MEMBER_WAITING"):
        return self.engine.step(
            state, 0.95, member_waiting=_waiting(ReadyButton.READY)
        )

    def _click(self, action: str) -> None:
        intent = self._step()
        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, action)
        self.engine.notify_result(intent, ActionOutcome.EXECUTED)

    def _leave_once(self) -> None:
        for _ in range(MAX_READY_ATTEMPTS):
            self._click(ACTION_PRESS_READY)
        self._click(ACTION_LEAVE_TEAM)

    def _wait(self) -> None:
        self.clock.now += LEAVE_SETTLE_SECONDS

    def test_退队之后先等页面换掉_不再点准备(self) -> None:
        self._leave_once()
        self.clock.now += LEAVE_SETTLE_SECONDS - 1
        self.assertIsNone(self._step())
        self.assertFalse(self.engine.leave_stuck)

    def test_还停着就换返回箭头_再试一次退队_最后暂停(self) -> None:
        self._leave_once()
        self._wait()
        self._click(ACTION_BACK_ARROW)
        self.assertTrue(self.engine.leave_stuck)
        self.assertIsNone(self._step())
        self._wait()
        self._click(ACTION_LEAVE_TEAM)
        self._wait()
        self.assertIsNone(self._step())
        self.assertIs(self.engine._controller.state, RuntimeState.PAUSED)  # noqa: SLF001
        self.assertEqual(self.engine._controller.last_action, "pause_leave_team_stuck")  # noqa: SLF001
        self.assertIn("退队", describe_pause_reason("pause_leave_team_stuck"))

    def test_退出去了就从头算(self) -> None:
        self._leave_once()
        self._wait()
        self._step()
        self._step("COOP_IDLE")
        self.assertFalse(self.engine.leave_stuck)
        self._click(ACTION_PRESS_READY)

    def test_认不出的一帧不算退出去(self) -> None:
        self._leave_once()
        self._step("UNKNOWN")
        self.assertIsNone(self._step())

    def test_门控拒绝的退队不起算(self) -> None:
        for _ in range(MAX_READY_ATTEMPTS):
            self._click(ACTION_PRESS_READY)
        intent = self._step()
        self.engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)
        self.assertEqual(self._step().action, ACTION_LEAVE_TEAM)


if __name__ == "__main__":
    unittest.main()
