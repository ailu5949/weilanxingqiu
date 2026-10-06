# -*- coding: utf-8 -*-
"""点了「挑战」之后队友在开打前退出——别让程序从此不再点（使用者 2026-10-06 23:22）。

实机日志（队长，非彩虹层）::

    23:22:35 发布招募        executed
    23:22:38 挑战按钮        executed      ← 队友进来，点了挑战
    23:22:41 组队邀请入口    executed      ← 队友在开打前退了，回到空大厅，重新邀请
    23:22:46 一键邀请        executed
    23:22:48 邀请弹窗关闭    executed
    23:23:04 已暂停：你按了暂停              ← 新队友已进来，程序一动不动

病根：`_decide_team_ready` 第一行是 `if session.challenge_started: return None`。那个
「本局已点过挑战」的标记点出去就置位，而只在回主城、离开结算页、被请离、主动退队时才清——
**「点了挑战 → 队友退了 → 回到空大厅」哪一种都不是**，标记一直挂着，永远不再点。

两道兜底：

A. **回到空大厅就清**：点过挑战之后页面又回到了空大厅，说明刚才那次没开成。
B. **超时重点**：点了之后页面还停在组队页超过 `CHALLENGE_RETRY_SECONDS`，说明没开成
   （点漏了、队友退了又换了人但没看到空大厅）；最多重试 `MAX_CHALLENGE_RETRIES` 次，
   不然会永远点下去。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.policy.team_policy import TeamLobbySnapshot
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_START_BATTLE,
    CHALLENGE_RETRY_SECONDS,
    MAX_CHALLENGE_RETRIES,
    TeamWorkflowEngine,
)


def _队友已进来(**kw) -> TeamLobbySnapshot:
    d = dict(
        invite_placeholder_visible=False, teammate_card_visible=True, kick_button_visible=True,
        challenge_button_enabled=True, challenge_tickets=3,
    )
    d.update(kw)
    return TeamLobbySnapshot(**d)


def _空大厅() -> TeamLobbySnapshot:
    return TeamLobbySnapshot(
        invite_placeholder_visible=True, teammate_card_visible=False, kick_button_visible=False,
        challenge_button_enabled=False, challenge_tickets=3,
    )


class _钟:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _引擎():
    c = RuntimeController()
    c.start()
    钟 = _钟()
    return TeamWorkflowEngine(controller=c, min_confidence=0.6, clock=钟), c, 钟


def _点挑战(引擎):
    """走到「点出了挑战」为止，并回填执行成功。"""
    意图 = 引擎.step("TEAM_READY", 0.95, _队友已进来())
    assert 意图 is not None and 意图.action == ACTION_START_BATTLE, 意图
    引擎.notify_result(意图, ActionOutcome.EXECUTED)
    return 意图


class A_回到空大厅就清Tests(unittest.TestCase):
    def test_队友开打前退了_新队友进来后要再点(self):
        """就是实机那一段。"""
        e, _c, _t = _引擎()
        _点挑战(e)
        self.assertIsNone(e.step("TEAM_READY", 0.95, _队友已进来()), "刚点完不该马上再点")

        e.step("TEAM_LOBBY_EMPTY", 0.95, _空大厅())          # 队友退了，回到空大厅
        意图 = e.step("TEAM_READY", 0.95, _队友已进来())      # 新队友进来

        self.assertIsNotNone(意图, "回到过空大厅就说明上一次没开成，必须再点")
        self.assertEqual(ACTION_START_BATTLE, 意图.action)

    def test_没回过空大厅就不重复点(self):
        """点完之后停在组队页（正在载入），不能每帧都点一次——那会重复扣票。"""
        e, _c, _t = _引擎()
        _点挑战(e)
        for _ in range(5):
            self.assertIsNone(e.step("TEAM_READY", 0.95, _队友已进来()))

    def test_空大厅只清标记_不动别的幂等标记(self):
        """已发布招募、已一键邀请这些仍按原样走自己的「等不到人就重来一轮」。"""
        e, _c, _t = _引擎()
        e.session.recruit_published = True
        e.session.bulk_invited = True
        _点挑战(e)
        e.step("TEAM_LOBBY_EMPTY", 0.95, _空大厅())

        self.assertFalse(e.session.challenge_started)
        self.assertTrue(e.session.recruit_published)
        self.assertTrue(e.session.bulk_invited)


class B_超时重点Tests(unittest.TestCase):
    def test_点了之后一直停在组队页_超时就再点(self):
        e, _c, t = _引擎()
        _点挑战(e)
        t.t += CHALLENGE_RETRY_SECONDS - 1
        self.assertIsNone(e.step("TEAM_READY", 0.95, _队友已进来()), "还没到时间")

        t.t += 2
        意图 = e.step("TEAM_READY", 0.95, _队友已进来())
        self.assertIsNotNone(意图)
        self.assertEqual(ACTION_START_BATTLE, 意图.action)

    def test_重试有上限_不会永远点下去(self):
        e, _c, t = _引擎()
        _点挑战(e)
        for _ in range(MAX_CHALLENGE_RETRIES):
            t.t += CHALLENGE_RETRY_SECONDS + 1
            意图 = e.step("TEAM_READY", 0.95, _队友已进来())
            self.assertIsNotNone(意图)
            e.notify_result(意图, ActionOutcome.EXECUTED)

        t.t += CHALLENGE_RETRY_SECONDS + 1
        self.assertIsNone(e.step("TEAM_READY", 0.95, _队友已进来()), "点满了就不再点")

    def test_重试仍然过票数闸(self):
        """没票时不能因为「重试」就绕过去——重试走的是同一条路，只是把标记放开。"""
        e, c, t = _引擎()
        _点挑战(e)
        t.t += CHALLENGE_RETRY_SECONDS + 1
        意图 = e.step("TEAM_READY", 0.95, _队友已进来(challenge_tickets=0))

        self.assertIsNone(意图)
        self.assertEqual("pause_no_challenge_ticket", c.last_action)

    def test_门控拒绝的那一下不开始计时(self):
        """没发出去的点击不算「点过」：否则 10 秒后会对一次根本没点的挑战做重试判断。"""
        e, _c, t = _引擎()
        意图 = e.step("TEAM_READY", 0.95, _队友已进来())
        e.notify_result(意图, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        self.assertEqual(ACTION_START_BATTLE, e.step("TEAM_READY", 0.95, _队友已进来()).action)

    def test_新的一局重新开始数(self):
        e, _c, t = _引擎()
        _点挑战(e)
        t.t += CHALLENGE_RETRY_SECONDS + 1
        e.notify_result(e.step("TEAM_READY", 0.95, _队友已进来()), ActionOutcome.EXECUTED)
        self.assertEqual(1, e.session.challenge_retries)

        e.reset_session()
        self.assertEqual(0, e.session.challenge_retries)
        self.assertIsNone(e.session.challenge_clicked_at)


if __name__ == "__main__":
    unittest.main()
