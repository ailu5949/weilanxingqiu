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
from wechat_helper.policy.battle_policy import BattleSnapshot
from wechat_helper.policy.skill_policy import SkillChoice, SkillPriority
from wechat_helper.invite_dialog_detector import InviteTab
from wechat_helper.team_workflow import (
    ACTION_CLAIM_DOUBLE_REWARD,
    ACTION_BULK_INVITE,
    ACTION_GUILD_RECRUIT,
    ACTION_INVITE_FRIENDS,
    ACTION_INVITE_NAMED_FRIEND,
    ACTION_KICK_TEAMMATE,
    ACTION_START_BATTLE,
    ACTION_OPEN_FRIENDS_TAB,
    ACTION_OPEN_RESULT_CHEST,
    ACTION_PUBLISH_RECRUIT,
    ACTION_SCROLL_FRIEND_LIST,
    ACTION_CLOSE_INVITE_DIALOG,
    ACTION_MERGE,
    ACTION_OPEN_INVITE_LIST,
    ACTION_OPEN_UPGRADE,
    ACTION_RETURN_TO_LOBBY,
    ACTION_SUMMON,
    RESULT_CHEST_RETRY_SECONDS,
    RESULT_CHEST_SETTLE_SECONDS,
    TeamWorkflowEngine,
)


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
    claim_double_reward: bool = False,
    recruit_modes=None,
    skill_priorities=None,
    slot_point=None,
    unknown_grace_seconds: float = 0.0,
) -> tuple[TeamWorkflowEngine, RuntimeController, _FakeClock]:
    controller = controller or _running_controller()
    clock = clock or _FakeClock()
    engine = TeamWorkflowEngine(
        controller=controller,
        clock=clock,
        invite_timeout_seconds=invite_timeout_seconds,
        min_confidence=min_confidence,
        team_mode=team_mode,
        claim_double_reward=claim_double_reward,
        recruit_modes=recruit_modes,
        skill_priorities=skill_priorities if skill_priorities is not None else _PRIORITIES,
        slot_point=slot_point,
        unknown_grace_seconds=unknown_grace_seconds,
    )
    return engine, controller, clock


#: 测试用优先级：风如刀刃(02) 高于 剧毒旋风(06)；身强体壮不在列表。
_PRIORITIES = (
    SkillPriority(rank=2, skill_name="风如刀刃", hero_name="暴风"),
    SkillPriority(rank=6, skill_name="剧毒旋风", hero_name="暴风"),
)


def _cards(*specs) -> list[SkillChoice]:
    return [
        SkillChoice(skill_name=skill, hero_name=hero, card_index=index)
        for index, (skill, hero) in enumerate(specs)
    ]


class UpgradeSelectionTests(unittest.TestCase):
    """强化选卡：按优先级选，与卡片位置无关；无匹配时每局刷新一次。"""

    def test_selects_the_highest_priority_card_by_position(self):
        engine, _controller, _clock = _build_engine()
        cards = _cards(("剧毒旋风", "暴风"), ("身强体壮", "安妮"), ("风如刀刃", "暴风"))

        intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "强化卡片_右", msg="风如刀刃排 02，应选右侧")

    def test_selects_left_card_when_it_has_the_best_priority(self):
        engine, _controller, _clock = _build_engine()
        cards = _cards(("风如刀刃", "暴风"), ("身强体壮", "安妮"), ("剧毒旋风", "暴风"))

        intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "强化卡片_左")

    def test_refreshes_once_when_no_card_is_configured(self):
        engine, _controller, _clock = _build_engine()
        cards = _cards(("身强体壮", "安妮"), ("大力熊掌", "安妮"), ("熊熊烈火", "安妮"))

        intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "刷新按钮")

    def test_refresh_flag_only_set_after_the_click_succeeds(self):
        engine, _controller, _clock = _build_engine()
        cards = _cards(("身强体壮", "安妮"), ("大力熊掌", "安妮"), ("熊熊烈火", "安妮"))
        intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)
        self.assertFalse(engine.session.upgrade_refresh_used)

        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertTrue(engine.session.upgrade_refresh_used)

    def test_picks_left_card_after_refresh_still_has_no_match(self):
        """每局只刷新一次；刷新后仍无配置技能时选左侧第一张。"""
        engine, _controller, _clock = _build_engine()
        cards = _cards(("身强体壮", "安妮"), ("大力熊掌", "安妮"), ("熊熊烈火", "安妮"))
        first = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        second = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(second.action, "强化卡片_左")

    def test_all_cards_unrecognised_falls_back_to_the_left_card(self):
        """三张全认不出时选左侧第一张，并记下原因——不能干等。

        原实现在这里静默返回 None，说法是"等下一帧重试"。但认不出最常见的
        原因是模板库里没有这个技能，那是**永久**的，重试多少帧都一样。实机
        日志里连续三次弹出强化面板都毫无反应，就是这么卡住的。

        兜底选左侧第一张只需要位置，不需要知道卡片是什么技能。
        """
        engine, controller, _clock = _build_engine()

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=[])

        self.assertEqual(intent.action, "强化卡片_左")
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertTrue(
            any("认不出" in line for line in captured.output),
            msg=f"兜底选卡必须说明原因，实际日志：{captured.output}",
        )

    def test_partial_recognition_chooses_among_the_recognised_cards(self):
        """只认出部分卡时，在认得出的里面按优先级选，并记下哪几张没认出。"""
        engine, controller, _clock = _build_engine()
        # 中间那张认不出（模板缺失），左右两张认得出；右侧的风如刀刃优先级更高。
        cards = [
            SkillChoice(skill_name="身强体壮", hero_name="安妮", card_index=0),
            SkillChoice(skill_name="风如刀刃", hero_name="暴风", card_index=2),
        ]

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            intent = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "强化卡片_右")
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertTrue(
            any("认不出" in line for line in captured.output),
            msg=f"漏认的卡必须记下来，实际日志：{captured.output}",
        )

    def test_missing_cards_snapshot_pauses(self):
        """调用方没提供卡片快照说明接线漏了，暂停而非静默空转。"""
        engine, controller, _clock = _build_engine()

        intent = engine.step("UPGRADE_SELECTION", confidence=0.95)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_upgrade_snapshot_missing")


