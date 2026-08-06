# -*- coding: utf-8 -*-
"""Task 6 的单元测试：队友加入检测与发起挑战前的资源保护。

分两层：

1. ``wechat_helper.policy.team_policy`` 纯逻辑层——只接收"视觉层已经产出的
   组队大厅快照"（右侧＋邀请占位/玩家卡片/请离按钮是否可见、挑战按钮是否
   可用、剩余挑战票券数量），输出"队友是否已加入"与"能否发起挑战"的决策，
   完全不含任何图像识别代码，因此可以无图测试；
2. ``wechat_helper.team_workflow.TeamWorkflowEngine`` 对 ``TEAM_READY``
   状态的处理——把上述决策接到状态机上，只产生 ``ActionIntent``，
   真正是否点击仍由 ``ActionExecutor`` 门控。

对应 brief 的三条要求：

- 右侧从"＋邀请"变成玩家卡片且"请离"按钮出现后，认定队友加入（进入
  可挑战状态）；
- 票券不足（或票券数量无法识别）时禁止挑战，暂停并记录原因，绝不消耗
  下一张挑战票；
- 不按昵称筛选队友，任何昵称（含空昵称、表情、超长昵称）都接受。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.policy.team_policy import (
    ChallengeDecision,
    TeamLobbySnapshot,
    decide_challenge,
    is_teammate_joined,
)
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine


def _joined_lobby(**overrides) -> TeamLobbySnapshot:
    """构造一个"队友已加入且可以挑战"的快照，便于逐项覆盖单个字段。"""
    defaults = dict(
        invite_placeholder_visible=False,
        teammate_card_visible=True,
        kick_button_visible=True,
        challenge_button_enabled=True,
        challenge_tickets=3,
    )
    defaults.update(overrides)
    return TeamLobbySnapshot(**defaults)


def _running_controller() -> RuntimeController:
    controller = RuntimeController()
    controller.start()
    return controller


def _build_engine(
    *,
    controller: RuntimeController | None = None,
    min_confidence: float = 0.88,
) -> tuple[TeamWorkflowEngine, RuntimeController]:
    controller = controller or _running_controller()
    engine = TeamWorkflowEngine(controller=controller, min_confidence=min_confidence)
    return engine, controller


class TeammateJoinDetectionTests(unittest.TestCase):
    def test_card_and_kick_button_without_placeholder_means_joined(self):
        self.assertTrue(is_teammate_joined(_joined_lobby()))

    def test_invite_placeholder_still_visible_means_not_joined(self):
        snapshot = _joined_lobby(invite_placeholder_visible=True)

        self.assertFalse(is_teammate_joined(snapshot))

    def test_missing_teammate_card_does_not_block(self):
        """队友卡片没有区分力（实测无队友 0.744 > 有队友 0.730），已移出判据。

        详见 :class:`SignalDiscriminationTests`。原先这条断言的是「认不出
        队友卡片就算没加入」，实机结果表明那正是卡死的原因。
        """
        snapshot = _joined_lobby(teammate_card_visible=False)

        self.assertTrue(is_teammate_joined(snapshot))

    def test_missing_kick_button_means_not_joined(self):
        snapshot = _joined_lobby(kick_button_visible=False)

        self.assertFalse(is_teammate_joined(snapshot))

    def test_empty_lobby_is_not_joined(self):
        snapshot = TeamLobbySnapshot(
            invite_placeholder_visible=True,
            teammate_card_visible=False,
            kick_button_visible=False,
            challenge_button_enabled=False,
            challenge_tickets=3,
        )

        self.assertFalse(is_teammate_joined(snapshot))


class AnyNicknameAcceptedTests(unittest.TestCase):
    """不按昵称筛选队友：昵称只作为日志信息，绝不参与任何决策。"""

    NICKNAMES = ["", "路人甲", "Player123", "🐟🐟🐟", "很长的昵称" * 20, "   "]

    def test_any_nickname_is_accepted_as_joined(self):
        for nickname in self.NICKNAMES:
            with self.subTest(nickname=nickname):
                snapshot = _joined_lobby(teammate_nickname=nickname)

                self.assertTrue(is_teammate_joined(snapshot))

    def test_nickname_does_not_change_challenge_decision(self):
        for nickname in self.NICKNAMES:
            with self.subTest(nickname=nickname):
                snapshot = _joined_lobby(teammate_nickname=nickname)

                self.assertEqual(decide_challenge(snapshot), ChallengeDecision.CHALLENGE)


class ChallengeTicketGuardTests(unittest.TestCase):
    def test_joined_lobby_with_tickets_allows_challenge(self):
        self.assertEqual(decide_challenge(_joined_lobby()), ChallengeDecision.CHALLENGE)

    def test_zero_tickets_forbids_challenge(self):
        snapshot = _joined_lobby(challenge_tickets=0)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.PAUSE_NO_TICKET)

    def test_negative_ticket_count_forbids_challenge(self):
        snapshot = _joined_lobby(challenge_tickets=-1)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.PAUSE_NO_TICKET)

    def test_unrecognized_ticket_count_forbids_challenge(self):
        """票券数字未识别（None）时无法确认"大于零"，必须暂停而不是盲点。"""
        snapshot = _joined_lobby(challenge_tickets=None)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.PAUSE_TICKET_UNKNOWN)

    def test_ticket_guard_takes_precedence_over_waiting_for_teammate(self):
        """没有票券时不必空等队友——直接暂停交由人工处理。"""
        snapshot = _joined_lobby(
            invite_placeholder_visible=True,
            teammate_card_visible=False,
            kick_button_visible=False,
            challenge_tickets=0,
        )

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.PAUSE_NO_TICKET)


class ChallengeWaitingTests(unittest.TestCase):
    def test_teammate_not_joined_waits(self):
        snapshot = _joined_lobby(teammate_card_visible=False, kick_button_visible=False)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.WAIT)

    def test_挑战按钮是灰的就等着(self):
        """**这条曾经是反过来的**，理由是「挑战按钮在有无队友时分数完全相同」。

        那是它还走模板匹配的时候——匹配在灰度上做，而 TM_CCOEFF_NORMED 对亮度
        线性变化免疫，金按钮与灰按钮在它眼里几乎一样。改判颜色之后（可点金
        0.903~0.917 / 灰 0.000，两者互斥），它测的就是「能不能点」了。

        彩虹层非要这道闸不可：队员没点「准备」之前按钮是灰的，点了没有任何反应，
        而这个动作没有点击预算，会一直点下去。
        """
        snapshot = _joined_lobby(challenge_button_enabled=False)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.WAIT)


class TeamReadyEngineTests(unittest.TestCase):
    def test_team_ready_with_joined_lobby_produces_challenge_intent(self):
        engine, _controller = _build_engine()

        intent = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())

        self.assertIsInstance(intent, ActionIntent)
        self.assertEqual(intent.action, "挑战按钮")
        self.assertEqual(intent.kind, ActionKind.CLICK)
        self.assertEqual(intent.state, "TEAM_READY")

    def test_challenge_is_not_repeated_after_successful_execution(self):
        engine, _controller = _build_engine()
        first = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())
        engine.notify_result(first, ActionOutcome.EXECUTED)

        second = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())

        self.assertIsNone(second)
        self.assertTrue(engine.session.challenge_started)

    def test_rejected_challenge_is_retried_on_next_tick(self):
        engine, _controller = _build_engine()
        first = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())
        engine.notify_result(first, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        retry = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())

        self.assertEqual(retry.action, "挑战按钮")
        self.assertFalse(engine.session.challenge_started)

    def test_zero_tickets_pauses_controller_and_records_reason(self):
        engine, controller = _build_engine()

        intent = engine.step(
            "TEAM_READY", confidence=0.95, lobby=_joined_lobby(challenge_tickets=0)
        )

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_no_challenge_ticket")

    def test_unknown_ticket_count_pauses_with_distinct_reason(self):
        engine, controller = _build_engine()

        intent = engine.step(
            "TEAM_READY", confidence=0.95, lobby=_joined_lobby(challenge_tickets=None)
        )

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_ticket_unknown")

    def test_waiting_for_teammate_produces_no_intent_and_keeps_running(self):
        engine, controller = _build_engine()

        intent = engine.step(
            "TEAM_READY",
            confidence=0.95,
            lobby=_joined_lobby(teammate_card_visible=False, kick_button_visible=False),
        )

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.RUNNING)

    def test_missing_lobby_snapshot_pauses_instead_of_clicking(self):
        """没有大厅快照就无法确认队友与票券，必须暂停而不是静默空转。"""
        engine, controller = _build_engine()

        intent = engine.step("TEAM_READY", confidence=0.95)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_team_snapshot_missing")

    def test_new_round_resets_challenge_started_flag(self):
        engine, _controller = _build_engine()
        first = engine.step("TEAM_READY", confidence=0.95, lobby=_joined_lobby())
        engine.notify_result(first, ActionOutcome.EXECUTED)
        self.assertTrue(engine.session.challenge_started)

        engine.step("MAIN_CITY", confidence=0.95)

        self.assertFalse(engine.session.challenge_started)

    def test_low_confidence_team_ready_pauses_without_challenging(self):
        engine, controller = _build_engine(min_confidence=0.88)

        intent = engine.step("TEAM_READY", confidence=0.5, lobby=_joined_lobby())

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_low_confidence")


if __name__ == "__main__":
    unittest.main()


class SignalDiscriminationTests(unittest.TestCase):
    """判定「队友已加入」只能依据**真正有区分力**的信号。

    实机拿到一对完美的标定样本——同一台机器、同一分辨率、有队友和没队友
    各一张——量出来的结果推翻了原先的判据：

    =========  ================  ================  ========
    信号        有队友             无队友             可分性
    =========  ================  ================  ========
    邀请占位     0.000~0.138       0.826~1.000       极好（反向）
    请离按钮     0.849~1.000       0.000~0.354       +0.495
    队友卡片     0.730~1.000       0.233~**0.744**   -0.014
    挑战按钮     0.657~1.000       0.657~1.000       完全重叠
    =========  ================  ================  ========

    「队友卡片」在**没有队友时反而更高**——它取的是队友槽左边缘，而空着的
    「＋邀请」卡在那一条上长得几乎一样，区分不了。
    「挑战按钮」两种情况分数完全相同——挑战按钮本来就一直在，它根本不是
    「队友来了」的信号。

    留着这两个只会让判定永远不通过（实机就卡在这里，队友都进来了还在等）。
    真正能判的两个恰好语义也最直接：**请离按钮只在有人可踢时出现**，
    **邀请占位在位置被填满时消失**。
    """

    def _snapshot(self, **overrides):
        defaults = dict(
            invite_placeholder_visible=False,
            teammate_card_visible=True,
            kick_button_visible=True,
            challenge_button_enabled=True,
            challenge_tickets=25,
        )
        defaults.update(overrides)
        return TeamLobbySnapshot(**defaults)

    def test_kick_button_and_empty_slot_are_enough(self):
        """队友卡片认不出来时，仅凭请离按钮 + 邀请占位消失也应判定已加入。"""
        snapshot = self._snapshot(teammate_card_visible=False)

        self.assertTrue(is_teammate_joined(snapshot))

    def test_kick_button_alone_is_not_enough_when_the_slot_is_still_empty(self):
        """邀请占位还在说明位置没被填上，此时不能算已加入。"""
        snapshot = self._snapshot(invite_placeholder_visible=True)

        self.assertFalse(is_teammate_joined(snapshot))

    def test_no_kick_button_means_nobody_to_kick(self):
        snapshot = self._snapshot(kick_button_visible=False)

        self.assertFalse(is_teammate_joined(snapshot))

    def test_挑战按钮是灰的就不放行(self):
        """信号从模板换成颜色之后，它测的是「能不能点」——见上面那条的说明。"""
        snapshot = self._snapshot(challenge_button_enabled=False)

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.WAIT)
