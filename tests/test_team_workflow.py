# -*- coding: utf-8 -*-
"""``wechat_helper.team_workflow`` 的单元测试。

覆盖 Task 5 的范围：主城 → 合作模式待机 → 组队大厅（空）→ 邀请列表 →
发出邀请完成。``TeamWorkflowEngine`` 本身**不点击**，只根据调用方喂入的
"已确认页面状态"（通常来自 ``WorkflowStateTracker``）产生
:class:`~wechat_helper.actions.ActionIntent`，真正是否点击仍由
``ActionExecutor`` 门控——因此这里全部使用注入的假时钟，不依赖真实
``time.sleep``/``time.monotonic``，也完全不涉及真实鼠标、窗口或截图。

测试要求（对应 brief）：

- 主城状态产生点击「合作模式」意图；
- 待机页产生点击「开始挑战」意图；
- 空队伍产生打开邀请列表意图；
- 邀请列表页发布招募、一键邀请各只**成功执行**一次（幂等标志经
  ``notify_result`` 回填成功结果后才置位；被拒绝或未回填则下一 tick 重试）；
- 两个邀请动作都完成后进入等待，等待超过超时时间后暂停并记录原因；
- 未知页面 / 低置信度一律暂停，不产生点击意图；
- 每局（重新回到主城，或显式调用 ``reset_session``）重置
  ``recruit_published``/``bulk_invited``/``summon_count``/``slot_unlocked``/
  ``upgrade_refresh_used``/``board_snapshot``。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine


class _FakeClock:
    """可手动推进的假时钟，避免测试依赖真实系统时间。"""

    def __init__(self, start: float = 0.0):
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, delta: float) -> None:
        self.value += delta


def _running_controller() -> RuntimeController:
    controller = RuntimeController()
    controller.start()
    return controller


def _publish_and_bulk_invite(engine: TeamWorkflowEngine) -> None:
    """在邀请列表页依次完成「发布招募」「一键邀请」并回填成功结果。"""
    for _ in range(2):
        intent = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(intent, ActionOutcome.EXECUTED)


def _build_engine(
    *,
    controller: RuntimeController | None = None,
    clock: _FakeClock | None = None,
    invite_timeout_seconds: float = 30.0,
    min_confidence: float = 0.88,
    team_mode: TeamMode = TeamMode.CAPTAIN_RECRUIT,
) -> tuple[TeamWorkflowEngine, RuntimeController, _FakeClock]:
    controller = controller or _running_controller()
    clock = clock or _FakeClock()
    engine = TeamWorkflowEngine(
        controller=controller,
        clock=clock,
        invite_timeout_seconds=invite_timeout_seconds,
        min_confidence=min_confidence,
        team_mode=team_mode,
    )
    return engine, controller, clock


class TeamModeTests(unittest.TestCase):
    """组队路线是单选参数，引擎必须显式记录自己在跑哪一条。"""

    def test_defaults_to_captain_recruit_route(self):
        engine, _controller, _clock = _build_engine()

        self.assertIs(engine.team_mode, TeamMode.CAPTAIN_RECRUIT)

    def test_captain_recruit_route_produces_publish_recruit_in_invite_dialog(self):
        engine, _controller, _clock = _build_engine(team_mode=TeamMode.CAPTAIN_RECRUIT)

        intent = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(intent.action, "发布招募")


class HomeRecoveryTests(unittest.TestCase):
    """首页是误操作后的兜底：关掉任何子页面都会回到这里。

    识别到首页时点底部导航的「领地」回到主城，让流程自愈，而不是停在
    未知页面等人工干预。
    """

    def test_home_produces_click_territory_intent(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("HOME", confidence=0.95)

        self.assertEqual(intent.action, "领地按钮")
        self.assertEqual(intent.kind, ActionKind.CLICK)
        self.assertEqual(intent.state, "HOME")

    def test_home_does_not_reset_session_before_reaching_main_city(self):
        """首页只是中转，本局的幂等标记要等真正回到主城才重置。"""
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        self.assertTrue(engine.session.recruit_published)

        engine.step("HOME", confidence=0.95)

        self.assertTrue(engine.session.recruit_published)

    def test_returning_from_home_to_main_city_resets_session(self):
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        engine.step("HOME", confidence=0.95)
        engine.step("MAIN_CITY", confidence=0.95)

        self.assertFalse(engine.session.recruit_published)


class MainCityTests(unittest.TestCase):
    def test_main_city_produces_click_coop_mode_intent(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("MAIN_CITY", confidence=0.99)

        self.assertIsInstance(intent, ActionIntent)
        self.assertEqual(intent.action, "主城合作模式入口")
        self.assertEqual(intent.kind, ActionKind.CLICK)
        self.assertEqual(intent.state, "MAIN_CITY")


class CoopIdleTests(unittest.TestCase):
    def test_coop_idle_produces_click_start_challenge_intent(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("COOP_IDLE", confidence=0.95)

        self.assertEqual(intent.action, "合作模式开始挑战")
        self.assertEqual(intent.kind, ActionKind.CLICK)
        self.assertEqual(intent.state, "COOP_IDLE")


class TeamLobbyEmptyTests(unittest.TestCase):
    def test_empty_team_lobby_produces_click_open_invite_list_intent(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertEqual(intent.action, "组队邀请入口")
        self.assertEqual(intent.kind, ActionKind.CLICK)
        self.assertEqual(intent.state, "TEAM_LOBBY_EMPTY")


class InviteDialogIdempotencyTests(unittest.TestCase):
    def test_recruit_and_bulk_invite_are_each_produced_exactly_once(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        second = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(second, ActionOutcome.EXECUTED)
        third = engine.step("INVITE_DIALOG", confidence=0.95)  # 两个动作都已完成，进入等待

        self.assertEqual(first.action, "发布招募")
        self.assertEqual(second.action, "一键邀请")
        self.assertIsNone(third)
        self.assertTrue(engine.session.recruit_published)
        self.assertTrue(engine.session.bulk_invited)

    def test_repeated_ticks_after_both_done_never_reproduce_recruit_or_bulk_invite(self):
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        second = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(second, ActionOutcome.EXECUTED)

        for _ in range(5):
            intent = engine.step("INVITE_DIALOG", confidence=0.95)
            self.assertIsNone(intent)


class ActionResultConfirmationTests(unittest.TestCase):
    """幂等标志必须等动作执行成功（notify_result）后才置位。

    对应已确认的 bug：旧实现在产生意图的同一时刻就置位
    ``recruit_published``/``bulk_invited``，一旦 ``ActionExecutor`` 拒绝
    该动作（如窗口失焦），标志已永久置位，「发布招募」永远不会重试，
    流程静默漂向邀请超时。
    """

    def test_rejected_recruit_is_retried_on_next_tick(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        self.assertEqual(first.action, "发布招募")
        engine.notify_result(first, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        retry = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(retry.action, "发布招募")
        self.assertFalse(engine.session.recruit_published)

    def test_unnotified_intent_is_retried_on_next_tick(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        retry = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(first.action, "发布招募")
        self.assertEqual(retry.action, "发布招募")
        self.assertFalse(engine.session.recruit_published)

    def test_executed_recruit_sets_flag_and_advances_to_bulk_invite(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        self.assertTrue(engine.session.recruit_published)
        second = engine.step("INVITE_DIALOG", confidence=0.95)
        self.assertEqual(second.action, "一键邀请")

    def test_dry_run_counts_as_success_for_idempotency(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.DRY_RUN)

        self.assertTrue(engine.session.recruit_published)

    def test_rejected_bulk_invite_is_retried_on_next_tick(self):
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        second = engine.step("INVITE_DIALOG", confidence=0.95)
        self.assertEqual(second.action, "一键邀请")
        engine.notify_result(second, ActionOutcome.REJECTED_COOLDOWN)

        retry = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(retry.action, "一键邀请")
        self.assertFalse(engine.session.bulk_invited)


class InviteTimeoutTests(unittest.TestCase):
    def test_invite_timeout_pauses_controller_and_records_reason(self):
        engine, controller, clock = _build_engine(invite_timeout_seconds=10.0)
        _publish_and_bulk_invite(engine)
        engine.step("INVITE_DIALOG", confidence=0.95)  # 开始等待

        clock.advance(10.5)
        intent = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_invite_timeout")

    def test_waiting_within_timeout_does_not_pause(self):
        engine, controller, clock = _build_engine(invite_timeout_seconds=10.0)
        _publish_and_bulk_invite(engine)
        engine.step("INVITE_DIALOG", confidence=0.95)  # 开始等待

        clock.advance(5.0)
        engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(controller.state, RuntimeState.RUNNING)


class UnknownStateAndLowConfidenceTests(unittest.TestCase):
    def test_unknown_state_pauses_and_does_not_click(self):
        engine, controller, _clock = _build_engine()

        intent = engine.step(UNKNOWN_STATE, confidence=0.0)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_unknown_state")

    def test_low_confidence_pauses_and_does_not_click(self):
        engine, controller, _clock = _build_engine(min_confidence=0.88)

        intent = engine.step("MAIN_CITY", confidence=0.5)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_low_confidence")


class SessionResetTests(unittest.TestCase):
    def test_explicit_reset_clears_all_per_round_variables(self):
        engine, _controller, _clock = _build_engine()
        _publish_and_bulk_invite(engine)
        engine.session.summon_count = 3
        engine.session.slot_unlocked = True
        engine.session.upgrade_refresh_used = True
        engine.session.board_snapshot = {"1": "英雄A"}

        engine.reset_session()

        self.assertFalse(engine.session.recruit_published)
        self.assertFalse(engine.session.bulk_invited)
        self.assertEqual(engine.session.summon_count, 0)
        self.assertFalse(engine.session.slot_unlocked)
        self.assertFalse(engine.session.upgrade_refresh_used)
        self.assertIsNone(engine.session.board_snapshot)

    def test_returning_to_main_city_after_a_round_resets_invite_flags(self):
        engine, _controller, _clock = _build_engine()
        engine.step("MAIN_CITY", confidence=0.95)
        engine.step("COOP_IDLE", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        _publish_and_bulk_invite(engine)
        self.assertTrue(engine.session.recruit_published)
        self.assertTrue(engine.session.bulk_invited)

        # 新的一局：流程重新回到主城。
        engine.step("MAIN_CITY", confidence=0.95)

        self.assertFalse(engine.session.recruit_published)
        self.assertFalse(engine.session.bulk_invited)

        # 幂等标记已重置，重新进入邀请列表应再次产生「发布招募」意图。
        engine.step("COOP_IDLE", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        intent = engine.step("INVITE_DIALOG", confidence=0.95)
        self.assertEqual(intent.action, "发布招募")


class StateVersionTests(unittest.TestCase):
    def test_state_version_increments_on_state_change_and_stays_stable_within_state(self):
        engine, _controller, _clock = _build_engine()

        first = engine.step("MAIN_CITY", confidence=0.95)
        second = engine.step("COOP_IDLE", confidence=0.95)
        third = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertLess(first.state_version, second.state_version)
        self.assertLess(second.state_version, third.state_version)

    def test_state_version_matches_engine_current_state_version_property(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("MAIN_CITY", confidence=0.95)

        self.assertEqual(intent.state_version, engine.state_version)
        self.assertEqual(engine.current_state, "MAIN_CITY")


if __name__ == "__main__":
    unittest.main()