class BonusUpgradeSelectionTests(unittest.TestCase):
    """满星额外技能面板：选卡规则与常规面板相同，但**没有刷新按钮**。

    英雄升到满星时弹出「恭喜获得满星XX！请选择1个额外技能」，三张卡的位置与
    常规面板完全一致，唯独没有刷新按钮。因此在这个面板上绝不能产生刷新意图——
    那会点在一个空位置上，什么都不会发生，流程原地卡住。
    """

    def test_selects_by_priority_like_the_plain_panel(self):
        engine, _controller, _clock = _build_engine()
        cards = _cards(("剧毒旋风", "暴风"), ("身强体壮", "安妮"), ("风如刀刃", "暴风"))

        intent = engine.step("UPGRADE_BONUS_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "强化卡片_右", msg="风如刀刃优先级更高，应选右侧")

    def test_never_refreshes_because_there_is_no_refresh_button(self):
        engine, _controller, _clock = _build_engine()
        # 三张都不在优先级表里——常规面板此时会刷新，满星面板必须直接选左一。
        cards = _cards(("身强体壮", "安妮"), ("冰核变大", "雪姬"), ("冰霜核心", "雪姬"))

        intent = engine.step("UPGRADE_BONUS_SELECTION", confidence=0.95, cards=cards)

        self.assertEqual(intent.action, "强化卡片_左")
        self.assertFalse(
            engine.session.upgrade_refresh_used, msg="满星面板不该消耗本局的刷新机会"
        )

    def test_bonus_panel_does_not_consume_the_plain_panel_refresh(self):
        """满星面板走过一轮之后，常规面板该有的那次刷新机会必须还在。"""
        engine, _controller, _clock = _build_engine()
        no_match = _cards(("身强体壮", "安妮"), ("冰核变大", "雪姬"), ("冰霜核心", "雪姬"))
        bonus = engine.step("UPGRADE_BONUS_SELECTION", confidence=0.95, cards=no_match)
        engine.notify_result(bonus, ActionOutcome.EXECUTED)

        plain = engine.step("UPGRADE_SELECTION", confidence=0.95, cards=no_match)

        self.assertEqual(plain.action, "刷新按钮")


def _battle(**overrides) -> BattleSnapshot:
    """基准战斗快照：什么都买得起、盘上有空位、无可合成组合。"""
    defaults = dict(
        hero_count=3,
        unlocked_slots=7,
        occupied_slots=3,
        merge_pair=None,
        can_afford_summon=True,
        can_afford_upgrade=True,
        summon_cost=90,
        upgrade_cost=100,
    )
    defaults.update(overrides)
    return BattleSnapshot(**defaults)


class BattleTests(unittest.TestCase):
    """BATTLE 页面：把 `battle_policy` 的决策翻译成召唤/强化点击意图。"""

    def test_summons_when_policy_chooses_summon(self):
        engine, _, _ = _build_engine()

        intent = engine.step(
            "BATTLE", confidence=0.95, battle=_battle(summon_cost=30, upgrade_cost=100)
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_SUMMON)

    def test_opens_upgrade_panel_when_policy_chooses_upgrade(self):
        """**棋盘坐满**之后才轮得到强化。

        这条只验接线（该强化时真的去开强化面板），所以局面要跟着规则走，改过
        两轮：先是靠「召唤更贵就先强化」——那条删了；再是靠「英雄数够了下限」
        ——使用者 2026-08-06 把它改成了「棋盘没坐满就先招满」，于是 6/9 格
        又变回召唤。现在用坐满的盘面，它在任何一版规则下都该强化。
        """
        engine, _, _ = _build_engine()

        intent = engine.step(
            "BATTLE",
            confidence=0.95,
            battle=_battle(hero_count=9, occupied_slots=9, unlocked_slots=9),
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_OPEN_UPGRADE)

    def test_returns_no_intent_when_nothing_is_affordable(self):
        engine, controller, _ = _build_engine()

        intent = engine.step(
            "BATTLE",
            confidence=0.95,
            battle=_battle(can_afford_summon=False, can_afford_upgrade=False),
        )

        self.assertIsNone(intent)
        # 钱不够只是等着攒钱，属于正常战斗节奏，绝不能暂停整个流程。
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_pauses_when_battle_snapshot_is_missing(self):
        """没接上棋盘/资源识别是接线 bug，必须暂停暴露，不能静默空转。"""
        engine, controller, _ = _build_engine()

        intent = engine.step("BATTLE", confidence=0.95)

        self.assertIsNone(intent)
        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_battle_snapshot_missing")

    def test_merge_produces_a_drag_between_the_two_slot_centres(self):
        """合成是把一格拖到另一格上，因此是 DRAG 而不是 CLICK。

        起止坐标由注入的 `slot_point` 换算——引擎不该知道任何像素几何，
        但拖动的目标又必须是具体坐标（棋盘格位随决策变化，无法登记成固定
        点击点），因此用回调把「格位下标 → 客户区坐标」这件事留在装配层。
        """
        points = {4: (100, 620), 9: (180, 700)}
        engine, controller, _ = _build_engine(slot_point=points.get)

        intent = engine.step("BATTLE", confidence=0.95, battle=_battle(merge_pair=(4, 9)))

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_MERGE)
        self.assertIs(intent.kind, ActionKind.DRAG)
        self.assertEqual((intent.drag_from, intent.drag_to), ((100, 620), (180, 700)))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_merge_takes_priority_over_summoning(self):
        engine, _, _ = _build_engine(slot_point={0: (10, 10), 1: (20, 20)}.get)

        intent = engine.step(
            "BATTLE",
            confidence=0.95,
            battle=_battle(merge_pair=(0, 1), summon_cost=30, upgrade_cost=100),
        )

        self.assertEqual(intent.action, ACTION_MERGE)

    def test_pauses_when_slot_coordinates_are_not_wired(self):
        """没接上格位坐标换算就产生不了拖动——这是接线 bug，必须暴露。"""
        engine, controller, _ = _build_engine(slot_point=None)

        intent = engine.step("BATTLE", confidence=0.95, battle=_battle(merge_pair=(0, 1)))

        self.assertIsNone(intent)
        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_merge_points_missing")

    def test_summon_count_increases_only_after_a_confirmed_execution(self):
        engine, _, _ = _build_engine()
        snapshot = _battle(summon_cost=30, upgrade_cost=100)

        intent = engine.step("BATTLE", confidence=0.95, battle=snapshot)
        self.assertEqual(engine.session.summon_count, 0)

        engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertEqual(engine.session.summon_count, 1)

    def test_summon_count_does_not_increase_when_the_click_is_rejected(self):
        engine, _, _ = _build_engine()
        snapshot = _battle(summon_cost=30, upgrade_cost=100)

        intent = engine.step("BATTLE", confidence=0.95, battle=snapshot)
        engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)

        self.assertEqual(engine.session.summon_count, 0)


class TeamReadyDiagnosticTests(unittest.TestCase):
    """在 `TEAM_READY` 等待时必须说清楚**在等哪个信号**。

    实机跑到这一步停了 5.5 秒、一条日志都没有，随后队友就退了。当时既没产生
    意图也没暂停——`decide_challenge` 返回 `WAIT` 时是静默返回的。

    「等待」本身是对的（队友没到齐就不该点挑战），但不说等什么就没法排查：
    使用者只看到程序不动，分不清是「正常等待」还是「某个信号认不出来」。
    这与 `RuntimeController.pause` 必须记录原因是同一条原则——**不动作的
    时候更需要解释自己**。
    """

    def _snapshot(self, **overrides):
        from wechat_helper.policy.team_policy import TeamLobbySnapshot

        defaults = dict(
            invite_placeholder_visible=False,
            teammate_card_visible=True,
            kick_button_visible=True,
            challenge_button_enabled=True,
            challenge_tickets=29,
        )
        defaults.update(overrides)
        return TeamLobbySnapshot(**defaults)

    def test_waiting_logs_which_signals_are_missing(self):
        import logging

        engine, _, _ = _build_engine()
        lobby = self._snapshot(teammate_card_visible=False, kick_button_visible=False)

        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            intent = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        self.assertIsNone(intent)
        joined = "\n".join(captured.output)
        self.assertIn("队友卡片", joined)
        self.assertIn("请离按钮", joined)

    def test_the_same_wait_reason_is_not_repeated_every_frame(self):
        import logging

        engine, _, _ = _build_engine()
        lobby = self._snapshot(kick_button_visible=False)

        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            for _ in range(5):
                engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        waits = [line for line in captured.output if "等待队友" in line]
        self.assertEqual(len(waits), 1, msg=f"同一原因只记一次：{waits}")

    def test_a_changed_reason_is_logged_again(self):
        import logging

        engine, _, _ = _build_engine()
        engine.step("TEAM_READY", confidence=0.95, lobby=self._snapshot(kick_button_visible=False))

        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            engine.step(
                "TEAM_READY",
                confidence=0.95,
                lobby=self._snapshot(invite_placeholder_visible=True),
            )

        self.assertTrue(any("邀请占位" in line for line in captured.output))


class InviteRoundTests(unittest.TestCase):
    """发出邀请后必须**关掉弹窗**再等队友，等不到就整轮重来。

    这条流程缺陷由用户在实机跑通后指出：邀请弹窗会盖住组队大厅，不关掉根本
    看不见队友有没有进来——引擎会一直停在 `INVITE_DIALOG`，等到超时就暂停，
    等于每次凑不齐人都要人工干预。

    正确的一轮是：打开邀请 → 发布招募 → 一键邀请 → **关闭弹窗** → 在大厅
    等队友 → 没人来就重开弹窗再邀请一轮。
    """

    def test_closes_the_dialog_after_both_invites(self):
        engine, _, _ = _build_engine()
        _publish_and_bulk_invite(engine)

        intent = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertIsNotNone(intent, msg="发完邀请必须关掉弹窗，否则看不见队友")
        self.assertEqual(intent.action, ACTION_CLOSE_INVITE_DIALOG)

    def test_waits_in_the_lobby_without_reopening_the_dialog(self):
        """回到大厅后先等队友，不能立刻又把邀请弹窗打开。"""
        engine, controller, clock = _build_engine(invite_timeout_seconds=45.0)
        _publish_and_bulk_invite(engine)

        clock.advance(10.0)
        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNone(intent)
        self.assertIs(controller.state, RuntimeState.RUNNING, msg="等人不是异常")

    def test_starts_a_new_invite_round_after_the_wait_expires(self):
        """等不到人就整轮重来，而不是暂停等人工。"""
        engine, controller, clock = _build_engine(invite_timeout_seconds=45.0)
        _publish_and_bulk_invite(engine)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)  # 开始计时

        clock.advance(45.1)
        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)
        self.assertIs(controller.state, RuntimeState.RUNNING, msg="重试不该暂停")
        self.assertFalse(engine.session.recruit_published, msg="新一轮要能重新招募")
        self.assertFalse(engine.session.bulk_invited)

    def test_a_fresh_lobby_opens_the_invite_dialog_immediately(self):
        """还没邀请过时不必等待，直接开邀请。"""
        engine, _, _ = _build_engine()

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)

    def test_a_teammate_joining_ends_the_waiting(self):
        """队友进来后页面变成 TEAM_READY，等待自然结束，不该再邀请。"""
        engine, _, clock = _build_engine(invite_timeout_seconds=45.0)
        _publish_and_bulk_invite(engine)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        clock.advance(10.0)
        engine.step("TEAM_READY", confidence=0.95, lobby=None)

        self.assertTrue(engine.session.recruit_published, msg="不该被重置")


class UnknownStateGraceTests(unittest.TestCase):
    """未知页面先等一会儿再暂停——页面切换本来就会经过未知画面。

    实机首次真点跑通后立刻撞上这一条：点完「开始挑战」进入加载页，该页面没有
    签名，引擎当帧就暂停了，自动化到此为止。

    「宁可暂停不盲点」的本意是**绝不在看不懂的画面上点击**，这一点没变——
    宽限期内照样什么都不做。但把「不点击」升级成「停掉整个流程」是过度反应：
    加载页、过场动画、弹窗淡入都会短暂地认不出来，每次都要人工按 F8 恢复，
    等于没有自动化。

    超时仍然暂停：长时间认不出说明确实遇到了没预料到的画面，那才是需要人的。
    """

    def test_a_brief_unknown_page_does_not_pause(self):
        engine, controller, clock = _build_engine(unknown_grace_seconds=8.0)

        intent = engine.step(UNKNOWN_STATE, confidence=0.0)

        self.assertIsNone(intent, msg="未知页面绝不产生动作")
        self.assertIs(controller.state, RuntimeState.RUNNING, msg="短暂未知不该停掉流程")

    def test_pauses_once_the_grace_period_expires(self):
        engine, controller, clock = _build_engine(unknown_grace_seconds=8.0)
        engine.step(UNKNOWN_STATE, confidence=0.0)

        clock.advance(8.1)
        engine.step(UNKNOWN_STATE, confidence=0.0)

        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_unknown_state")

    def test_recovering_to_a_known_page_clears_the_timer(self):
        """加载完成后回到可识别页面，宽限计时必须重来，否则会误判为长期未知。"""
        engine, controller, clock = _build_engine(unknown_grace_seconds=8.0)
        engine.step(UNKNOWN_STATE, confidence=0.0)
        clock.advance(7.0)

        engine.step("MAIN_CITY", confidence=0.95)
        clock.advance(7.0)
        engine.step(UNKNOWN_STATE, confidence=0.0)

        self.assertIs(controller.state, RuntimeState.RUNNING, msg="计时应从头算")

    def test_zero_grace_pauses_immediately(self):
        """宽限期设为 0 时恢复旧行为——用于排查时立刻停下看现场。"""
        engine, controller, _ = _build_engine(unknown_grace_seconds=0.0)

        engine.step(UNKNOWN_STATE, confidence=0.0)

        self.assertIs(controller.state, RuntimeState.PAUSED)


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
        third = engine.step("INVITE_DIALOG", confidence=0.95)  # 两个动作都已完成

        self.assertEqual(first.action, "发布招募")
        self.assertEqual(second.action, "一键邀请")
        # 发完邀请要关掉弹窗——弹窗盖住大厅就看不见队友有没有进来。
        self.assertEqual(third.action, ACTION_CLOSE_INVITE_DIALOG)
        self.assertTrue(engine.session.recruit_published)
        self.assertTrue(engine.session.bulk_invited)

    def test_repeated_ticks_after_both_done_never_reproduce_recruit_or_bulk_invite(self):
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        second = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(second, ActionOutcome.EXECUTED)

        # 停在弹窗上时反复产生的应当只有「关闭」，绝不重复招募或邀请。
        for _ in range(5):
            intent = engine.step("INVITE_DIALOG", confidence=0.95)
            self.assertEqual(intent.action, ACTION_CLOSE_INVITE_DIALOG)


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


class VictoryResultTests(unittest.TestCase):
    """胜利结算：只点「返回」，绝不点「双倍奖励」；返回后是新的一局。"""

    def test_victory_produces_return_intent(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("VICTORY_RESULT", confidence=0.95)

        self.assertEqual(intent.action, "返回按钮")
        self.assertEqual(intent.kind, ActionKind.CLICK)

    def test_never_produces_double_reward_intent(self):
        """双倍奖励会额外消耗次数，胜利页只能点返回。"""
        engine, _controller, _clock = _build_engine()

        actions = {engine.step("VICTORY_RESULT", confidence=0.95).action for _ in range(3)}

        self.assertEqual(actions, {"返回按钮"})

    def test_leaving_victory_starts_a_fresh_round(self):
        """胜利返回后回到组队大厅即为新的一局，本局幂等标记必须清零。

        否则下一局不会再发布招募——发布招募的标记还停留在上一局的「已发布」。
        """
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        second = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(second, ActionOutcome.EXECUTED)
        self.assertTrue(engine.session.recruit_published)
        self.assertTrue(engine.session.bulk_invited)

        engine.step("VICTORY_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertFalse(engine.session.recruit_published)
        self.assertFalse(engine.session.bulk_invited)
        self.assertFalse(engine.session.challenge_started)

    def test_new_round_publishes_recruit_again(self):
        engine, _controller, _clock = _build_engine()
        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        engine.step("VICTORY_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        intent = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(intent.action, "发布招募")


class DoubleRewardSwitchTests(unittest.TestCase):
    """双倍奖励：开关**加上**画面，两个条件都成立才领。

    使用者拍板的三条（2026-08-06）：开了双倍且**看得见**那颗按钮 → 点它；
    开了但看不见 → 直接返回；没开 → 直接返回。

    「看不见」是正常状态——双倍奖励每天有领取次数，用完那颗按钮就整个消失，
    「返回」还会从右侧挪到正中。原先只看配置开关不看画面，于是次数用完之后
    每局都往空处点一下，还把「本局已领」置位：白点一次，日志上写着 executed。
    """

    @staticmethod
    def _seen():
        """看得见双倍奖励的那一帧。"""
        from wechat_helper.policy.result_policy import ResultSnapshot

        return ResultSnapshot(double_reward_point=(174, 1048), back_point=(436, 1050))

    @staticmethod
    def _used_up():
        """次数用完：双倍奖励不见了，「返回」挪到正中。"""
        from wechat_helper.policy.result_policy import ResultSnapshot

        return ResultSnapshot(double_reward_point=None, back_point=(306, 1048))

    def test_default_only_clicks_return(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(intent.action, "返回按钮")

    def test_claims_double_reward_first_when_switched_on(self):
        engine, _controller, _clock = _build_engine(claim_double_reward=True)

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(intent.action, "双倍奖励按钮")
        self.assertEqual(intent.point, (174, 1048), msg="要点在量出来的位置上")

    def test_没有那颗按钮时直接返回(self):
        """今天的次数用完了——开着开关也没得领。"""
        engine, _controller, _clock = _build_engine(claim_double_reward=True)

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=self._used_up())

        self.assertEqual(intent.action, "返回按钮")
        self.assertEqual(intent.point, (306, 1048), msg="「返回」也挪位置了")

    def test_识别不出来时不领双倍(self):
        """快照缺失（没接识别器）时宁可少领一次，也不往不知道在哪的位置点。"""
        engine, _controller, _clock = _build_engine(claim_double_reward=True)

        intent = engine.step("VICTORY_RESULT", confidence=0.95)

        self.assertEqual(intent.action, "返回按钮")

    def test_returns_after_double_reward_is_claimed(self):
        engine, _controller, _clock = _build_engine(claim_double_reward=True)
        first = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())
        engine.notify_result(first, ActionOutcome.EXECUTED)

        second = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(second.action, "返回按钮")

    def test_retries_double_reward_when_the_click_was_rejected(self):
        """和其它幂等动作一致：没确认成功就不置位，下一帧重试。"""
        engine, _controller, _clock = _build_engine(claim_double_reward=True)
        first = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())
        engine.notify_result(first, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        retry = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(retry.action, "双倍奖励按钮")

    def test_new_round_can_claim_again(self):
        engine, _controller, _clock = _build_engine(claim_double_reward=True)
        first = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())
        engine.notify_result(first, ActionOutcome.EXECUTED)

        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(intent.action, "双倍奖励按钮")

    def test_失败页永远不领双倍(self):
        """输了那一页的双倍翻的是零，白扣一次每日次数。"""
        engine, _controller, _clock = _build_engine(claim_double_reward=True)

        intent = engine.step("FAILURE_RESULT", confidence=0.95, result=self._seen())

        self.assertEqual(intent.action, "返回按钮")


class 队长四种招募方式Tests(unittest.TestCase):
    """按勾选的组合，一轮里依次把邀请发出去。

    顺序：推荐页的公开招募 → 切好友页 → 工会 → 好友一键 → 指定好友 → 关窗。
    """

    @staticmethod
    def _snapshot(tab, **kw):
        from wechat_helper.invite_dialog_detector import InviteDialogSnapshot

        base = dict(tab=tab, named_friend=None,
                    scroll_from=(250, 500), scroll_to=(250, 381))
        base.update(kw)
        return InviteDialogSnapshot(**base)

    @staticmethod
    def _row(*, on_cooldown=False):
        from wechat_helper.invite_dialog_detector import FriendRow

        return FriendRow(name="少艾", invite_point=(470, 356), on_cooldown=on_cooldown)

    def _engine(self, **modes):
        from wechat_helper.config import CaptainRecruitModes

        base = dict(public=True, guild=False, friends=False,
                    named_friend=False, friend_name="")
        base.update(modes)
        return _build_engine(recruit_modes=CaptainRecruitModes(**base))[0]

    def _run(self, engine, state, snapshot, times):
        """连着走 N 帧，每帧回填成功；返回动作名列表。"""
        actions = []
        for _ in range(times):
            intent = engine.step(state, confidence=0.95, invite_dialog=snapshot)
            if intent is None:
                actions.append(None)
                continue
            actions.append(intent.action)
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        return actions

    def test_只开公开时与从前完全一样(self):
        """默认配置的行为一个字都不能变。"""
        engine = self._engine()

        actions = self._run(engine, "INVITE_DIALOG",
                            self._snapshot(InviteTab.RECOMMEND), 3)

        self.assertEqual(
            actions,
            [ACTION_PUBLISH_RECRUIT, ACTION_BULK_INVITE, ACTION_CLOSE_INVITE_DIALOG],
        )

    def test_没接识别器时也照老样子走(self):
        """直接构造引擎的老调用方没有这份快照，行为必须与从前一致。"""
        engine = self._engine()

        first = engine.step("INVITE_DIALOG", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)
        second = engine.step("INVITE_DIALOG", confidence=0.95)

        self.assertEqual(first.action, ACTION_PUBLISH_RECRUIT)
        self.assertEqual(second.action, ACTION_BULK_INVITE)

    def test_开了工会就会去切页签(self):
        engine = self._engine(guild=True)

        actions = self._run(engine, "INVITE_DIALOG",
                            self._snapshot(InviteTab.RECOMMEND), 3)

        self.assertEqual(actions[-1], ACTION_OPEN_FRIENDS_TAB)

    def test_好友页依次做工会与一键邀请(self):
        engine = self._engine(public=False, guild=True, friends=True)

        actions = self._run(engine, "INVITE_DIALOG_FRIENDS",
                            self._snapshot(InviteTab.FRIENDS), 3)

        self.assertEqual(
            actions,
            [ACTION_GUILD_RECRUIT, ACTION_INVITE_FRIENDS, ACTION_CLOSE_INVITE_DIALOG],
        )

    def test_指定好友的点击带着量出来的坐标(self):
        engine = self._engine(public=False, named_friend=True, friend_name="少艾")

        intent = engine.step("INVITE_DIALOG_FRIENDS", confidence=0.95,
                             invite_dialog=self._snapshot(InviteTab.FRIENDS,
                                                          named_friend=self._row()))

        self.assertEqual(intent.action, ACTION_INVITE_NAMED_FRIEND)
        self.assertEqual(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (470, 356))

    def test_冷却中就跳过他直接关窗(self):
        engine = self._engine(public=False, named_friend=True, friend_name="少艾")

        intent = engine.step(
            "INVITE_DIALOG_FRIENDS", confidence=0.95,
            invite_dialog=self._snapshot(InviteTab.FRIENDS,
                                         named_friend=self._row(on_cooldown=True)))

        self.assertEqual(intent.action, ACTION_CLOSE_INVITE_DIALOG)

    def test_找不到人就拖列表(self):
        engine = self._engine(public=False, named_friend=True, friend_name="少艾")

        intent = engine.step("INVITE_DIALOG_FRIENDS", confidence=0.95,
                             invite_dialog=self._snapshot(InviteTab.FRIENDS))

        self.assertEqual(intent.action, ACTION_SCROLL_FRIEND_LIST)
        self.assertEqual(intent.kind, ActionKind.DRAG)
        self.assertEqual(intent.drag_from, (250, 500))
        self.assertEqual(intent.drag_to, (250, 381))

    def test_连着拖不动就当拖到底(self):
        """与难度弹框同一条：**三帧而不是一帧**——拖动之后画面未必立刻刷新
        （惯性滚动、点击后等待恰好落在动画中间），一帧相同就收手会把正常滚动
        误判成卡住。"""
        engine = self._engine(public=False, named_friend=True, friend_name="少艾")
        snapshot = self._snapshot(InviteTab.FRIENDS)

        actions = self._run(engine, "INVITE_DIALOG_FRIENDS", snapshot, 6)

        self.assertIn(ACTION_CLOSE_INVITE_DIALOG, actions)
        self.assertGreaterEqual(
            actions.count(ACTION_SCROLL_FRIEND_LIST), 3,
            msg=f"一帧就收手会把正常滚动误判成拖不动：{actions}")

    def test_认不出页签就等下一帧(self):
        engine = self._engine()

        intent = engine.step("INVITE_DIALOG", confidence=0.95,
                             invite_dialog=self._snapshot(None))

        self.assertIsNone(intent)

    def test_重来一轮时把好友页那几项也清掉(self):
        """等不到人重新邀请时，只清公开招募那两个标记是不够的。"""
        engine = self._engine(public=False, guild=True)
        self._run(engine, "INVITE_DIALOG_FRIENDS",
                  self._snapshot(InviteTab.FRIENDS), 1)
        self.assertTrue(engine.session.guild_recruited)

        engine.reset_session()

        self.assertFalse(engine.session.guild_recruited)


class 队友不准备就请离Tests(unittest.TestCase):
    """彩虹层要队员先点「准备」。等满一个超时还没准备，就请离重来一轮。

    计时器**复用「等待队友超时秒数」**：两件事的语义是同一个——等了这么久还没
    进展就重来。新增第二个配置项的话，以后改其一必然忘了另一项。
    """

    @staticmethod
    def _lobby(*, challenge_enabled):
        from wechat_helper.policy.team_policy import TeamLobbySnapshot

        return TeamLobbySnapshot(
            invite_placeholder_visible=False,
            teammate_card_visible=True,
            kick_button_visible=True,
            challenge_button_enabled=challenge_enabled,
            challenge_tickets=25,
        )

    def test_队友没准备时先等着(self):
        engine, _controller, _clock = _build_engine(invite_timeout_seconds=60)

        intent = engine.step("TEAM_READY", confidence=0.95,
                             lobby=self._lobby(challenge_enabled=False))

        self.assertIsNone(intent)

    def test_等满超时就请离(self):
        engine, _controller, clock = _build_engine(invite_timeout_seconds=60)
        engine.step("TEAM_READY", confidence=0.95,
                    lobby=self._lobby(challenge_enabled=False))

        clock.advance(31)
        intent = engine.step("TEAM_READY", confidence=0.95,
                             lobby=self._lobby(challenge_enabled=False))

        self.assertEqual(intent.action, ACTION_KICK_TEAMMATE)

    def test_30秒内不请离_与等待队友超时无关(self):
        """使用者 2026-12-21：队友进来 30 秒没准备就踢，不再复用 60 秒的邀请超时。"""
        engine, _controller, clock = _build_engine(invite_timeout_seconds=600)
        engine.step("TEAM_READY", confidence=0.95,
                    lobby=self._lobby(challenge_enabled=False))

        clock.advance(25)
        self.assertIsNone(engine.step("TEAM_READY", confidence=0.95,
                                      lobby=self._lobby(challenge_enabled=False)))
        clock.advance(6)
        intent = engine.step("TEAM_READY", confidence=0.95,
                             lobby=self._lobby(challenge_enabled=False))
        self.assertEqual(intent.action, ACTION_KICK_TEAMMATE)

    def test_准备好了就挑战_不请离(self):
        """等了很久但对方终于准备了——那就打，别把人踢掉。"""
        engine, _controller, clock = _build_engine(invite_timeout_seconds=60)
        engine.step("TEAM_READY", confidence=0.95,
                    lobby=self._lobby(challenge_enabled=False))

        clock.advance(61)
        intent = engine.step("TEAM_READY", confidence=0.95,
                             lobby=self._lobby(challenge_enabled=True))

        self.assertEqual(intent.action, ACTION_START_BATTLE)

    def test_请离之后重新开一轮邀请(self):
        """退回待邀请页，幂等标记要清掉，否则不会再发招募。"""
        engine, _controller, clock = _build_engine(invite_timeout_seconds=60)
        engine.step("TEAM_READY", confidence=0.95,
                    lobby=self._lobby(challenge_enabled=False))
        clock.advance(61)
        intent = engine.step("TEAM_READY", confidence=0.95,
                             lobby=self._lobby(challenge_enabled=False))

        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertFalse(engine.session.recruit_published)
        self.assertFalse(engine.session.bulk_invited)

    def test_没队友时不会去点请离(self):
        """还没人进来，那颗按钮根本不在——点了会落在别处。"""
        from wechat_helper.policy.team_policy import TeamLobbySnapshot

        engine, _controller, clock = _build_engine(invite_timeout_seconds=60)
        lobby = TeamLobbySnapshot(
            invite_placeholder_visible=True, teammate_card_visible=False,
            kick_button_visible=False, challenge_button_enabled=False,
            challenge_tickets=25)
        engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        clock.advance(61)
        intent = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        self.assertNotEqual(getattr(intent, "action", None), ACTION_KICK_TEAMMATE)

    def test_计时从队友进来那一刻起算(self):
        """不是从进入本局起算——等待队友那一段有它自己的计时器。"""
        engine, _controller, clock = _build_engine(invite_timeout_seconds=60)
        clock.advance(500)

        first = engine.step("TEAM_READY", confidence=0.95,
                            lobby=self._lobby(challenge_enabled=False))

        self.assertIsNone(first, msg="刚看到队友就请离，等于谁都来不及准备")


class 彩虹层结算要先开宝箱Tests(unittest.TestCase):
    """彩虹层打赢后头像下面有宝箱，**不先开它点返回没有任何反应**。

    左右两个位置各开一次（己方在左还是在右取决于当队长还是当队员，识别层
    分不清哪一侧才是自己的）。开箱之后约 5 秒动画，动画完了「返回」才管用。
    返回点了没反应就等 2 秒再试，最多 3 次——可能是开箱动画卡住了，也可能是
    宝箱坐标没点中（尤其右侧是镜像推算、没有真实截图验证过）。
    """

    @staticmethod
    def _snapshot(*, chest):
        from wechat_helper.policy.result_policy import ResultSnapshot

        return ResultSnapshot(
            double_reward_point=(174, 1048),
            back_point=(306, 1048),
            chest_point_left=(180, 560) if chest else None,
            chest_point_right=(420, 560) if chest else None,
        )

    def _open_both_chests(self, engine, clock) -> None:
        """把左右两个宝箱都点开、都回填成功，供其余测试复用。"""
        left = engine.step("VICTORY_RESULT", confidence=0.95,
                           result=self._snapshot(chest=True))
        engine.notify_result(left, ActionOutcome.EXECUTED)
        clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)
        right = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=True))
        engine.notify_result(right, ActionOutcome.EXECUTED)

    def test_有宝箱时先点左边(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("VICTORY_RESULT", confidence=0.95,
                             result=self._snapshot(chest=True))

        self.assertEqual(intent.action, ACTION_OPEN_RESULT_CHEST)
        self.assertEqual(intent.point, (180, 560))

    def test_左边开完才点右边(self):
        engine, _controller, clock = _build_engine()
        left = engine.step("VICTORY_RESULT", confidence=0.95,
                           result=self._snapshot(chest=True))
        engine.notify_result(left, ActionOutcome.EXECUTED)
        clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)

        right = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=True))

        self.assertEqual(right.action, ACTION_OPEN_RESULT_CHEST)
        self.assertEqual(right.point, (420, 560))
        self.assertNotEqual(right.point, left.point, msg="左右不能点成同一个点")

    def test_两边都开完才返回(self):
        engine, _controller, clock = _build_engine()
        self._open_both_chests(engine, clock)
        clock.advance(RESULT_CHEST_SETTLE_SECONDS + 0.1)

        after = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))

        self.assertEqual(after.action, ACTION_RETURN_TO_LOBBY)

    def test_自己那个箱子至少有十秒开箱时间(self):
        """**留档那一张就是决定点「返回」的那一帧**，所以这个等待时长同时决定了
        战斗记录里箱子开没开。

        实机 2026-08-13 的 14 张 `战斗记录/2026-08-13/` 留档里，4 张彩虹层**全部**
        拍到的是**没开的箱子**（与 `用户游戏截图/彩虹关卡胜利结算，需要先开宝箱.png`
        长得一模一样）。当时左箱只等到约 7 秒：settle 5 秒是从**最后一次**开箱点击
        （右箱）起算的，右箱又被 2 秒节流推后，所以左箱只多拿到那 2 秒。

        使用者实测开箱动画要 5~10 秒，保险取 10 秒。这条测试钉的是**左箱（自己那
        一侧）从点下去到留档之间的真实间隔**，不是那个常量的字面值——常量与节流
        任何一个被改小，这里都会红。
        """
        engine, _controller, clock = _build_engine()
        left = engine.step("VICTORY_RESULT", confidence=0.95,
                           result=self._snapshot(chest=True))
        engine.notify_result(left, ActionOutcome.EXECUTED)
        点左箱的时刻 = clock.value

        # 之后每 0.5 秒走一帧，直到真的产生「返回」——那一帧才是留档用的画面。
        for _ in range(200):
            clock.advance(0.5)
            intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                 result=self._snapshot(chest=True))
            if intent is None:
                continue
            engine.notify_result(intent, ActionOutcome.EXECUTED)
            if intent.action == ACTION_RETURN_TO_LOBBY:
                break
        else:  # pragma: no cover - 只在死循环时触发
            self.fail("一直没产生「返回」")

        self.assertGreaterEqual(
            clock.value - 点左箱的时刻,
            10.0,
            msg="留档那一帧离开箱不足 10 秒，箱子多半还没开完",
        )

    def test_同一局连着很多帧看得见箱子也只各点一次(self):
        """回归测试：原 bug 是只要这一帧还看得见箱子就再点一次，永远不停。

        即使 `snapshot` 连续 50 帧都报告两个箱子仍然非 `None`（动画没播完、
        模板仍然命中），确认成功过的那一侧也不该再产生新的开箱意图。
        """
        engine, _controller, clock = _build_engine()
        chest_clicks: list[tuple[int, int]] = []
        for _ in range(50):
            intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                 result=self._snapshot(chest=True))
            if intent is not None and intent.action == ACTION_OPEN_RESULT_CHEST:
                chest_clicks.append(intent.point)
                engine.notify_result(intent, ActionOutcome.EXECUTED)
            clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)

        self.assertEqual(
            len(chest_clicks), 2,
            msg=f"连着 50 帧都看得见箱子，也只该各点一次：{chest_clicks}")
        self.assertEqual(len(set(chest_clicks)), 2, msg="左右两个点，不是同一个点点两次")

    def test_门控拒绝时下一帧还能重试(self):
        """点击被门控拒绝时没有真的发出去，幂等标记不该置位，下一帧要能重试。"""
        engine, _controller, clock = _build_engine()
        first = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=True))
        engine.notify_result(first, ActionOutcome.REJECTED_COOLDOWN)

        clock.advance(0.01)
        retry = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=True))

        self.assertEqual(retry.action, ACTION_OPEN_RESULT_CHEST)
        self.assertEqual(retry.point, first.point, msg="没成功就还是同一侧，没跳到下一个")

    def test_点击预算与重试节流(self):
        """帧率再快，宝箱也不会每帧点一次——点了没反应就按节流间隔重试。"""
        engine, _controller, _clock = _build_engine()
        # 时钟不推进：模拟连续多帧之间没有任何等待。
        intents = []
        for _ in range(20):
            intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                 result=self._snapshot(chest=True))
            if intent is not None:
                intents.append(intent)
                engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(
            len(intents), 1,
            msg="没有节流的话应该是 20 次；节流间隔内只该点一次")

    def test_点满预算就说一句(self):
        """再点下去也没用，但**不暂停**——一局打完了停在这儿，挂机就断了。"""
        engine, _controller, clock = _build_engine()

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(4):
                intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                     result=self._snapshot(chest=True))
                if intent is not None:
                    engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)
                clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)

        self.assertTrue(
            any("宝箱" in line for line in captured.output),
            msg=f"点满预算要说清可能是宝箱卡住了：{captured.output}")

    def test_点满预算说清是哪一侧(self):
        """卡住的是左边还是右边，日志要点名，不然看不出该查哪个坐标。"""
        engine, _controller, clock = _build_engine()

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(4):
                intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                     result=self._snapshot(chest=True))
                if intent is not None:
                    engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)
                clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)

        self.assertTrue(
            any("左侧宝箱" in line for line in captured.output),
            msg=f"先开左边、卡住的就是左边，日志要点名左侧：{captured.output}")

    def test_开箱后五秒内不返回_五秒后返回(self):
        """使用者原话：开箱后要等约 5 秒动画，否则「返回」点了也没反应。"""
        engine, _controller, clock = _build_engine()
        self._open_both_chests(engine, clock)

        too_soon = engine.step("VICTORY_RESULT", confidence=0.95,
                               result=self._snapshot(chest=False))
        self.assertIsNone(too_soon, msg="开箱动画还没跑完，不该急着判返回")

        clock.advance(RESULT_CHEST_SETTLE_SECONDS + 0.1)
        after = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))

        self.assertEqual(after.action, ACTION_RETURN_TO_LOBBY)

    def test_没有箱子的一局不用等结算settle(self):
        """没开过箱子就不该被这道新加的闸挡住——常规胜利页照旧。"""
        engine, _controller, _clock = _build_engine()

        after = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))

        self.assertEqual(after.action, ACTION_RETURN_TO_LOBBY)

    def test_下一局能重新开箱(self):
        """闩跟着 `reset_session` 清——只钉「本局只开一次」漏了这一半同样安静。"""
        engine, _controller, clock = _build_engine()
        first_left = engine.step("VICTORY_RESULT", confidence=0.95,
                                 result=self._snapshot(chest=True))
        engine.notify_result(first_left, ActionOutcome.EXECUTED)
        clock.advance(RESULT_CHEST_RETRY_SECONDS + 0.1)
        first_right = engine.step("VICTORY_RESULT", confidence=0.95,
                                  result=self._snapshot(chest=True))
        engine.notify_result(first_right, ActionOutcome.EXECUTED)

        # 离开整个结算段落，回到大厅——新的一局。
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        again = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=True))

        self.assertEqual(again.action, ACTION_OPEN_RESULT_CHEST)
        self.assertEqual(again.point, first_left.point,
                         msg="下一局重新从左边开始，不是继承上一局的进度")

    def test_返回点了没反应就等两秒再试(self):
        """连着点没有意义——开箱动画要跑完。这一支不涉及宝箱，覆盖原有行为。"""
        engine, _controller, clock = _build_engine()
        first = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))
        engine.notify_result(first, ActionOutcome.EXECUTED)

        immediately = engine.step("VICTORY_RESULT", confidence=0.95,
                                  result=self._snapshot(chest=False))
        clock.advance(2.5)
        later = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))

        self.assertIsNone(immediately)
        self.assertEqual(later.action, ACTION_RETURN_TO_LOBBY)

    def test_试满三次就说一句(self):
        """再点下去也没用，但**不暂停**——一局打完了停在这儿，挂机就断了。"""
        engine, _controller, clock = _build_engine()

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(4):
                intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                     result=self._snapshot(chest=False))
                if intent is not None:
                    engine.notify_result(intent, ActionOutcome.EXECUTED)
                clock.advance(2.5)

        self.assertTrue(
            any("宝箱" in line for line in captured.output),
            msg=f"点满三次要说清可能是开箱卡住了：{captured.output}")

    def test_返回卡住的告警不咬定是动画(self):
        """评审指出的失败形态：右侧坐标是镜像推算、没有真实截图验证过，点中了
        才会置位幂等标记，点空了照样判成 EXECUTED——这时「返回」点不动，
        真实原因可能是坐标错了，不是动画慢。告警必须把这个可能性说出来，
        而不是咬死是「宝箱的开箱动画卡住了」。"""
        engine, _controller, clock = _build_engine()

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(4):
                intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                     result=self._snapshot(chest=False))
                if intent is not None:
                    engine.notify_result(intent, ActionOutcome.EXECUTED)
                clock.advance(2.5)

        joined = "\n".join(captured.output)
        self.assertIn("也可能是", joined,
                       msg=f"不能只说动画卡住，坐标点错了是另一种可能：{captured.output}")
        self.assertIn("左右两侧宝箱都还没确认开过", joined,
                       msg=f"这一局没开过箱子，要点名两侧都没确认过：{captured.output}")

    def test_返回卡住时说出两侧宝箱都已确认开过(self):
        """两侧都开完了还卡在返回，日志不该再让人怀疑宝箱——该点名「两侧都
        开过了」，把排查方向指向返回本身（或别的东西），不是宝箱坐标。"""
        engine, _controller, clock = _build_engine()
        self._open_both_chests(engine, clock)
        clock.advance(RESULT_CHEST_SETTLE_SECONDS + 0.1)

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(4):
                intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                     result=self._snapshot(chest=False))
                if intent is not None:
                    engine.notify_result(intent, ActionOutcome.EXECUTED)
                clock.advance(2.5)

        joined = "\n".join(captured.output)
        self.assertIn("左右两侧宝箱都已确认开过", joined,
                       msg=f"两侧都开过了，日志要说清楚：{captured.output}")

    def test_离开结算页就重新计数(self):
        engine, _controller, clock = _build_engine()
        for _ in range(3):
            intent = engine.step("VICTORY_RESULT", confidence=0.95,
                                 result=self._snapshot(chest=False))
            if intent is not None:
                engine.notify_result(intent, ActionOutcome.EXECUTED)
            clock.advance(2.5)

        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        again = engine.step("VICTORY_RESULT", confidence=0.95,
                            result=self._snapshot(chest=False))

        self.assertEqual(engine.result_return_attempts, 0)
        # 上一次点击的时刻也要清掉，否则新的一局第一帧会被那道 2 秒闸挡住。
        self.assertIsNotNone(again)


class BossChestTests(unittest.TestCase):
    """Boss 宝箱：不判断滚动、不点宝箱本身，隔一段时间点空白处关闭即可。

    规则来自用户对实际玩法的说明：地上的宝箱会自动拾取并自动开始滚动，
    2~3 秒后自行停止，届时点击宝箱区域外的空白处即可关闭。滚动期间点击
    无害（只是关不掉），因此不需要多帧差分去判断「是否还在滚」——
    等一会儿点一下，没关掉再等一会儿重试，实现简单且不会误操作。
    """

    def test_does_not_click_immediately_on_entering_chest_page(self):
        """刚进宝箱页时还在滚动，先等待，不立刻点。"""
        engine, controller, _clock = _build_engine()

        intent = engine.step("BOSS_CHEST", confidence=0.95)

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.RUNNING, msg="等待不是异常，不应暂停")

    def test_clicks_blank_area_after_the_wait(self):
        engine, _controller, clock = _build_engine()
        engine.step("BOSS_CHEST", confidence=0.95)

        clock.advance(2.0)
        intent = engine.step("BOSS_CHEST", confidence=0.95)

        self.assertEqual(intent.action, "宝箱关闭空白区")
        self.assertEqual(intent.kind, ActionKind.CLICK)

    def test_retries_after_another_wait_when_still_on_chest_page(self):
        """点了还停在宝箱页说明当时仍在滚动，再等一轮重试。"""
        engine, _controller, clock = _build_engine()
        engine.step("BOSS_CHEST", confidence=0.95)
        clock.advance(2.0)
        first = engine.step("BOSS_CHEST", confidence=0.95)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        # 刚点完，不该连点
        self.assertIsNone(engine.step("BOSS_CHEST", confidence=0.95))

        clock.advance(2.0)
        retry = engine.step("BOSS_CHEST", confidence=0.95)

        self.assertEqual(retry.action, "宝箱关闭空白区")

    def test_wait_restarts_when_chest_page_appears_again(self):
        """离开宝箱页后再次进入是新的一次开箱，等待重新计时。"""
        engine, _controller, clock = _build_engine()
        engine.step("BOSS_CHEST", confidence=0.95)
        clock.advance(2.0)
        engine.step("BOSS_CHEST", confidence=0.95)

        engine.step("BATTLE", confidence=0.95)
        engine.step("BOSS_CHEST", confidence=0.95)

        self.assertIsNone(
            engine.step("BOSS_CHEST", confidence=0.95), msg="新一次开箱应重新等待"
        )


class InviteTimeoutTests(unittest.TestCase):
    """等队友超时后**重来一轮**，而不是暂停。

    旧行为是超时即 `pause_invite_timeout`，交由人工处理。实机跑下来这是错的：
    凑不齐队友是常态，暂停意味着每次都要人来按 F8，自动化断在这里。重来的
    代价只是再点几下——招募和邀请都不消耗任何东西，真正花挑战票的是后面的
    「挑战」，那一步另有票券保护。等待发生在**大厅**而不是弹窗里，见
    :class:`InviteRoundTests`。
    """

    def test_waiting_happens_in_the_lobby_and_retries_instead_of_pausing(self):
        engine, controller, clock = _build_engine(invite_timeout_seconds=10.0)
        _publish_and_bulk_invite(engine)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)  # 关掉弹窗后开始等

        clock.advance(10.5)
        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)
        self.assertEqual(controller.state, RuntimeState.RUNNING)

    def test_waiting_within_timeout_does_not_act(self):
        engine, controller, clock = _build_engine(invite_timeout_seconds=10.0)
        _publish_and_bulk_invite(engine)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        clock.advance(5.0)
        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNone(intent)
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


class _FakeDailyProgress:
    def __init__(self, reached=False):
        self.reached_limit = reached
        self.recorded = 0

    def record_completed(self) -> None:
        self.recorded += 1

    def describe(self) -> str:
        return f"{self.recorded}/20"


class DailyBattleLimitTests(unittest.TestCase):
    """每天最多打几局：打满就停，不管还有没有票。

    计数点选在**离开 `VICTORY_RESULT`**（一局真正结束），检查点选在
    `TEAM_READY` 点「挑战」之前（一局真正开始消耗）——两者都对准了实际发生的
    事件，而不是某个中间状态。
    """

    @staticmethod
    def _lobby(**overrides):
        from wechat_helper.policy.team_policy import TeamLobbySnapshot

        defaults = dict(
            invite_placeholder_visible=False,
            teammate_card_visible=True,
            kick_button_visible=True,
            challenge_button_enabled=True,
            challenge_tickets=5,
        )
        defaults.update(overrides)
        return TeamLobbySnapshot(**defaults)

    def _engine(self, progress):
        engine, controller, _clock = _build_engine()
        engine.daily_progress = progress
        return engine, controller

    def test_counts_a_battle_when_leaving_the_victory_page(self):
        progress = _FakeDailyProgress()
        engine, _controller = self._engine(progress)

        engine.step("VICTORY_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertEqual(progress.recorded, 1)

    def test_does_not_count_while_still_on_the_victory_page(self):
        progress = _FakeDailyProgress()
        engine, _controller = self._engine(progress)

        engine.step("VICTORY_RESULT", confidence=0.95)
        engine.step("VICTORY_RESULT", confidence=0.95)

        self.assertEqual(progress.recorded, 0)

    def test_keeps_running_for_daily_tasks_once_the_limit_is_reached(self):
        """打满后不再挑战，保持运行让路由器继续日常任务。"""
        progress = _FakeDailyProgress(reached=True)
        engine, controller = self._engine(progress)
        lobby = self._lobby()

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            intent = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        self.assertIsNone(intent, msg="打满了就不该再点挑战，哪怕票还有")
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertNotEqual(controller.last_action, "pause_daily_limit_reached")
        self.assertTrue(
            any("上限" in line for line in captured.output),
            msg=f"停止合作必须说明原因，实际：{captured.output}",
        )

    def test_challenges_normally_below_the_limit(self):
        progress = _FakeDailyProgress(reached=False)
        engine, _controller = self._engine(progress)

        intent = engine.step("TEAM_READY", confidence=0.95, lobby=self._lobby())

        self.assertIsNotNone(intent)

    def test_without_a_counter_the_behaviour_is_unchanged(self):
        engine, _controller, _clock = _build_engine()

        intent = engine.step("TEAM_READY", confidence=0.95, lobby=self._lobby())

        self.assertIsNotNone(intent)


class BattleFailureTests(unittest.TestCase):
    """战斗失败：点「返回」接着打下一局，与胜利同一条路。

    这里曾经是**暂停**，依据是 CLAUDE.md 的「失败默认暂停，不自动消耗下一张
    挑战票」。使用者实测推翻了那条规则的前提：**票在开局时就已经扣掉了**，输赢
    都一样。既然停在失败页保不住任何东西，那条规则就只剩代价——每输一局都要人
    工按一次 F8，而无人值守正是这个程序存在的理由。

    随之翻转的还有计数：输掉的局同样**要计入每日局数**。额度限的是"今天打几
    局"，而一局的成本（那张票）已经付了；不计的话，`每天最多局数` 挡不住连输，
    票会一直被消耗到用光。现在这条限额是连输时唯一的刹车。

    另外必须重置本局会话——从失败页回大厅走的是 `TEAM_LOBBY_EMPTY`，**不经过
    主城**，漏了重置的话下一局的「发布招募」「一键邀请」幂等标记还是上一局的
    已完成状态，队伍永远招不满。
    """

    @staticmethod
    def _engine(progress=None, **kwargs):
        engine, controller, _clock = _build_engine(**kwargs)
        if progress is not None:
            engine.daily_progress = progress
        return engine, controller

    def test_failure_clicks_return_like_a_victory_does(self):
        engine, _controller = self._engine()

        intent = engine.step("FAILURE_RESULT", confidence=0.95)

        self.assertIsNotNone(intent, msg="停在失败页保不住票，只会让程序停摆")
        self.assertEqual(intent.action, ACTION_RETURN_TO_LOBBY)

    def test_failure_does_not_pause(self):
        engine, controller = self._engine()

        engine.step("FAILURE_RESULT", confidence=0.95)

        self.assertEqual(controller.state, RuntimeState.RUNNING)

    def test_a_lost_battle_still_uses_up_a_daily_slot(self):
        """票已经扣了，额度就得跟着扣——否则连输时没有任何东西拦得住。"""
        progress = _FakeDailyProgress()
        engine, _controller = self._engine(progress)

        engine.step("FAILURE_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertEqual(progress.recorded, 1)

    def test_does_not_count_while_still_on_the_failure_page(self):
        progress = _FakeDailyProgress()
        engine, _controller = self._engine(progress)

        engine.step("FAILURE_RESULT", confidence=0.95)
        engine.step("FAILURE_RESULT", confidence=0.95)

        self.assertEqual(progress.recorded, 0)

    def test_leaving_the_failure_page_clears_the_per_round_flags(self):
        """不清的话，下一局不会再发布招募、也不会再点挑战。"""
        engine, _controller = self._engine()
        engine.session.recruit_published = True
        engine.session.challenge_started = True

        engine.step("FAILURE_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertFalse(engine.session.recruit_published)
        self.assertFalse(engine.session.challenge_started)

    def test_never_claims_the_double_reward_on_a_loss(self):
        """输了那一页的「双倍奖励」翻的是零，白扣一次每日次数。"""
        engine, _controller = self._engine(claim_double_reward=True)

        intent = engine.step("FAILURE_RESULT", confidence=0.95)

        self.assertNotEqual(intent.action, ACTION_CLAIM_DOUBLE_REWARD)

    def test_the_daily_limit_still_stops_a_losing_streak(self):
        """连输的刹车就是这条限额，它必须照常在 `TEAM_READY` 拦住。"""
        progress = _FakeDailyProgress(reached=True)
        engine, controller = self._engine(progress)

        intent = engine.step(
            "TEAM_READY", confidence=0.95, lobby=DailyBattleLimitTests._lobby()
        )

        self.assertIsNone(intent)
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertNotEqual(controller.last_action, "pause_daily_limit_reached")
