# -*- coding: utf-8 -*-
"""``wechat_helper.runner`` 的单元测试：主循环装配与全链路日志。

`AutomationRunner` 把此前各自独立的部件串成一次 tick：

    截图 → WorkflowStateTracker（页面状态 + 置信度）
         → TeamLobbyDetector（组队页才需要的画面快照）
         → TeamWorkflowEngine（产生动作意图）
         → ActionExecutor（安全门控 + 实际点击）
         → engine.notify_result（回填执行结果）

日志是本模块的一等职责，不是附属品：整套设计的核心是「宁可暂停不盲点」，
如果暂停了却不说明原因，使用者只会看到程序不动，无法区分「正常保护」
（没票、队友没来）和「识别坏了」（模板没匹配上）。因此这里用
``assertLogs`` 把关键日志当作行为来断言。
"""
from __future__ import annotations

import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionExecutor, ActionOutcome
from wechat_helper.page_signatures import UNKNOWN_STATE, PageDetectionResult
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine


class _明细开着(unittest.TestCase):
    """这一组测的是**明细**日志：页面状态、动作意图、每一帧的合成决策。

    明细出厂是关的（见 `wechat_helper/log_detail.py`），所以这些用例得先把它
    打开——不打开的话它们测的就变成了「开关生效了没有」，而那件事另有
    `tests/test_verbose_log.py` 盯着，两边混在一起谁都说不清自己在测什么。

    捕获要盯 `wechat_helper` 这个**父**节点：明细走的是兄弟 logger
    `wechat_helper.明细`，盯 `wechat_helper.runner` 一条都收不到。
    """

    def setUp(self) -> None:
        from wechat_helper.log_detail import set_verbose

        set_verbose(True)
        self.addCleanup(set_verbose, False)


class _FakeTracker:
    """假页面状态跟踪器：直接给定「已确认状态」与「本帧单帧识别结果」。"""

    def __init__(self, confirmed: str, detection: PageDetectionResult | None = None):
        self.confirmed_state = confirmed
        self.last_detection = detection or PageDetectionResult(
            state=confirmed, confidence=0.95, anchor_hits={}
        )
        self.observed: list[float] = []
        #: 收到的画面，用来断言缩放是否发生在识别之前。
        self.frames: list = []

    def observe(self, frame, timestamp_ms: float) -> str:
        self.observed.append(timestamp_ms)
        self.frames.append(frame)
        return self.confirmed_state


class _FakeDetector:
    def __init__(self, snapshot=None):
        self.snapshot = snapshot
        self.calls = 0
        #: 最近一次被要求读哪一侧的棋盘（当队员时自己的棋盘在右侧）。
        self.mirrored = None

    def detect(self, frame, *, mirrored=False):
        self.calls += 1
        self.mirrored = mirrored
        return self.snapshot


def _frame() -> Image.Image:
    return Image.new("RGB", (598, 1116), (10, 10, 10))


def _config(**overrides):
    """真实运行配置的副本，只改测试关心的字段。

    **「合作模式 → 启用」默认钉成 True**（除非用例自己覆盖）。本模块测的是合作
    模式那条流水线，而那个开关是使用者随时会拨的——关掉它整条线就交给日常任务
    了，于是这里的用例会随配置改动时红时绿，而红的原因跟被测的东西毫无关系。

    **杂项任务也要一起钉掉，光钉 `coop_enabled` 挡不住它。** 那句话是杂项任务
    这个功能存在之前写的：`engine_router._coop_running` 是
    `coop_enabled and not _misc_only`，于是使用者开着图腾洗炼时，合作模式**整块
    被跳过**，`coop_enabled=True` 这个钉子完全绕过去了。实机 2026-08-18 12:57
    使用者只留图腾洗炼之后，`彩虹层准备按钮的坐标必须换算Tests` 两条当场红——
    症状是「MEMBER_WAITING 没有任何正在跑的引擎认得这一页」，`pause_orphan_state`
    之后一个意图都产不出来，而它们想测的其实只是坐标换算。
    """
    import dataclasses

    from wechat_helper.config import load_runtime_config
    from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings
    from wechat_helper.policy.campaign_policy import CampaignSettings

    overrides.setdefault("coop_enabled", True)
    # 「先打保卫宠物」开着时一启动用的是保卫宠物那套（没有难度层、合作页面改写）。
    overrides.setdefault("pet_first", False)
    # 自动推主线开着时独占窗口，合作那条流水线整个不走。
    overrides.setdefault("campaign", CampaignSettings())
    overrides.setdefault(
        "misc_tasks",
        MiscTaskSettings(enabled=False, reforge=TotemReforgeSettings(enabled=False)),
    )
    return dataclasses.replace(load_runtime_config(), **overrides)


def _running_controller() -> RuntimeController:
    controller = RuntimeController()
    controller.start()
    return controller


def _board(occupied: int = 3, unlocked: int = 7):
    """构造一个只有 `unlocked_count`/`occupied_count` 有意义的假棋盘快照。"""
    from wechat_helper.board_detector import BoardSnapshot, SlotState

    slots = (
        (SlotState.OCCUPIED,) * occupied
        + (SlotState.EMPTY,) * (unlocked - occupied)
        + (SlotState.LOCKED,) * (12 - unlocked)
    )
    return BoardSnapshot(slots=slots)


def _resources(summon: bool = True, upgrade: bool = True, summon_cost=30, upgrade_cost=100):
    from wechat_helper.resource_detector import ResourceSnapshot

    return ResourceSnapshot(
        can_afford_summon=summon,
        can_afford_upgrade=upgrade,
        coins=500,
        summon_cost=summon_cost,
        upgrade_cost=upgrade_cost,
    )


def _build_runner(
    *,
    controller: RuntimeController,
    tracker: _FakeTracker,
    detector: _FakeDetector | None = None,
    board_detector: _FakeDetector | None = None,
    resource_detector: _FakeDetector | None = None,
    clicks: list | None = None,
) -> AutomationRunner:
    # 宽限期置 0：这些用例要的是「未知页面立刻暂停」这一确定行为，
    # 宽限期本身另有专门用例覆盖（tests/test_team_workflow.py）。
    engine = TeamWorkflowEngine(
        controller=controller, min_confidence=0.88, unknown_grace_seconds=0.0
    )
    executor = ActionExecutor(
        controller=controller,
        click_points={
            "主城合作模式入口": (100, 200),
            "挑战按钮": (150, 900),
            "召唤按钮": (390, 1010),
            "强化按钮": (200, 1010),
        },
        window_titles="永远的蔚蓝星球",
        find_window=lambda title: 100,
        is_window_foreground=lambda hwnd: True,
        click=lambda hwnd, x, y: (clicks if clicks is not None else []).append((x, y)),
        dry_run=False,
        min_confidence=0.88,
        cooldown_seconds=0.0,
    )
    from wechat_helper.policy.battle_policy import MergeRules

    return AutomationRunner(
        controller=controller,
        tracker=tracker,
        detector=detector or _FakeDetector(),
        board_detector=board_detector or _FakeDetector(_board()),
        resource_detector=resource_detector or _FakeDetector(_resources()),
        engine=engine,
        executor=executor,
        # 与出厂三份方案一致（都是 5）。**不传的话下限会退化成 0**——那是
        # `MergeRules` 的默认值，含义是「合成不设门槛」，当成召唤下限用就变成
        # 「不铺场」，开局第一帧就去点强化。生产装配传的是 config.merge_rules。
        merge_rules=MergeRules(min_heroes_on_board=5),
    )


class TickWiringTests(unittest.TestCase):
    def test_confirmed_state_drives_click_through_the_whole_chain(self):
        controller = _running_controller()
        clicks: list = []
        runner = _build_runner(
            controller=controller, tracker=_FakeTracker("MAIN_CITY"), clicks=clicks
        )

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(report.state, "MAIN_CITY")
        self.assertEqual(report.intent.action, "主城合作模式入口")
        self.assertEqual(report.outcome, ActionOutcome.EXECUTED)
        self.assertEqual(clicks, [(100, 200)])

    def test_does_nothing_while_state_is_not_yet_confirmed(self):
        """已确认状态与本帧识别结果不一致时正处于切换中，本帧不产生任何动作。"""
        controller = _running_controller()
        clicks: list = []
        tracker = _FakeTracker(
            "MAIN_CITY",
            detection=PageDetectionResult(state="COOP_IDLE", confidence=0.95, anchor_hits={}),
        )
        runner = _build_runner(controller=controller, tracker=tracker, clicks=clicks)

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertIsNone(report.intent)
        self.assertEqual(clicks, [])
        self.assertEqual(controller.state, RuntimeState.RUNNING, msg="切换过程不应暂停")

    def test_detector_is_only_used_on_lobby_states(self):
        """非组队页不必做大厅检测，省一次模板匹配。"""
        controller = _running_controller()
        detector = _FakeDetector()
        runner = _build_runner(
            controller=controller, tracker=_FakeTracker("MAIN_CITY"), detector=detector
        )

        runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(detector.calls, 0)

    def test_detector_is_used_on_team_ready(self):
        controller = _running_controller()
        detector = _FakeDetector()
        runner = _build_runner(
            controller=controller, tracker=_FakeTracker("TEAM_READY"), detector=detector
        )

        runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(detector.calls, 1)

    def test_paused_controller_skips_the_tick_entirely(self):
        controller = RuntimeController()
        controller.start()
        controller.pause("pause_manual")
        tracker = _FakeTracker("MAIN_CITY")
        runner = _build_runner(controller=controller, tracker=tracker)

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertIsNone(report.intent)
        self.assertEqual(tracker.observed, [], msg="暂停时不应继续做识别")


class BattleWiringTests(unittest.TestCase):
    """BATTLE 页面：棋盘 + 资源两个识别结果合成 `BattleSnapshot` 喂给引擎。"""

    def test_battle_detectors_are_only_used_on_the_battle_state(self):
        controller = _running_controller()
        board, resources = _FakeDetector(_board()), _FakeDetector(_resources())
        runner = _build_runner(
            controller=controller,
            tracker=_FakeTracker("MAIN_CITY"),
            board_detector=board,
            resource_detector=resources,
        )

        runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual((board.calls, resources.calls), (0, 0))

    def test_summon_is_clicked_through_the_whole_chain(self):
        controller = _running_controller()
        clicks: list = []
        runner = _build_runner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            board_detector=_FakeDetector(_board(occupied=3, unlocked=7)),
            resource_detector=_FakeDetector(_resources(summon_cost=30, upgrade_cost=100)),
            clicks=clicks,
        )

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(report.intent.action, "召唤按钮")
        self.assertEqual(report.outcome, ActionOutcome.EXECUTED)
        self.assertEqual(clicks, [(390, 1010)])

    def test_召唤更贵也先铺场_直到满足场上英雄数下限(self):
        """整条链路上验一遍使用者拍板的那条优先级。

        这条用例原名 `test_upgrade_panel_is_opened_when_summoning_costs_more`，
        断言的是「召唤 110 > 强化 100 就先强化」。实机日志证明那条排在英雄数
        之前是错的：开局场上只有 2 个英雄就去点强化，而开局费用倒挂很常见。
        规则已删，这里改成断言新行为——场上 3 个、下限 5，就该召唤。
        """
        controller = _running_controller()
        clicks: list = []
        runner = _build_runner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            board_detector=_FakeDetector(_board(occupied=3, unlocked=7)),
            resource_detector=_FakeDetector(_resources(summon_cost=110, upgrade_cost=100)),
            clicks=clicks,
        )

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(report.intent.action, "召唤按钮")
        self.assertEqual(clicks, [(390, 1010)])

    def test_full_board_stops_summoning(self):
        """已解锁格子全被占满时不能再召唤，应转为强化。"""
        controller = _running_controller()
        runner = _build_runner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            board_detector=_FakeDetector(_board(occupied=7, unlocked=7)),
            resource_detector=_FakeDetector(_resources(summon_cost=30, upgrade_cost=100)),
        )

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(report.intent.action, "强化按钮")


class MergeWiringTests(unittest.TestCase):
    """合成是唯一的拖动动作，坐标动态算出，不走 `click_points`。"""

    def _runner(self, controller, drags, *, slot_point=None):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        points = {4: (100, 620), 9: (180, 700)}
        engine = TeamWorkflowEngine(
            controller=controller,
            min_confidence=0.88,
            slot_point=slot_point if slot_point is not None else points.get,
        )
        executor = ActionExecutor(
            controller=controller,
            click_points={},
            window_titles="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: None,
            drag=lambda hwnd, x0, y0, x1, y1: drags.append((x0, y0, x1, y1)),
            dry_run=False,
            min_confidence=0.88,
            cooldown_seconds=0.0,
        )
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            board_detector=_FakeDetector(_board(occupied=3, unlocked=7)),
            resource_detector=_FakeDetector(_resources()),
            engine=engine,
            executor=executor,
        )

    def test_merge_drag_reaches_the_mouse_layer(self):
        from wechat_helper.policy.battle_policy import BattleSnapshot
        from wechat_helper.team_workflow import ACTION_MERGE

        controller = _running_controller()
        drags: list = []
        runner = self._runner(controller, drags)
        # 直接喂一份带可合成对的快照，绕开视觉层——本用例验证的是动作链路。
        runner._detect_battle = lambda frame: BattleSnapshot(  # noqa: SLF001
            hero_count=3, unlocked_slots=7, occupied_slots=3,
            can_afford_summon=True, can_afford_upgrade=True, merge_pair=(4, 9),
        )

        report = runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertEqual(report.intent.action, ACTION_MERGE)
        self.assertEqual(report.outcome, ActionOutcome.EXECUTED)
        self.assertEqual(drags, [(100, 620, 180, 700)])

    def test_build_wires_a_real_drag_implementation(self):
        """没接真实拖动时执行器会静默降级成 dry_run，合成就永远不会真的发生。"""
        runner = AutomationRunner.build(RuntimeController())

        self.assertIsNotNone(runner._executor._drag)  # noqa: SLF001

    def test_build_resolves_slot_coordinates(self):
        runner = AutomationRunner.build(RuntimeController())

        point = runner._engine.team_engine._slot_point(4)  # noqa: SLF001

        self.assertIsNotNone(point, msg="格位坐标换算必须接上，否则合成一律暂停")
        self.assertEqual(len(point), 2)


class HeroStarCapWiringTests(unittest.TestCase):
    """`hero_max_star` 必须真的传到合成决策里。

    这是又一处「配置读得出来但没人用」的接缝：`RuntimeConfig` 里有字段、
    校验也过，但 `_find_merge_pair` 调 `find_merge_pair(slots)` 时不带上限，
    结果配置写了等于没写——而配置层与策略层各自的单测都是绿的。
    """

    def _runner_with_caps(self, caps):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=MergeRules(
                heroes={
                    hero: HeroMergeRule(max_star=cap, min_keep=0)
                    for hero, cap in caps.items()
                },
                # 关掉「最少保留几个」，隔离验证星级上限本身；保留规则由
                # HeroMinKeepWiringTests 单独覆盖。
                default_hero=HeroMergeRule(min_keep=0),
            ),
        )

    def test_cap_blocks_the_merge_that_would_exceed_it(self):
        runner = self._runner_with_caps({"安妮": 3})
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertIsNone(runner._merge_pair_from_slots(slots))  # noqa: SLF001

    def test_without_a_cap_the_same_slots_do_merge(self):
        runner = self._runner_with_caps({})
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertEqual(runner._merge_pair_from_slots(slots), (0, 1))  # noqa: SLF001

    def test_build_reads_the_caps_from_the_real_config(self):
        from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, load_runtime_config

        runner = AutomationRunner.build(RuntimeController())

        expected = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH).merge_rules
        self.assertEqual(
            {h: r.max_star for h, r in runner._merge_rules.heroes.items()},  # noqa: SLF001
            {h: r.max_star for h, r in expected.heroes.items()},
        )


class HeroMinKeepWiringTests(unittest.TestCase):
    """`hero_min_keep` 同样必须真的传到合成决策里。"""

    def _runner_with_keeps(self, keeps):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=MergeRules(
                heroes={
                    hero: HeroMergeRule(min_keep=keep) for hero, keep in keeps.items()
                }
            ),
        )

    def test_reservation_blocks_the_last_pair(self):
        runner = self._runner_with_keeps({"雪姬": 1})
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertIsNone(runner._merge_pair_from_slots(slots))  # noqa: SLF001

    def test_three_on_board_may_merge(self):
        runner = self._runner_with_keeps({"雪姬": 1})
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertEqual(runner._merge_pair_from_slots(slots), (0, 1))  # noqa: SLF001

    def test_zero_lifts_the_reservation(self):
        runner = self._runner_with_keeps({"雪姬": 0})
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(runner._merge_pair_from_slots(slots), (0, 1))  # noqa: SLF001

    def test_build_reads_the_reservations_from_the_real_config(self):
        from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, load_runtime_config

        runner = AutomationRunner.build(RuntimeController())

        expected = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH).merge_rules
        self.assertEqual(
            {h: r.min_keep for h, r in runner._merge_rules.heroes.items()},  # noqa: SLF001
            {h: r.min_keep for h, r in expected.heroes.items()},
        )


def _star(level: int):
    from wechat_helper.star_detector import StarLevel

    return StarLevel(star=level, score=0.95, margin=0.2)


class _StubHeroDetector:
    def __init__(self, identities):
        self._identities = identities

    def identify_board(self, frame, board, *, mirrored=False):
        self.mirrored = mirrored
        return self._identities


class _StubStarDetector:
    def __init__(self, stars):
        self._stars = stars

    def detect_board(self, frame, board, identities, *, mirrored=False):
        self.mirrored = mirrored
        return self._stars

    def identify(self, frame, index, *, mirrored=False):
        return None


class MinHeroesBeforeMergeWiringTests(unittest.TestCase):
    """场上英雄总数门槛必须接到合成决策上，且用**棋盘格子状态**来数。"""

    def _runner(self, threshold, *, board_snapshot=None):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            board_detector=_FakeDetector(board_snapshot),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=MergeRules(
                heroes={"雪姬": HeroMergeRule(min_keep=0)},
                default_hero=HeroMergeRule(min_keep=0),
                min_heroes_on_board=threshold,
            ),
        )

    def test_threshold_blocks_merging_on_a_thin_board(self):
        runner = self._runner(6)
        slots = [("雪姬", 1), ("雪姬", 1), ("暴风", 1)]

        self.assertIsNone(runner._merge_pair_from_slots(slots))  # noqa: SLF001

    def test_merges_once_the_board_is_full_enough(self):
        runner = self._runner(6)
        slots = [("雪姬", 1), ("雪姬", 1)] + [("暴风", 1)] * 4

        self.assertEqual(runner._merge_pair_from_slots(slots), (0, 1))  # noqa: SLF001

    def test_counts_from_the_board_not_from_hero_recognition(self):
        """身份认不出的格子在 slots 里是 None，但棋盘知道那里站着人。

        照 slots 数会数成 2 个、挡下合成；用棋盘的 occupied_count 才对得上。
        """
        runner = self._runner(6)
        slots = [("雪姬", 1), ("雪姬", 1), None, None, None, None]

        blind = runner._merge_pair_from_slots(slots)  # noqa: SLF001
        informed = runner._merge_pair_from_slots(slots, heroes_on_board=6)  # noqa: SLF001

        self.assertIsNone(blind, msg="不给权威数量时按 slots 数，应挡下")
        self.assertEqual(informed, (0, 1), msg="给了权威数量就该放行")

    def test_find_merge_pair_passes_the_board_occupied_count(self):
        """整条链路：`_find_merge_pair` 必须把棋盘的 occupied_count 传下去。"""
        from wechat_helper.hero_detector import HeroIdentity

        runner = self._runner(6, board_snapshot=_board(occupied=6, unlocked=7))
        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero="雪姬", score=0.9)] * 2 + [None] * 4
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(1), _star(1)] + [None] * 4
        )

        pair = runner._find_merge_pair(_frame(), _board(occupied=6, unlocked=7))  # noqa: SLF001

        self.assertEqual(
            pair, (0, 1), msg="棋盘上有 6 个英雄，即便只认出 2 个身份也该允许合成"
        )

    def test_zero_threshold_keeps_the_old_behaviour(self):
        runner = self._runner(0)
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(runner._merge_pair_from_slots(slots), (0, 1))  # noqa: SLF001

    def test_build_reads_the_threshold_from_the_real_config(self):
        from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, load_runtime_config

        runner = AutomationRunner.build(RuntimeController())

        expected = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH).merge_rules
        self.assertEqual(runner._merge_rules.min_heroes_on_board, expected.min_heroes_on_board)  # noqa: SLF001


class ForcedMergeWiringTests(unittest.TestCase):
    """棋盘僵局的强制合成必须真的接通——它依赖 `unlocked_slots` 才判得出来。

    只传 `heroes_on_board` 而漏传 `unlocked_slots` 的话，僵局永远检测不到，
    这条规则等于不存在，而策略层的单测照样全绿。
    """

    def _runner(self, **overrides):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        kwargs = dict(
            merge_rules=MergeRules(
                # **这几条测的是接线，不是那道新闸。** 2026-09-06 起僵局破例不再
                # 碾过「明确列在配置里」的英雄的保护设置，所以这里刻意**不列**
                # 任何英雄、全走默认值——走默认值的照旧让路（出厂 `最少保留=1`
                # 在僵局里极其常见，把它也当保护等于把这条通道整个关掉）。
                # 列了的话测出来的就是那道闸，而接线断没断反而看不出来。
                # 用「棋盘未满不合成」当那条「常规路径合不了、僵局能合」的
                # 规则：它正是僵局仍然会豁免的那一条，于是这几条用例照旧只在
                # 僵局成立时才合得动。
                default_hero=HeroMergeRule(min_keep=0, merge_only_when_full=True),
                min_heroes_on_board=6,
                merge_priority=("雪姬", "安妮"),
            )
        )
        kwargs.update(overrides)
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            **kwargs,
        )

    @staticmethod
    def _confirmed(runner, slots, **counts):
        """连喂 `FORCED_MERGE_CONFIRM_FRAMES` 帧，返回确认之后的那一次结果。

        僵局强制合成现在要连续多帧确认才放行（起因见 2026-07-29 实机日志：单帧
        误读导致破例合出 4 星安妮）。本组用例关心的是「限制会不会让路、按什么
        顺序让路」，不是确认机制本身——那由 `ForcedMergeConfirmationWiringTests`
        单独覆盖，所以这里直接把确认窗口喂满。
        """
        from wechat_helper.policy.battle_policy import FORCED_MERGE_CONFIRM_FRAMES

        pair = None
        for _ in range(FORCED_MERGE_CONFIRM_FRAMES):
            pair = runner._merge_pair_from_slots(slots, **counts)  # noqa: SLF001
        return pair

    def test_deadlocked_board_merges_for_heroes_on_defaults(self):
        """七格坐满、只开了 7 格：走默认值的英雄照旧让路。

        **原名 `test_deadlocked_board_merges_despite_every_limit`。** 2026-09-06
        之前它断言的是「全部让路」——而那正是实机上把使用者明确保护的暴风合掉的
        那条路。现在「明确列在配置里」的英雄不再让路，没列的（走默认值）照旧。
        """
        runner = self._runner()
        slots = [("安妮", 3), ("安妮", 3)] + [("雪姬", 4)] * 5

        pair = self._confirmed(runner, slots, heroes_on_board=7, unlocked_slots=7)

        self.assertEqual(pair, (0, 1))

    def test_same_board_with_room_left_respects_the_limits(self):
        runner = self._runner()
        slots = [("安妮", 3), ("安妮", 3)] + [("雪姬", 4)] * 5

        pair = runner._merge_pair_from_slots(  # noqa: SLF001
            slots, heroes_on_board=7, unlocked_slots=9
        )

        self.assertIsNone(pair, msg="还有两格空着，不是僵局，上限照常生效")

    def test_priority_order_is_wired(self):
        runner = self._runner()
        slots = [("安妮", 1), ("安妮", 1), ("雪姬", 2), ("雪姬", 2)] + [("河掌柜", 4)] * 3

        pair = self._confirmed(runner, slots, heroes_on_board=7, unlocked_slots=7)

        self.assertEqual(pair, (2, 3), msg="雪姬排在安妮之前，即便安妮星级更低")

    def test_find_merge_pair_passes_the_unlocked_count(self):
        """整条链路：`_find_merge_pair` 必须把 unlocked_count 也传下去。"""
        from wechat_helper.hero_detector import HeroIdentity

        runner = self._runner()
        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero="安妮", score=0.9)] * 2
            + [HeroIdentity(hero="雪姬", score=0.9)] * 5
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(3), _star(3)] + [_star(4)] * 5
        )

        from wechat_helper.policy.battle_policy import FORCED_MERGE_CONFIRM_FRAMES

        for _ in range(FORCED_MERGE_CONFIRM_FRAMES):
            pair = runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=7))  # noqa: SLF001

        self.assertEqual(
            pair, (0, 1), msg="棋盘坐满且未开满 12，应强制合成——说明 unlocked 传到了"
        )

    def test_build_reads_the_priority_from_the_real_config(self):
        from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, load_runtime_config

        runner = AutomationRunner.build(RuntimeController())
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertEqual(
            runner._merge_rules.merge_priority,  # noqa: SLF001
            config.merge_rules.merge_priority,
        )
        self.assertEqual(runner._merge_rules, config.merge_rules)  # noqa: SLF001


class UnlockFloorWiringTests(unittest.TestCase):
    """已解锁格数的单调下界必须接在**生产路径**上，否则等于没做。

    实机日志里已解锁读数在单局 737 帧中下降了 110 次，而僵局判据
    正是「已解锁 < 12 且 占用 >= 已解锁」。策略层有 `BoardUnlockFloor` 但
    `_find_merge_pair` 不用它的话，纯逻辑单测照样全绿、实机照样破例合成——
    这个项目已经在「动作名 vs 区域名」「星级上限没传下去」上栽过两次。
    """

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=MergeRules(
                # **这几条测的是接线，不是那道新闸。** 2026-09-06 起僵局破例不再
                # 碾过「明确列在配置里」的英雄的保护设置，所以这里刻意**不列**
                # 任何英雄、全走默认值——走默认值的照旧让路（出厂 `最少保留=1`
                # 在僵局里极其常见，把它也当保护等于把这条通道整个关掉）。
                # 列了的话测出来的就是那道闸，而接线断没断反而看不出来。
                # 用「棋盘未满不合成」当那条「常规路径合不了、僵局能合」的
                # 规则：它正是僵局仍然会豁免的那一条，于是这几条用例照旧只在
                # 僵局成立时才合得动。
                default_hero=HeroMergeRule(min_keep=0, merge_only_when_full=True),
            ),
        )

    @staticmethod
    def _stub(runner):
        from wechat_helper.hero_detector import HeroIdentity

        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero="安妮", score=0.9)] * 2
            + [HeroIdentity(hero="雪姬", score=0.9)] * 7
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(3), _star(3)] + [_star(4)] * 7
        )

    def test_a_sustained_misread_cannot_trigger_a_forced_merge(self):
        """复刻日志第 161 行：连续 6 帧 9/10，随后读成 9/9 就破例合了两个 3 星安妮。

        **误读必须持续到超过确认窗口**，否则这条用例证明不了下界接上了——
        只夹一帧的话连续帧确认会先把它拦下来，把下界拆掉测试照样绿。
        （初版就是这么写的，拆掉接线验证时才发现它根本没在守。）
        """
        runner = self._runner()
        self._stub(runner)

        for _ in range(6):
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=10))  # noqa: SLF001
        pairs = [
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001
            for _ in range(4)
        ]

        self.assertEqual(
            pairs,
            [None] * 4,
            msg="已经见过 10 格，读成 9 格是误读——格子不会重新锁上，读多久都一样",
        )

    def test_a_real_unlock_is_still_followed(self):
        """抬的是下界不是钉死读数：真解锁了要立刻跟上。

        守的是「把下界实现成『第一帧读数说了算』或误用 min()」这类反向错误——
        那样解锁之后僵局就永远判不出来，棋盘真锁死时没人救。
        """
        runner = self._runner()
        self._stub(runner)

        runner._find_merge_pair(_frame(), _board(occupied=5, unlocked=7))  # noqa: SLF001
        pairs = [
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001
            for _ in range(3)
        ]

        self.assertEqual(pairs[-1], (0, 1), msg="9 格比历史 7 格更高，是真解锁，僵局成立")

    def test_leaving_the_battle_resets_the_floor(self):
        """把上一局的 12 格带进新的一局，僵局就再也判不出来，棋盘真锁死时没人救。"""
        runner = self._runner()
        self._stub(runner)
        runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=12))  # noqa: SLF001

        runner._tracker = _FakeTracker("TEAM_LOBBY_EMPTY")  # noqa: SLF001
        runner.tick(_frame(), timestamp_ms=1000.0)

        runner._tracker = _FakeTracker("BATTLE")  # noqa: SLF001
        for _ in range(3):
            pair = runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=7))  # noqa: SLF001
        self.assertEqual(pair, (0, 1), msg="新的一局应从 7 格重新起算")

    def test_switching_pages_inside_a_battle_does_not_reset(self):
        """战斗内换页（强化面板、宝箱）不算离开战斗，清零会让下界白记。"""
        runner = self._runner()
        self._stub(runner)
        runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=10))  # noqa: SLF001

        runner._tracker = _FakeTracker("UPGRADE_SELECTION")  # noqa: SLF001
        runner.tick(_frame(), timestamp_ms=1000.0)

        runner._tracker = _FakeTracker("BATTLE")  # noqa: SLF001
        pairs = [
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001
            for _ in range(4)
        ]
        self.assertEqual(pairs, [None] * 4, msg="下界应当还记得 10 格")


class BoardFullWiringTests(unittest.TestCase):
    """「棋盘未满不合成」用**纠正后的下界**判断，与僵局判定同一个数。

    **这条在 2026-08-10 翻转过一次，翻转的理由要留着。**

    原先用的是本帧原始读数，来自实机回归（2026-07-29 10:54）：棋盘反复读到
    10/12、11/12，占用够不着被抬高的 12，设了这条规则的安妮一次都合不了；
    而已解锁已达 12 时僵局逃生通道按设计关闭，于是永久卡住。

    翻回来的理由有两条：

    1. **不自洽。** 那条做法要求相信一个比历史最大值还小的读数，而
       `BoardUnlockFloor` 的全部前提正是「格子只会解锁、绝不会重新锁上，读少了
       就是读错了」。同一帧同一个数，僵局那边判定为错、这边当成真。
    2. **代价不对称。** 实机 2026-08-10 15:35:33：一帧把已解锁低报成 7（下界
       10），「坐满」于是成立，暴风被合掉——**合成不可逆**。反过来判成「没坐满」
       只是这个英雄暂时不合，真锁死了还有僵局通道破例。而低报正是当前识别层
       已知的失败形态（空台座被下面那一格的英雄顶上来挡住）。

    **残留风险写在这里**：下界一旦真的达到 12（格子全开），僵局通道按设计关闭，
    此时若占用被低报，这个英雄就会一直不合——那正是 10:54 的形态。真再遇上，
    该修的是占用读数或僵局通道的 `< 12` 那条，而不是回到「相信更小的读数」。
    """

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=MergeRules(
                heroes={
                    "安妮": HeroMergeRule(max_star=3, min_keep=0, merge_only_when_full=True)
                },
                default_hero=HeroMergeRule(min_keep=0),
            ),
        )

    @staticmethod
    def _stub(runner, count):
        from wechat_helper.hero_detector import HeroIdentity

        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero="安妮", score=0.9)] * 2
            + [HeroIdentity(hero="雪姬", score=0.9)] * (count - 2)
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(1), _star(1)] + [_star(4)] * (count - 2)
        )

    def test_低于下界的读数不再解除这条规则(self):
        """见过 12 格之后又读成 11——那是读错了，不是格子锁回去了。"""
        runner = self._runner()
        self._stub(runner, 11)
        # 先见过 12 格，把下界顶上去。
        runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=12))  # noqa: SLF001

        pair = runner._find_merge_pair(_frame(), _board(occupied=11, unlocked=11))  # noqa: SLF001

        self.assertIsNone(
            pair, msg="下界说有 12 格、只坐了 11 个，就是还空着一格"
        )

    def test_占用真的追上下界就合(self):
        """这条规则本身没被改坏：坐满了照样合。"""
        runner = self._runner()
        self._stub(runner, 12)
        runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=12))  # noqa: SLF001

        pair = runner._find_merge_pair(_frame(), _board(occupied=12, unlocked=12))  # noqa: SLF001

        self.assertEqual(pair, (0, 1), msg="12 个英雄坐满 12 格，没有空位，就该合")

    def test_room_left_still_holds_the_hero_back(self):
        runner = self._runner()
        self._stub(runner, 10)

        pair = runner._find_merge_pair(_frame(), _board(occupied=10, unlocked=12))  # noqa: SLF001

        self.assertIsNone(pair, msg="还空着两格，这条规则本身没被削弱")


class 队长票不够就改当队员Tests(unittest.TestCase):
    """合作券（队长票）不够时，本次运行不再当队长（使用者拍板 2026-08-10）。

    **降级不是翻一个开关，是整套换角色。** `merge_rules`/`skill_priorities`/
    `mount_plan` 都是**加载期**按 `team_mode` 解析好的（`config.py` 的
    `_active_role`）；只把路线切成队员，就会「走队员路线、却整局用队长的合成
    规则与技能顺序」——那正是 CLAUDE.md 里记着的那次实机故障，当时 `--check`
    与运行日志还都照着队长那份印，「改了配置没反应」连个线索都没有。

    所以这里的用例**从配置推导期望再比对**，而不是写死某个角色的数值：写死的话
    使用者一改方案就红，而那既不是回归也不是配置错误。
    """

    @staticmethod
    def _config():
        from wechat_helper.config import load_runtime_config

        return load_runtime_config()

    def _runner(self, *, readings, member_enabled=True):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.config import TeamMode
        from wechat_helper.team_workflow import TeamWorkflowEngine

        config = self._config()
        controller = _running_controller()
        engine = TeamWorkflowEngine(
            controller=controller,
            min_confidence=0.88,
            team_mode=TeamMode.CAPTAIN_RECRUIT,
            skill_priorities=config.roles["队长"].skill_priorities,
            mount_plan=config.roles["队长"].mount_plan,
        )
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("COOP_IDLE"),
            detector=_FakeDetector(),
            engine=engine,
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            merge_rules=config.roles["队长"].merge_rules,
            ticket_detector=_StubTicketDetector(readings),
            role_settings=config.roles,
            can_demote_to_member=member_enabled,
        ), engine

    def _run(self, runner, frames):
        for index in range(frames):
            runner.tick(_frame(), timestamp_ms=index * 150.0)

    def test_票足时照旧当队长(self):
        runner, engine = self._runner(readings=[29, 29, 29])

        self._run(runner, 3)

        from wechat_helper.config import TeamMode

        self.assertIs(engine.team_mode, TeamMode.CAPTAIN_RECRUIT)

    def test_连着两帧没票就改当队员(self):
        runner, engine = self._runner(readings=[0, 0])

        self._run(runner, 2)

        from wechat_helper.config import TeamMode

        self.assertIs(engine.team_mode, TeamMode.MEMBER_JOIN)

    def test_换的是整套角色设置一样都不能漏(self):
        """漏接一项时校验照过、日志照样安静——那是这个项目栽过的坑。"""
        runner, engine = self._runner(readings=[0, 0])
        expected = self._config().roles["队员"]

        self._run(runner, 2)

        self.assertEqual(runner._merge_rules, expected.merge_rules)  # noqa: SLF001
        self.assertEqual(engine._skill_priorities, expected.skill_priorities)  # noqa: SLF001
        self.assertEqual(engine._mount_plan, expected.mount_plan)  # noqa: SLF001

    def test_一帧没票还不换(self):
        """一次误读不该把整晚锁死在队员模式。"""
        runner, engine = self._runner(readings=[0])

        self._run(runner, 1)

        from wechat_helper.config import TeamMode

        self.assertIs(engine.team_mode, TeamMode.CAPTAIN_RECRUIT)

    def test_只当队长时不换而是停手(self):
        """没处可降就安静等着，日常任务照做——与体力不够那条同一种处置。"""
        runner, engine = self._runner(readings=[0, 0], member_enabled=False)

        self._run(runner, 2)

        from wechat_helper.config import TeamMode

        self.assertIs(engine.team_mode, TeamMode.CAPTAIN_RECRUIT)
        self.assertTrue(engine.captain_barred)

    def test_停手但不暂停(self):
        """等票是常态不是异常，暂停等于每次都要人工按 F8。"""
        runner, engine = self._runner(readings=[0, 0], member_enabled=False)

        self._run(runner, 2)

        self.assertIs(runner._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_被拦下之后不再产生开始挑战(self):
        runner, engine = self._runner(readings=[0, 0], member_enabled=False)
        self._run(runner, 2)

        intent = engine.step("COOP_IDLE", confidence=0.95)

        self.assertIsNone(intent)


class _StubTicketDetector:
    def __init__(self, readings):
        self._readings = list(readings)
        self.calls = 0

    def read(self, frame):
        self.calls += 1
        if not self._readings:
            return None
        return self._readings.pop(0)


class 一帧低报不得解除棋盘未满不合成Tests(unittest.TestCase):
    """实机 2026-08-10 15:35:33：`场上 7/10 格` 却把设了这条规则的暴风合掉了。

    同一局 40 秒前（15:34:52，`场上 8/9 格`）日志还明明白白写着
    「暴风2星被挡（棋盘未满不合成）」——配置是对的、也确实生效过。

    **病根是「坐满」有两套算法，各用各的已解锁格数：**

        僵局判定        用**跨帧纠正后**的下界（10）→ 7 >= 10 不成立 → 不是僵局
        棋盘未满不合成  用**本帧原始读数**          → 读成 7 → 判成坐满 → 规则解除

    于是日志印着 `7/10`（没坐满），决策却按「坐满」走，两者对不上——人对着
    日志根本查不出它为什么合。而低报正是当前识别层已知的失败形态（空台座被
    下面那一格的英雄顶上来挡住，见 CLAUDE.md）。

    合成不可逆，而「不合成」有僵局通道兜底，所以两处统一到下界那一套。
    """

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            # 实机那份队员方案里暴风的四项，照抄。
            merge_rules=MergeRules(
                heroes={
                    "暴风": HeroMergeRule(
                        max_star=3,
                        min_keep=2,
                        max_total_star=12,
                        merge_only_when_full=True,
                    )
                },
                default_hero=HeroMergeRule(min_keep=0),
            ),
        )

    @staticmethod
    def _stub(runner):
        """15:35:33 那一帧认出来的六格，顺序照日志。"""
        from wechat_helper.hero_detector import HeroIdentity

        heroes = ["暴风", "剑仙", "暴风", "雪姬", "暴风", "暴风"]
        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero=h, score=0.9) for h in heroes]
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(2), None, _star(3), _star(1), _star(3), _star(2)]
        )

    def test_低报的那一帧不合暴风(self):
        runner = self._runner()
        self._stub(runner)
        # 先让下界见过 10 格（实机上它就是这么来的），再喂那一帧低报成 7 的读数。
        runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=10))  # noqa: SLF001

        pair = runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=7))  # noqa: SLF001

        self.assertIsNone(
            pair, msg="下界说有 10 格、只坐了 7 个，就是还空着；这一帧读成 7 是低报"
        )

    def test_理由要说是棋盘未满不合成(self):
        """挡下来还不够——得说对是哪一条挡的，否则下次照样查不出来。"""
        runner = self._runner()
        self._stub(runner)
        board = _board(occupied=7, unlocked=7)
        runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=10))  # noqa: SLF001

        decision, _unlocked = runner._merge_decision_from_slots(  # noqa: SLF001
            runner._board_slots(_frame(), board),  # noqa: SLF001
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertIn("棋盘未满不合成", "；".join(decision.rejected))


class ForcedMergeConfirmationWiringTests(_明细开着):
    """破例合成必须连续多帧确认。单调下界治不了「连着几帧一起读错」。"""

    def _runner(self):
        return UnlockFloorWiringTests._runner(self)

    def test_one_stuck_frame_does_not_break_the_star_cap(self):
        runner = self._runner()
        UnlockFloorWiringTests._stub(runner)

        pair = runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001

        self.assertIsNone(pair, msg="一帧就破例，正是实机上合出 4 星安妮的方式")

    def test_a_persistent_deadlock_still_breaks_through(self):
        """确认不是禁止——棋盘真卡住时必须放行，否则再也召唤不了。"""
        runner = self._runner()
        UnlockFloorWiringTests._stub(runner)

        pairs = [
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001
            for _ in range(3)
        ]

        self.assertEqual(pairs[-1], (0, 1))
        self.assertEqual(pairs[:-1], [None, None])

    def test_the_held_back_frames_say_why_in_the_log(self):
        runner = self._runner()
        UnlockFloorWiringTests._stub(runner)

        with self.assertLogs("wechat_helper", level=logging.INFO) as logs:
            runner._find_merge_pair(_frame(), _board(occupied=9, unlocked=9))  # noqa: SLF001

        self.assertTrue(
            any("待确认" in line for line in logs.output),
            msg=f"不动作的时候更需要解释自己：{logs.output}",
        )


class MergeDecisionLoggingTests(_明细开着):
    """合成决策必须把「场上什么局面、为什么合这一对」写进日志。

    实机上使用者看到两个 3 星暴风被合掉（明明设了最高星级 3），日志里只有
    「合成拖动 executed」，无从判断是配置没生效还是规则如此——实际是僵局
    强制合成。理由不写出来，配置就没法验证。
    """

    def _runner(self, **overrides):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.hero_detector import HeroIdentity
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        runner = AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            **overrides,
        )
        runner._hero_detector = _StubHeroDetector(  # noqa: SLF001
            [HeroIdentity(hero="暴风", score=0.9)] * 2
            + [HeroIdentity(hero="雪姬", score=0.9)] * 5
        )
        runner._star_detector = _StubStarDetector(  # noqa: SLF001
            [_star(3), _star(3)] + [_star(4)] * 5
        )
        return runner

    def test_logs_the_board_and_the_reason(self):
        runner = self._runner(
            merge_rules=MergeRules(heroes={"暴风": HeroMergeRule(max_star=3, min_keep=0)})
        )

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=7))  # noqa: SLF001

        text = "\n".join(captured.output)
        self.assertIn("暴风", text, msg=f"要写清场上局面，实际：{text}")
        self.assertIn("僵局", text, msg=f"要写清依据哪条规则，实际：{text}")

    def test_logs_why_nothing_was_merged(self):
        """不合成时更要说明原因——不动作比动作更难判断是否正常。"""
        runner = self._runner(
            merge_rules=MergeRules(heroes={"暴风": HeroMergeRule(max_star=3, min_keep=0)})
        )

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            # 还有空格，不是僵局；暴风 3 星撞上限，雪姬 4 星不可合 → 合不了
            runner._find_merge_pair(_frame(), _board(occupied=7, unlocked=9))  # noqa: SLF001

        text = "\n".join(captured.output)
        self.assertIn("最高星级", text, msg=f"要说清是哪条设置挡下的，实际：{text}")

    def test_does_not_repeat_the_same_reason_every_frame(self):
        """同一局面每帧刷屏会把日志淹掉——重复的原因只记一次。"""
        runner = self._runner(
            merge_rules=MergeRules(heroes={"暴风": HeroMergeRule(max_star=3, min_keep=0)})
        )
        board = _board(occupied=7, unlocked=9)

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            for _ in range(5):
                runner._find_merge_pair(_frame(), board)  # noqa: SLF001

        merge_lines = [line for line in captured.output if "合成" in line]
        self.assertEqual(len(merge_lines), 1, msg=f"重复记了：{merge_lines}")


class UnknownStarKeepsIdentityTests(unittest.TestCase):
    """星级认不出时，**英雄身份不能跟着一起丢掉**。

    「在场最少保留几个」是按数量判的。原实现在星级为 `None` 时直接
    `slots.append(None)`，把已经认出来的英雄身份也扔了——三个雪姬里有一个
    星级没认出来，就会被数成两个，于是本该允许的合成被无谓地拒掉。
    星级未知率实测约 12.5%，三个里有一个未知的概率约三分之一，不是边角情况。
    """

    def test_slot_with_known_hero_but_unknown_star_is_reported(self):
        from wechat_helper.hero_detector import HeroIdentity

        runner = AutomationRunner(
            controller=_running_controller(),
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=_FakeDetector(),
            executor=_FakeDetector(),
            hero_detector=_StubHeroDetector([HeroIdentity(hero="雪姬", score=0.9)] * 3),
            star_detector=_StubStarDetector([_star(1), _star(1), None]),
        )

        slots = runner._board_slots(_frame(), board=None)  # noqa: SLF001

        self.assertEqual(slots, [("雪姬", 1), ("雪姬", 1), ("雪姬", None)])


class ScaleIndependenceTests(unittest.TestCase):
    """画面尺寸与模板取材尺度不一致时，必须自适应而不是失效。

    实机首跑暴露的问题有两层，`client_size` 配错只是表象：

    1. **识别**：锚点模板按参考截图（598×1116）裁取，而实机画面可能是任意
       尺寸——显示缩放 125% 下是 601×1124，关掉缩放是 481×899。模板比搜索区
       大时匹配直接失败，只表现为「页面状态 UNKNOWN」；
    2. **点击**：点击坐标原先由 `config.client_size` 换算，与实际画面尺寸无关。
       这一条更危险——识别失败只是不动，坐标错位却会在 `dry_run` 关掉后**点到
       错误的位置**。

    因此：识别前把画面缩放到参考尺度，点击坐标按**实际**尺寸换算。这样无论
    显示缩放多少、窗口多大都能跑，不必要求用户改系统设置。
    """

    def test_frame_is_scaled_to_the_reference_size_before_recognition(self):
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        controller = _running_controller()
        tracker = _FakeTracker("MAIN_CITY")
        runner = _build_runner(controller=controller, tracker=tracker)

        runner.tick(Image.new("RGB", (481, 899), (10, 10, 10)), timestamp_ms=1000.0)

        self.assertEqual(tracker.frames[-1].size, REFERENCE_CLIENT_SIZE)

    def test_a_frame_already_at_reference_size_is_not_resampled(self):
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        controller = _running_controller()
        tracker = _FakeTracker("MAIN_CITY")
        runner = _build_runner(controller=controller, tracker=tracker)
        original = Image.new("RGB", REFERENCE_CLIENT_SIZE, (10, 10, 10))

        runner.tick(original, timestamp_ms=1000.0)

        self.assertIs(tracker.frames[-1], original, msg="尺寸已对就不该多做一次重采样")

    def test_click_points_follow_the_actual_frame_size(self):
        """点击坐标必须随实际画面尺寸走，而不是配置里的 client_size。"""
        controller = _running_controller()
        clicks: list = []
        runner = AutomationRunner.build(
            controller,
            runtime_config=_config(dry_run=False, action_cooldown_seconds=0.001),
        )
        runner._executor._cooldown_seconds = 0.0  # noqa: SLF001 - 两次 tick 间隔不到 1 毫秒
        runner._executor._find_window = lambda title: 100  # noqa: SLF001
        runner._executor._is_window_foreground = lambda hwnd: True  # noqa: SLF001
        runner._executor._click = lambda hwnd, x, y: clicks.append((x, y))  # noqa: SLF001
        runner._tracker = _FakeTracker("MAIN_CITY")  # noqa: SLF001

        runner.tick(Image.new("RGB", (481, 899), (10, 10, 10)), timestamp_ms=1000.0)
        small = clicks[-1]
        runner.tick(Image.new("RGB", (962, 1798), (10, 10, 10)), timestamp_ms=2000.0)
        large = clicks[-1]

        self.assertLess(small[0], large[0], msg="画面变大时点击点也应随之变大")
        self.assertAlmostEqual(large[0] / small[0], 2.0, delta=0.05)
        self.assertAlmostEqual(large[1] / small[1], 2.0, delta=0.05)


class UnknownPageCaptureTests(unittest.TestCase):
    """认不出页面而暂停时，把那一帧存下来。

    实机排查到目前为止，每次卡住都要用户手动截图再发过来——而卡住的那一刻
    往往转瞬即逝（队友会退、页面会跳），常常抓不到。程序自己就握着那一帧，
    没有理由让人去补。

    存下来的画面是唯一能说明「它到底看见了什么」的证据：页面认不出可能是
    素材缺、可能是阈值紧、也可能是真的撞上了没见过的界面，光看日志分不出。
    """

    def _runner_with_cache(self, controller, cache_dir):
        runner = _build_runner(controller=controller, tracker=_FakeTracker(UNKNOWN_STATE))
        runner._unknown_capture_dir = cache_dir  # noqa: SLF001
        return runner

    def test_saves_the_frame_when_pausing_on_an_unknown_page(self):
        import tempfile
        from pathlib import Path

        controller = _running_controller()
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner_with_cache(controller, Path(tmp))

            runner.tick(_frame(), timestamp_ms=1000.0)

            saved = list(Path(tmp).glob("*.png"))
            self.assertEqual(len(saved), 1, msg=f"应存下一张现场截图：{saved}")

    def test_does_not_save_when_the_page_is_recognised(self):
        import tempfile
        from pathlib import Path

        controller = _running_controller()
        with tempfile.TemporaryDirectory() as tmp:
            runner = _build_runner(controller=controller, tracker=_FakeTracker("MAIN_CITY"))
            runner._unknown_capture_dir = Path(tmp)  # noqa: SLF001

            runner.tick(_frame(), timestamp_ms=1000.0)

            self.assertEqual(list(Path(tmp).glob("*.png")), [])

    def test_keeps_only_a_bounded_number_of_captures(self):
        """现场截图不能无限堆积，否则跑一晚上就占满磁盘。"""
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            for index in range(6):
                controller = _running_controller()
                runner = self._runner_with_cache(controller, Path(tmp))
                runner._max_unknown_captures = 3  # noqa: SLF001
                runner.tick(_frame(), timestamp_ms=1000.0 + index)

            self.assertLessEqual(len(list(Path(tmp).glob("*.png"))), 3)


class LogVolumeTests(_明细开着):
    """日志要能读。实机首次跑通后，一秒钟刷四条重复日志，真正的信息被淹没。

    两处噪音，性质不同：

    1. **冷却拒绝记成了 WARNING**。冷却是正常的流控——上层每帧都会产生同一个
       意图，执行器按冷却节流本就是设计如此。把它记成警告，会让使用者习惯性
       忽略 WARNING，真出问题时反而看不见；
    2. **同一个意图每帧重复打 INFO**。页面没变化时它就是同一句话，说一次即可。
    """

    def _spam_runner(self, controller, clicks):
        runner = _build_runner(
            controller=controller, tracker=_FakeTracker("MAIN_CITY"), clicks=clicks
        )
        runner._executor._cooldown_seconds = 999.0  # noqa: SLF001 - 必进冷却
        return runner

    def test_cooldown_rejection_is_not_a_warning(self):
        controller = _running_controller()
        runner = self._spam_runner(controller, [])
        runner.tick(_frame(), timestamp_ms=1000.0)  # 首次执行，占住冷却

        with self.assertLogs("wechat_helper", level=logging.DEBUG) as captured:
            report = runner.tick(_frame(), timestamp_ms=1100.0)

        self.assertEqual(report.outcome, ActionOutcome.REJECTED_COOLDOWN)
        warnings = [line for line in captured.output if line.startswith("WARNING")]
        self.assertEqual(warnings, [], msg=f"冷却不该报警告：{warnings}")

    def test_other_rejections_are_still_warnings(self):
        """降噪不能把真正的问题一起降掉——未登记坐标仍必须是警告。"""
        controller = _running_controller()
        runner = _build_runner(controller=controller, tracker=_FakeTracker("COOP_IDLE"))

        with self.assertLogs("wechat_helper", level=logging.WARNING) as captured:
            runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertIn("未登记坐标", "\n".join(captured.output))

    def test_an_unchanged_intent_is_logged_once(self):
        controller = _running_controller()
        runner = self._spam_runner(controller, [])

        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            for index in range(5):
                runner.tick(_frame(), timestamp_ms=1000.0 + index * 100)

        produced = [line for line in captured.output if "产生动作意图" in line]
        self.assertEqual(len(produced), 1, msg=f"重复意图应只记一次：{produced}")

    def test_a_changed_intent_is_logged_again(self):
        """降噪不能让状态真的变化时也不吭声。"""
        controller = _running_controller()
        runner = self._spam_runner(controller, [])
        runner.tick(_frame(), timestamp_ms=1000.0)

        runner._tracker = _FakeTracker("TEAM_LOBBY_EMPTY")  # noqa: SLF001
        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            runner.tick(_frame(), timestamp_ms=1100.0)

        self.assertTrue(any("产生动作意图" in line for line in captured.output))


class LoggingTests(_明细开着):
    """关键环节必须留下日志——否则实机运行时无法判断程序为什么停。"""

    def test_pause_reason_is_logged(self):
        controller = _running_controller()
        runner = _build_runner(controller=controller, tracker=_FakeTracker(UNKNOWN_STATE))

        with self.assertLogs("wechat_helper", level=logging.WARNING) as captured:
            runner.tick(_frame(), timestamp_ms=1000.0)

        self.assertTrue(
            any("pause_unknown_state" in line for line in captured.output),
            msg=f"暂停原因未出现在日志中：{captured.output}",
        )

    def test_state_and_action_are_logged(self):
        controller = _running_controller()
        runner = _build_runner(controller=controller, tracker=_FakeTracker("MAIN_CITY"))

        with self.assertLogs("wechat_helper", level=logging.INFO) as captured:
            runner.tick(_frame(), timestamp_ms=1000.0)

        joined = "\n".join(captured.output)
        self.assertIn("MAIN_CITY", joined)
        self.assertIn("主城合作模式入口", joined)

    def test_rejected_action_is_logged_with_reason(self):
        """被安全门控拒绝的动作必须留痕，且能看出拒绝原因。"""
        controller = _running_controller()
        tracker = _FakeTracker("COOP_IDLE")  # 该动作未登记坐标，会被门控拒绝
        runner = _build_runner(controller=controller, tracker=tracker)

        with self.assertLogs("wechat_helper", level=logging.WARNING) as captured:
            runner.tick(_frame(), timestamp_ms=1000.0)

        joined = "\n".join(captured.output)
        self.assertIn("合作模式开始挑战", joined)
        self.assertIn("未登记坐标", joined)


class ProductionWiringTests(unittest.TestCase):
    """`build()` 是常驻程序真正走的装配路径，必须有测试执行到。

    它会加载真实的 `config/runtime.json`、`config/regions.json`、页面签名与
    参考截图；缺任何一项都应在这里暴露，而不是等到实机启动才发现。
    """

    def test_build_assembles_runner_from_real_config(self):
        controller = RuntimeController()

        runner = AutomationRunner.build(controller)

        self.assertIsInstance(runner, AutomationRunner)

    def test_build_registers_click_points_for_every_captain_recruit_action(self):
        from wechat_helper.actions import (
            ALWAYS_FORBIDDEN_CLICK_ACTIONS,
            OPTIONAL_CLICK_ACTIONS,
        )
        from wechat_helper.config import load_runtime_config
        from wechat_helper.team_workflow import (
            ACTION_ENTER_COOP_MODE,
            ACTION_OPEN_UPGRADE,
            ACTION_START_BATTLE,
            ACTION_SUMMON,
        )

        runner = AutomationRunner.build(RuntimeController())

        registered = runner._executor._click_points  # noqa: SLF001 - 断言装配结果
        self.assertIn(ACTION_ENTER_COOP_MODE, registered)
        self.assertIn(ACTION_START_BATTLE, registered)
        self.assertIn(ACTION_SUMMON, registered)
        self.assertIn(ACTION_OPEN_UPGRADE, registered)
        self.assertEqual(
            ALWAYS_FORBIDDEN_CLICK_ACTIONS & registered.keys(),
            set(),
            msg="任何配置下都禁止点击的动作（请离）不得出现在点击点表中",
        )
        # 「双倍奖励按钮」是**可选**动作：`领取双倍奖励` 开着时它就该登记，关着时不该。
        # 原先这里拿默认禁令（含可选项）一刀切，等于假定仓库里那份配置永远是关着的
        # ——使用者一打开就红。断言跟着配置走才测得到真正的规则。
        optional_expected = (
            OPTIONAL_CLICK_ACTIONS
            if load_runtime_config().claim_double_reward
            else set()
        )
        self.assertEqual(
            OPTIONAL_CLICK_ACTIONS & registered.keys(),
            optional_expected,
            msg="可选动作的登记与否必须跟着「领取双倍奖励」走",
        )


class ClientSizeCheckTests(unittest.TestCase):
    """自检的对象已从「尺寸」改为「宽高比」。

    尺寸不再是问题：识别统一缩放到参考尺度、点击按实际尺寸换算，画面多大都能
    跑。继续按尺寸告警只是噪音。真正还会出问题的是**比例**——等比缩放不损失
    几何关系，非等比会把画面拉伸变形，模板匹配随之变差。
    """

    def test_any_size_on_the_reference_aspect_ratio_passes(self):
        """实测过的四种尺寸都应通过：显示缩放、窗口大小、换电脑都不该影响。"""
        controller = _running_controller()
        runner = _build_runner(controller=controller, tracker=_FakeTracker("MAIN_CITY"))

        for size in ((598, 1116), (481, 899), (601, 1124), (962, 1795)):
            with self.subTest(size=size):
                self.assertTrue(runner.check_client_size(size))

    def test_a_stretched_window_is_reported(self):
        controller = _running_controller()
        runner = _build_runner(controller=controller, tracker=_FakeTracker("MAIN_CITY"))

        with self.assertLogs("wechat_helper", level=logging.WARNING) as captured:
            matched = runner.check_client_size((800, 900))

        self.assertFalse(matched)
        self.assertIn("宽高比", "\n".join(captured.output))


if __name__ == "__main__":
    unittest.main()


class MergeLogVolumeTests(_明细开着):
    """合成日志必须压得住量——它占了实机日志的 89%。

    实测一局 827 行日志里有 **737 行是合成决策**，其余（页面状态、动作意图与
    结果）加起来才 90 行。所以"精简日志"要精简的就是这里，别处省不出东西。

    原来的去重键是**整条消息**，而消息里带着逐格英雄星级——星级未知率约 12.5%，
    某一格从「3星」变成「?星」整条就不同了，于是每帧都算新内容、照记不误。
    改成只用**决策结果**（合了哪一对／为什么不合／挡下了谁）做键。

    但只跟上一条比还不够：局面会在两三种结论之间**来回抖**（实测「没有可合的
    一对」上榜 67 次），相邻去重挡不住交替。因此记住最近若干条，窗口内出现过
    就跳过。实测 737 → 53 行。

    **真正发生的合成永远不省。** 它是唯一会改变棋盘构成的动作，也是事后复盘
    配置对不对的唯一凭据；为了省几行把它压掉，等于把这套日志最有用的部分删了。
    """

    def _runner(self, **overrides):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.88),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.88,
            ),
            **overrides,
        )

    @staticmethod
    def _decision(reason, pair=None, rejected=()):
        from wechat_helper.policy.battle_policy import MergeDecision

        return MergeDecision(pair=pair, reason=reason, rejected=rejected)

    def _emit(self, runner, decisions, slots=None):
        slots = slots if slots is not None else [("雪姬", 1)]
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            logging.getLogger("wechat_helper").info("（占位，保证至少一条）")
            for index, decision in enumerate(decisions):
                # 每帧的逐格局面都略有不同——正是实机上让去重失效的那种抖动。
                jitter = slots + ([("暴风", None)] if index % 2 else [("暴风", 2)])
                runner._log_merge_decision(jitter, decision, 7, 9)  # noqa: SLF001
        return [line for line in captured.output if "合成决策" in line]

    def test_the_same_verdict_is_logged_once_even_as_the_board_jitters(self):
        runner = self._runner()
        same = [self._decision("没有可合的一对")] * 20

        logged = self._emit(runner, same)

        self.assertEqual(len(logged), 1, msg=f"同一个结论刷了 {len(logged)} 行")

    def test_two_verdicts_alternating_do_not_ping_pong(self):
        """局面在两种结论之间来回抖时，不能交替刷屏——只跟上一条比是挡不住的。"""
        runner = self._runner()
        a = self._decision("没有可合的一对")
        b = self._decision("没有可合的一对", rejected=("暴风3星被挡（最高星级=3）",))

        logged = self._emit(runner, [a, b] * 15)

        self.assertEqual(len(logged), 2, msg=f"来回抖动刷了 {len(logged)} 行")

    def test_a_genuinely_new_verdict_is_logged_immediately(self):
        """压的是重复，不是把日志关掉：新情况必须当场出现。"""
        runner = self._runner()
        decisions = [self._decision("没有可合的一对")] * 5
        decisions.append(self._decision("场上英雄数下限=5，当前只有 3 个"))

        logged = self._emit(runner, decisions)

        self.assertEqual(len(logged), 2)
        self.assertIn("场上英雄数下限", logged[-1])

    def test_an_actual_merge_is_never_suppressed(self):
        """真发生的合成一条都不能省——它是复盘配置对不对的唯一凭据。"""
        runner = self._runner()
        merge = self._decision("合 雪姬1星（同星级里最低，先合低星）", pair=(0, 1))

        logged = self._emit(runner, [merge] * 6)

        self.assertEqual(len(logged), 6, msg=f"合成被压掉了：只剩 {len(logged)} 行")

    def test_an_old_verdict_can_be_logged_again_later(self):
        """窗口滑过去之后允许再记一次，否则跑久了日志会彻底静默。"""
        from wechat_helper.runner import MERGE_LOG_WINDOW

        runner = self._runner()
        first = self._decision("没有可合的一对")
        others = [self._decision(f"情况{index}") for index in range(MERGE_LOG_WINDOW + 1)]

        logged = self._emit(runner, [first] + others + [first])

        self.assertIn("没有可合的一对", logged[-1])


class RecruitWiringTests(unittest.TestCase):
    """队员路线的视觉层必须真的接通。

    这是本项目已经栽过好几次的**接缝**：两边各自的单测全绿，装配处却漏了一根
    线。引擎在招募频道拿不到 `RecruitSnapshot` 时的设计行为是「这一帧不动作、
    也不暂停」——正是为了抢队伍点空这种常态。可一旦 runner 根本不去调检测器，
    表现就变成**永远**不动作、永远不报错、日志里只有一句「等下一帧」。
    """

    def _runner(self, state, *, recruit_detector, layers=("第10层",)):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine
        from wechat_helper.config import TeamMode

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker(state),
            detector=_FakeDetector(),
            recruit_detector=recruit_detector,
            engine=TeamWorkflowEngine(
                controller=controller,
                min_confidence=0.6,
                team_mode=TeamMode.MEMBER_JOIN,
                difficulty_layers=layers,
            ),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )

    class _StubDetector:
        def __init__(self, snapshot):
            self.snapshot = snapshot
            self.calls = 0

        def detect(self, frame):
            self.calls += 1
            return self.snapshot

    def test_the_recruit_snapshot_reaches_the_engine(self):
        from wechat_helper.policy.member_policy import RecruitSnapshot
        from wechat_helper.team_workflow import ACTION_JOIN_TEAM

        stub = self._StubDetector(
            RecruitSnapshot(picker_present=False, join_point=(312, 806))
        )
        runner = self._runner("RECRUIT_CHANNEL", recruit_detector=stub)

        report = runner.tick(_frame(), 1000.0)

        self.assertEqual(stub.calls, 1)
        self.assertIsNotNone(report.intent)
        self.assertEqual(report.intent.action, ACTION_JOIN_TEAM)
        self.assertEqual(report.intent.point, (312, 806))

    def test_the_picker_page_also_gets_a_snapshot(self):
        """弹框页拿不到快照会**暂停**，接缝断在这里的表现是流程直接停摆。"""
        from wechat_helper.policy.member_policy import DifficultyRow, RecruitSnapshot
        from wechat_helper.team_workflow import ACTION_TICK_DIFFICULTY_LAYER

        stub = self._StubDetector(
            RecruitSnapshot(
                picker_present=True,
                visible_layers=(DifficultyRow("第10层", False, point=(420, 630)),),
            )
        )
        runner = self._runner("RECRUIT_DIFFICULTY_PICKER", recruit_detector=stub)

        report = runner.tick(_frame(), 1000.0)

        self.assertEqual(stub.calls, 1)
        self.assertEqual(report.intent.action, ACTION_TICK_DIFFICULTY_LAYER)

    def test_pages_outside_the_recruit_flow_do_not_pay_for_the_detection(self):
        """每帧都跑一遍招募频道识别是白花的时间，何况战斗页每 150 毫秒一帧。"""
        stub = self._StubDetector(None)
        runner = self._runner("BATTLE", recruit_detector=stub)

        runner.tick(_frame(), 1000.0)

        self.assertEqual(stub.calls, 0)

    def test_the_assembled_runner_really_has_a_recruit_detector(self):
        """`AutomationRunner.build` 漏接的话，上面几条用桩的测试照样全绿。"""
        from wechat_helper.recruit_detector import RecruitDetector

        runner = AutomationRunner.build(controller=_running_controller())

        self.assertIsInstance(runner._recruit_detector, RecruitDetector)  # noqa: SLF001

    def test_the_member_difficulty_layers_reach_the_engine(self):
        """配置里那份「难度层数」不接过来，筛选就永远是空清单——直接去抢队。"""
        config = _config()

        runner = AutomationRunner.build(controller=_running_controller(), runtime_config=config)

        self.assertEqual(
            runner._engine.team_engine._difficulty_layers,  # noqa: SLF001
            config.roles["队员"].difficulty_layers,
        )

class MirroredBoardWiringTests(unittest.TestCase):
    """当队员时棋盘在右侧——三个识别器与**合成拖动的坐标**都得跟着镜像。

    这里一共三根线，漏任何一根都不会报错，只会安静地做错事：

    - 棋盘状态读成队友的 → 合成决策全部基于别人的场面；
    - 身份/星级读成队友的 → 同上，而且各自的单测照样全绿；
    - **拖动坐标没镜像 → 真的去拖队友的棋盘**。前两根线错了只是决策不对，
      这一根错了是把鼠标点到了不该点的地方。

    本项目已经在这类接缝上栽过好几次（`runner` 只认 `UPGRADE_SELECTION`、
    `min_state_confidence` 两处各算各的……），所以每根线都单独钉一条。
    """

    class _RecordingBoard:
        def __init__(self):
            self.calls = []

        def detect(self, frame, *, mirrored=False):
            self.calls.append(mirrored)
            from wechat_helper.board_detector import BoardSnapshot, SlotState

            return BoardSnapshot(slots=tuple([SlotState.LOCKED] * 12))

        def slot_region(self, index, *, mirrored=False):
            from wechat_helper.board_detector import BoardDetector

            return BoardDetector.build().slot_region(index, mirrored=mirrored)

    def _runner(self, mode, board):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            board_detector=board,
            resource_detector=_FakeDetector(_resources()),
            engine=TeamWorkflowEngine(
                controller=controller, min_confidence=0.6, team_mode=mode
            ),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )

    def test_the_member_route_reads_the_right_hand_board(self):
        from wechat_helper.config import TeamMode

        board = self._RecordingBoard()
        self._runner(TeamMode.MEMBER_JOIN, board).tick(_frame(), 1000.0)

        self.assertEqual(board.calls, [True])

    def test_the_captain_route_reads_the_left_hand_board(self):
        from wechat_helper.config import TeamMode

        board = self._RecordingBoard()
        self._runner(TeamMode.CAPTAIN_RECRUIT, board).tick(_frame(), 1000.0)

        self.assertEqual(board.calls, [False])

    def test_the_merge_drag_lands_on_the_member_own_board(self):
        """这一条最要紧：漏了就是把英雄拖到队友的棋盘上去。

        断言的是**客户区里的实际像素**，不是相对坐标——坐标换算也在这条线上，
        只比相对值的话，换算处漏了镜像照样看不出来。
        """
        from wechat_helper.config import TeamMode

        points = {}
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            runner = AutomationRunner.build(
                _running_controller(), runtime_config=_config(team_mode=mode)
            )
            slot_point = runner._engine.team_engine._slot_point  # noqa: SLF001
            points[mode] = [slot_point(index) for index in range(12)]

        width = _config().client_size[0]
        for index in range(12):
            with self.subTest(格位=index):
                left = points[TeamMode.CAPTAIN_RECRUIT][index]
                right = points[TeamMode.MEMBER_JOIN][index]

                self.assertLess(left[0], width / 2, msg="队长的格子应该在左半边")
                self.assertGreater(right[0], width / 2, msg="队员的格子应该在右半边")
                self.assertEqual(left[1], right[1], msg="镜像只翻左右，不动上下")
                self.assertAlmostEqual(left[0] + right[0], width, delta=2)

class BattleResultRecordingTests(unittest.TestCase):
    """按开关把每局的结算画面存下来，按日期分文件夹。

    默认**关闭**：这是个常驻程序，一天几十局就是几十张图，不该在使用者没要求
    的情况下往硬盘上堆东西（与「截图默认只留内存」是同一个考虑）。

    存的是**结算页**而不是战斗过程：一局只有一张，量可控，而且它正好是事后
    复盘「这局赢没赢、掉了什么」唯一有用的那一帧。
    """

    def _runner(self, tmp, *, record=True, state="VICTORY_RESULT", now=None):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker(state),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.6),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
            battle_result_dir=Path(tmp) if record else None,
            now=now or (lambda: datetime(2026, 7, 29, 16, 30, 45)),
        )

    def test_saves_the_result_page_into_a_folder_named_after_the_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)

            runner.tick(_frame(), 1000.0)

            saved = sorted(Path(tmp).rglob("*.png"))
            self.assertEqual(len(saved), 1, msg=f"存下来的是：{saved}")
            self.assertEqual(saved[0].parent.name, "2026-07-29")
            self.assertIn("胜利", saved[0].name)

    def test_records_defeats_as_well(self):
        """输的那局更值得留档——失败会暂停，人回来时想看的正是这一张。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, state="FAILURE_RESULT")

            runner.tick(_frame(), 1000.0)

            saved = list(Path(tmp).rglob("*.png"))
            self.assertEqual(len(saved), 1)
            self.assertIn("失败", saved[0].name)

    def test_one_battle_leaves_one_screenshot_not_one_per_frame(self):
        """结算页会停留好几秒，按帧存就是几十张一模一样的图。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)

            for index in range(10):
                runner.tick(_frame(), 1000.0 + index * 150)

            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 1)

    def test_the_next_battle_is_recorded_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner.tick(_frame(), 1000.0)

            for state, timestamp in (("TEAM_LOBBY_EMPTY", 2000.0), ("VICTORY_RESULT", 3000.0)):
                # 已确认状态与单帧识别结果要一起改：两者不一致时 runner 认为
                # 页面正在切换，本帧直接跳过（那是它该有的行为）。
                runner._tracker.confirmed_state = state  # noqa: SLF001
                runner._tracker.last_detection = PageDetectionResult(  # noqa: SLF001
                    state=state, confidence=0.95, anchor_hits={}
                )
                runner.tick(_frame(), timestamp)

            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 2)

    def test_the_double_reward_page_is_the_one_that_gets_saved(self):
        """领了双倍时终点是「已获得奖励」那一屏，双倍那一份也在图里。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, state="DOUBLE_REWARD_CLAIMED")

            runner.tick(_frame(), 1000.0)

            saved = sorted(Path(tmp).rglob("*.png"))
            self.assertEqual(len(saved), 1, msg=f"存下来的是：{saved}")
            self.assertIn("胜利", saved[0].name)

    def test_the_confirm_dialog_is_not_worth_saving(self):
        """确认框上什么奖励都还没发，存下来只是一张挡着结算页的弹框。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, state="DOUBLE_REWARD_CONFIRM")

            runner.tick(_frame(), 1000.0)

            self.assertEqual(list(Path(tmp).rglob("*.png")), [])

    def test_nothing_is_written_when_the_switch_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp, record=False)

            runner.tick(_frame(), 1000.0)

            self.assertEqual(list(Path(tmp).rglob("*.png")), [])

    def test_a_failed_save_does_not_stop_the_run(self):
        """硬盘满了、目录没权限——留档是附带功能，不该把整局打断。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner._battle_result_dir = Path(tmp) / "不存在的盘\x00非法"  # noqa: SLF001

            report = runner.tick(_frame(), 1000.0)

            self.assertEqual(report.state, "VICTORY_RESULT")
            self.assertEqual(runner._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_the_assembled_runner_honours_the_user_switch(self):
        """开关在用户设置里，真正写盘的在 runner——中间这根线漏了不会报错。"""
        for record in (True, False):
            with self.subTest(记录战斗结果=record):
                runner = AutomationRunner.build(
                    _running_controller(), runtime_config=_config(record_battle_results=record)
                )

                self.assertEqual(runner._battle_result_dir is not None, record)  # noqa: SLF001


class RecruitPointsAreInClientPixelsTests(unittest.TestCase):
    """视觉层量出来的坐标必须换算回**实际客户区**再点。

    这是实机第一次跑队员路线撞上的坑：`tick` 先把画面缩放到参考尺度 598x1116
    再识别，而点击坐标按实际客户区尺寸换算——两条线本来是分开的、互不牵连的，
    但「加入按钮」的坐标是**从缩放后的画面上量出来的**，直接当客户区坐标点了
    出去。客户区只要不是正好 598x1116，点就落在别处；实机上落到了聊天面板
    外面，面板一关就回到合作待机页，于是「进频道→点空→退出→再进」死循环。

    固定坐标的动作没这个问题（它们从 `regions.json` 的相对坐标按实际尺寸算），
    这也正是为什么单测全绿而实机原地打转。
    """

    class _Detector:
        def detect(self, frame):
            from wechat_helper.policy.member_policy import DifficultyRow, RecruitSnapshot

            # 参考尺度下的坐标：右下角附近。
            return RecruitSnapshot(
                picker_present=True,
                join_point=(299, 558),
                visible_layers=(DifficultyRow("第10层", False, point=(400, 600)),),
                scroll_from=(200, 600),
                scroll_to=(200, 800),
            )

    def _runner(self, state, layers=()):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.config import TeamMode
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker(state),
            detector=_FakeDetector(),
            recruit_detector=self._Detector(),
            engine=TeamWorkflowEngine(
                controller=controller,
                min_confidence=0.6,
                team_mode=TeamMode.MEMBER_JOIN,
                difficulty_layers=layers,
            ),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )

    @staticmethod
    def _half_size_frame():
        """客户区只有参考尺度一半的画面——识别前会被放大回参考尺度。"""
        return Image.new("RGB", (299, 558), (10, 10, 10))

    def test_the_join_point_is_scaled_back_to_the_real_client(self):
        runner = self._runner("RECRUIT_CHANNEL")

        report = runner.tick(self._half_size_frame(), 1000.0)

        # 参考尺度下的 (299, 558) 落到半尺寸客户区上是 (149.5, 279)，四舍五入取 150。
        self.assertEqual(report.intent.point, (150, 279))

    def test_the_checkbox_point_is_scaled_too(self):
        """勾错行就是勾错难度层，而且日志上完全看不出来。"""
        runner = self._runner("RECRUIT_DIFFICULTY_PICKER", layers=("第10层",))

        report = runner.tick(self._half_size_frame(), 1000.0)

        self.assertEqual(report.intent.point, (200, 300))

    def test_a_client_at_the_reference_size_is_left_alone(self):
        runner = self._runner("RECRUIT_CHANNEL")

        report = runner.tick(_frame(), 1000.0)

        self.assertEqual(report.intent.point, (299, 558))


class SlotIdentityMemoryTests(unittest.TestCase):
    """逐格记住已经认出来的英雄，扛过攻击动画。

    实机现场：8 个占用格里 4 格认不出，而其中格 4 的最高分候选**就是正确答案**
    （河掌柜1星 0.414），只是够不着 0.6 的门槛；同一局的格 9 是一模一样的
    河掌柜1星，却拿到 0.715。使用者确认那两格当时正处在**攻击动画**中。

    英雄在战斗里一直在攻击，任意一帧都有若干格在动画里。而合成要求**同一帧**
    认出配对的两格——这个概率被动画压得很低，实机 40 秒一次都没撞上。

    所以按格记忆：认出来一次就记住，之后那一格认不出时沿用。**这不是猜**——
    格子里的英雄不会自己变身，能改变它的只有合成与召唤，而两者都是本程序自己
    发起的，发起时把对应格位的记忆清掉即可。

    降阈值不是选项：格 10 的最高分是**雪姬**1星 0.422，真值却是安妮。降到 0.4
    就会把安妮当雪姬合掉。宁可不合，不能合错。
    """

    class _Board:
        def __init__(self):
            from wechat_helper.board_detector import SlotState

            self.slots = tuple([SlotState.OCCUPIED] * 2 + [SlotState.LOCKED] * 10)
            self.occupied_count = 2
            self.unlocked_count = 2
            self.empty_count = 0

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.6),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )

    def _slots(self, runner, first, second):
        """喂一帧识别结果，返回合并记忆之后的逐格身份。"""
        runner._hero_detector = self._Heroes(first, second)  # noqa: SLF001
        runner._star_detector = self._Stars(first, second)  # noqa: SLF001
        return runner._board_slots(_frame(), self._Board())  # noqa: SLF001

    class _Heroes:
        def __init__(self, *cells):
            self.cells = cells

        def identify_board(self, frame, board, *, mirrored=False):
            from wechat_helper.hero_detector import HeroIdentity

            return tuple(
                HeroIdentity(hero=cell[0], score=0.9) if cell else None
                for cell in self.cells
            ) + (None,) * 10

    class _Stars:
        def __init__(self, *cells):
            self.cells = cells

        def identify(self, frame, index, *, mirrored=False):
            # 这个替身只供应已知格子的星级，不提供纠正未解锁格的额外证据。
            return None

        def detect_board(self, frame, board, identities, *, mirrored=False):
            from wechat_helper.star_detector import StarLevel

            return tuple(
                StarLevel(star=cell[1], score=0.9, margin=0.3) if cell else None
                for cell in self.cells
            ) + (None,) * 10

    def test_a_slot_that_goes_unrecognised_keeps_its_last_identity(self):
        runner = self._runner()
        self._slots(runner, ("河掌柜", 1), ("河掌柜", 1))

        slots = self._slots(runner, None, ("河掌柜", 1))  # 格 0 正在攻击

        self.assertEqual(slots[0], ("河掌柜", 1))
        self.assertEqual(slots[1], ("河掌柜", 1))

    def test_a_fresh_reading_wins_over_the_remembered_one(self):
        """记忆只是补空缺，认得出来时永远以当帧为准。"""
        runner = self._runner()
        self._slots(runner, ("河掌柜", 1), None)

        slots = self._slots(runner, ("河掌柜", 2), None)

        self.assertEqual(slots[0], ("河掌柜", 2))

    def test_an_emptied_slot_forgets_what_used_to_stand_there(self):
        """格子空了还沿用旧身份，就会拿一个已经不存在的英雄去配对。"""
        from wechat_helper.board_detector import SlotState

        runner = self._runner()
        self._slots(runner, ("河掌柜", 1), ("安妮", 1))

        board = self._Board()
        board.slots = (SlotState.EMPTY,) + board.slots[1:]
        runner._hero_detector = self._Heroes(None, None)  # noqa: SLF001
        runner._star_detector = self._Stars(None, None)  # noqa: SLF001
        slots = runner._board_slots(_frame(), board)  # noqa: SLF001

        self.assertIsNone(slots[0])

    def test_a_merge_clears_both_slots(self):
        """合成之后那两格一个空了、一个升星，旧身份全部作废。"""
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
        from wechat_helper.team_workflow import ACTION_MERGE

        runner = self._runner()
        self._slots(runner, ("河掌柜", 1), ("河掌柜", 1))

        runner._last_merge_pair = (0, 1)  # noqa: SLF001
        runner._on_action_result(  # noqa: SLF001
            ActionIntent(
                action=ACTION_MERGE,
                kind=ActionKind.DRAG,
                state="BATTLE",
                state_version=1,
                reason="合成 格0+格1",
                drag_from=(1, 2),
                drag_to=(3, 4),
            ),
            ActionOutcome.EXECUTED,
        )
        slots = self._slots(runner, None, None)

        self.assertEqual(slots[:2], [None, None])

    def test_the_merge_clearing_is_wired_to_the_real_result_path(self):
        """测试里直接调 `_forget_merged_slots` 不算接通——真实路径是执行回填。"""
        import inspect

        source = inspect.getsource(AutomationRunner.tick)

        self.assertIn("_on_action_result", source)

    def test_a_new_battle_starts_with_a_blank_memory(self):
        runner = self._runner()
        self._slots(runner, ("河掌柜", 1), ("安妮", 1))

        runner._forget_slot_identities()  # noqa: SLF001
        slots = self._slots(runner, None, None)

        self.assertEqual(slots[:2], [None, None])

    def _mixed(self, runner, heroes, stars):
        """英雄与星级分别喂——这两个识别器是各自独立地认不出来的。"""
        runner._hero_detector = self._Heroes(*heroes)  # noqa: SLF001
        runner._star_detector = self._Stars(*stars)  # noqa: SLF001
        return runner._board_slots(_frame(), self._Board())  # noqa: SLF001

    def test_a_known_hero_with_an_unreadable_star_keeps_the_remembered_star(self):
        """**记忆最该起作用的一支，原先恰恰不查记忆。**

        实机 09:30:11：9 格坐满、只开了 9 格，僵局本该强制合成，可那一帧
        `雪姬?星、剑仙?星、安妮?星…` 除美人鱼外星级全掉。20 秒前的
        09:29:48 明明认出过「剑仙1星、雪姬1星」——星级记在 `_slot_identities`
        里，只是「英雄认得出、星级认不出」走的是不查记忆的那一支，记忆被
        原地丢掉。而 `mergeable` 会跳过星级为 None 的格子，**破例合成也一样
        跳过**，于是凑不出任何一对：坐满不能召唤、不合成格子开不到 12，
        棋盘就此永久停住。

        英雄认得出恰恰说明这格没变过；星级只会因本程序自己的合成而改变，
        那一刻两格的记忆都会被清掉。所以此处沿用记忆里的星级不是猜。
        """
        runner = self._runner()
        self._slots(runner, ("雪姬", 1), ("雪姬", 1))

        slots = self._mixed(runner, [("雪姬", 1), ("雪姬", 1)], [None, None])

        self.assertEqual(slots[:2], [("雪姬", 1), ("雪姬", 1)])

    def test_a_changed_hero_drops_the_remembered_star(self):
        """认出来的是**另一个**英雄，说明这格变过了——旧星级立刻作废。

        星级留着的话会得到「安妮 + 河掌柜当年的星级」这种凭空拼出来的身份，
        而它会被拿去配对。记不清就说不知道，宁可少合一次。
        """
        runner = self._runner()
        self._slots(runner, ("河掌柜", 2), None)

        slots = self._mixed(runner, [("安妮", None), None], [None, None])

        self.assertEqual(slots[0], ("安妮", None))


class 彩虹层准备按钮的坐标必须换算Tests(unittest.TestCase):
    """「准备」的落点是**从缩放后的画面上量出来的**，不能直接当客户区坐标点出去。

    识别统一缩放到 `REFERENCE_CLIENT_SIZE`，而点击走实际客户区尺寸——这两条线
    本来是分开的。招募频道那几个坐标就踩过这个坑：实机上点到聊天面板外面，
    面板一关就回合作待机页，于是「进频道 → 点空 → 退出 → 再进」原地打转，
    而单测全绿（测试里客户区正好等于参考尺度，两者恰好相等）。

    这一颗同理，且后果更实在：点偏了会落在「退队」或空白上。
    """

    class _StubMemberDetector:
        """恒定返回参考尺度正中央的「准备」。"""

        def detect(self, frame):
            from wechat_helper.policy.member_policy import (
                MemberWaitingSnapshot,
                ReadyButton,
            )

            return MemberWaitingSnapshot(
                button=ReadyButton.READY,
                button_point=(frame.width // 2, frame.height // 2),
            )

    def _runner(self, controller):
        from wechat_helper.config import TeamMode

        runner = AutomationRunner.build(
            controller,
            runtime_config=_config(dry_run=True, team_mode=TeamMode.MEMBER_JOIN),
        )
        runner._tracker = _FakeTracker("MEMBER_WAITING")  # noqa: SLF001
        runner._member_waiting_detector = self._StubMemberDetector()  # noqa: SLF001
        return runner

    def test_点击坐标随实际客户区尺寸走(self):
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        controller = _running_controller()
        runner = self._runner(controller)
        小 = (REFERENCE_CLIENT_SIZE[0] // 2, REFERENCE_CLIENT_SIZE[1] // 2)

        intent = runner.tick(
            Image.new("RGB", (481, 899), (10, 10, 10)), timestamp_ms=1000.0
        ).intent

        self.assertIsNotNone(intent, msg="彩虹层应当产生「准备」意图")
        self.assertLess(
            intent.point[0], 小[0], msg=f"客户区比参考尺度小，x 应当跟着变小：{intent.point}"
        )
        self.assertAlmostEqual(intent.point[0] / 小[0], 481 / REFERENCE_CLIENT_SIZE[0], delta=0.02)
        self.assertAlmostEqual(intent.point[1] / 小[1], 899 / REFERENCE_CLIENT_SIZE[1], delta=0.02)

    def test_尺寸正好等于参考尺度时不做换算(self):
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        controller = _running_controller()
        runner = self._runner(controller)

        intent = runner.tick(
            Image.new("RGB", REFERENCE_CLIENT_SIZE, (10, 10, 10)), timestamp_ms=1000.0
        ).intent

        self.assertEqual(
            intent.point, (REFERENCE_CLIENT_SIZE[0] // 2, REFERENCE_CLIENT_SIZE[1] // 2)
        )


class 邀请弹框素材留档Tests(unittest.TestCase):
    """把「战斗邀请」弹框那一帧存下来，用来攒难度层的字模素材。

    **这是一个有明确终点的临时功能。** 邀请弹框里每行的层数是**第三套**数字
    （浅底棕字，更粗更圆），战斗页那套白/红字模与商店那套浅底深字模都认不出它
    ——实测拿现成字模去比，「1」最像「7」0.345、「3」最像「9」−0.048，完全不可用。
    所以要为它单独做一套 0~9。

    而素材没法像难度弹框那样「滚一遍拍六张」：邀请弹框只显示**别人恰好邀请你
    去的那些层**，滚不出别的。于是只能挂机时顺手攒——攒齐之前，按难度筛选这件事
    做不了，做了也只是「配了永远筛不出」的静默失效。

    与 `未识别页面` 共用同一套滚动清理，理由一样：诊断素材不该无限堆盘。
    """

    def _runner(self, tmp, *, state="BATTLE_INVITE_DIALOG"):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker(state),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.6),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
            invite_capture_dir=Path(tmp),
        )

    def test_认出邀请弹框就存一帧(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)

            runner.tick(_frame(), 1000.0)

            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 1)

    def test_同一个弹框只存一张(self):
        """弹框会停留好几帧，按帧存就是几十张一模一样的图。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)

            for index in range(8):
                runner.tick(_frame(), 1000.0 + index * 150)

            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 1)

    def test_下一次弹框再存一张(self):
        """每次弹出来的层数可能不同，那正是要攒的东西。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner.tick(_frame(), 1000.0)

            for state, timestamp in (("COOP_IDLE", 2000.0), ("BATTLE_INVITE_DIALOG", 3000.0)):
                runner._tracker.confirmed_state = state  # noqa: SLF001
                runner._tracker.last_detection = PageDetectionResult(  # noqa: SLF001
                    state=state, confidence=0.95, anchor_hits={}
                )
                runner.tick(_frame(), timestamp)

            self.assertEqual(len(list(Path(tmp).rglob("*.png"))), 2)

    def test_没配目录就不存(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        runner = AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE_INVITE_DIALOG"),
            detector=_FakeDetector(),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.6),
            executor=ActionExecutor(
                controller=controller, click_points={}, window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100, is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None, dry_run=True, min_confidence=0.6,
            ),
        )

        runner.tick(_frame(), 1000.0)  # 不该抛异常

    def test_存盘失败不打断流程(self):
        """攒素材是附带功能，为它把一局打断不值得。"""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner._invite_capture_dir = Path(tmp) / "不存在的盘\x00非法"  # noqa: SLF001

            report = runner.tick(_frame(), 1000.0)

            self.assertEqual(report.state, "BATTLE_INVITE_DIALOG")
            self.assertEqual(runner._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_装配时接上目录(self):
        """开关在装配层，中间这根线漏了不会报错，只会一张都攒不到。"""
        runner = AutomationRunner.build(_running_controller(), runtime_config=_config())

        self.assertIsNotNone(runner._invite_capture_dir)  # noqa: SLF001


class 结算宝箱的坐标必须换算Tests(unittest.TestCase):
    """彩虹层那个宝箱的落点也是**从缩放后的画面上量出来的**，同样要换算回实际客户区。

    实机 2026-08-13：`战斗记录/2026-08-13/` 里每一张彩虹层留档拍到的都是**没开的
    箱子**。查下来不是等待时长不够——`runner.tick` 重建结算页快照时只换算了
    `double_reward_point` 与 `back_point`，**漏掉了后加的
    `chest_point_left`/`chest_point_right`**，它们带着参考尺度的坐标就发出去了。

    表现极难认：点击照常 `executed`，而「返回」与「双倍奖励」都换算过、都点得中，
    所以流程一路往下走，只有箱子一直没开——**日志上一个字都看不出来**。这与
    「加入按钮」那次一字不差，只是这次漏的是同一个快照里后加的两个字段。

    所以除了钉住这两个点，另有一条**结构性**断言：`ResultSnapshot` 里凡是名字带
    `point` 的字段都必须被换算——再加第五个点而忘了接线，当场就红。
    """

    class _Detector:
        def detect(self, frame):
            from wechat_helper.policy.result_policy import ResultSnapshot

            return ResultSnapshot(
                double_reward_point=None,
                back_point=(306, 1046),
                chest_point_left=(180, 560),
                chest_point_right=(420, 560),
            )

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.config import TeamMode
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        return AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("VICTORY_RESULT"),
            detector=_FakeDetector(),
            result_detector=self._Detector(),
            engine=TeamWorkflowEngine(
                controller=controller, min_confidence=0.6, team_mode=TeamMode.MEMBER_JOIN
            ),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )

    @staticmethod
    def _half_size_frame():
        return Image.new("RGB", (299, 558), (10, 10, 10))

    def test_宝箱落点换算回实际客户区(self):
        report = self._runner().tick(self._half_size_frame(), 1000.0)

        self.assertEqual(
            report.intent.point,
            (90, 280),
            msg="参考尺度下的 (180, 560) 在半尺寸客户区上是 (90, 280)；没换算就点在箱子下面",
        )

    def test_尺寸正好等于参考尺度时原样不动(self):
        report = self._runner().tick(_frame(), 1000.0)

        self.assertEqual(report.intent.point, (180, 560))

    def test_快照里每一个点字段都换算过(self):
        """**这条才是防复发的那一条。**

        漏掉 chest 那两个点，正是因为换算处手抄了一份字段名单，而字段是后加的。
        这里从 `dataclasses.fields` 反查，谁也抄不漏。
        """
        from dataclasses import fields

        from wechat_helper.policy.result_policy import ResultSnapshot

        raw = ResultSnapshot(
            **{f.name: (100, 200) for f in fields(ResultSnapshot) if "point" in f.name}
        )
        runner = self._runner()
        runner.sync_client_size((299, 558))

        scaled = runner._scale_points(raw)

        for field in fields(ResultSnapshot):
            if "point" not in field.name:
                continue
            with self.subTest(字段=field.name):
                self.assertEqual(
                    (50, 100),
                    getattr(scaled, field.name),
                    msg=f"「{field.name}」没有换算回实际客户区，点出去会落在别处",
                )


class 占用却整局认不出的格按布景算Tests(unittest.TestCase):
    """未解锁的格子露出的是**地图布景**，而布景在某些关卡上骗得过占用判定。

    实机 2026-08-18（彩虹2层，队员侧）：格 0 压着蓝色机关塔 + 白墙，整格饱和度
    77.8~80.4——低于 `DEFAULT_SCENERY_SATURATION`（88）那道闸，接着上半格纹理
    0.157 又越过占用门槛，于是**每一帧都被判成「有英雄」**。当天 20 张实机留档
    里，20 张的「占用却认不出身份」都是格 0；`hero_count` 每帧偏大 1，配的
    「场上英雄数下限 5」实际只召唤到 4 个真英雄就转去强化。

    **像素判据这条路已经证伪，不要再去调那个阈值。** 试过整格饱和度均值、
    10%/90% 分位、亮度、「台座灰」像素占比、空台座模板（整格／上60%／四角取
    次低）、以及**穷举全部比对子区域**——正例 363 个占用格、负例 222 个未解锁格、
    两块棋盘两天素材，最好的一块间隔仍是 −0.337（重叠）。根因是未解锁格露出的
    布景**每一层都不一样**：同一个格 0，8-17 那批截图上饱和度 98.5（判对了），
    今天 78（判错）。

    所以判据换成一条与地图无关的：**这一格整局都给不出任何身份**。格 0 跨几
    小时、每一帧的身份分最高只有 0.27；而真英雄哪怕落地那一两帧被压住，站起来
    那一帧就会被认出并写进 `_slot_identities`，之后一直沿用。

    方向也是安全的那一侧：少数一个占用格只会让「坐满」更难成立，而坐满正是
    僵局强制合成的触发条件——那条通道会让所有合成限制统统让路。
    """

    class _Board:
        """格 0 与格 1 占用、格 2 空着，其余锁着。"""

        def __init__(self):
            from wechat_helper.board_detector import SlotState

            self.slots = tuple(
                [SlotState.OCCUPIED] * 2 + [SlotState.EMPTY] + [SlotState.LOCKED] * 9
            )
            self.occupied_count = 2
            self.unlocked_count = 3
            self.empty_count = 1

    def _runner(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = _running_controller()
        runner = AutomationRunner(
            controller=controller,
            tracker=_FakeTracker("BATTLE"),
            detector=_FakeDetector(),
            board_detector=_FakeDetector(self._Board()),
            resource_detector=_FakeDetector(_resources()),
            engine=TeamWorkflowEngine(controller=controller, min_confidence=0.6),
            executor=ActionExecutor(
                controller=controller,
                click_points={},
                window_titles="永远的蔚蓝星球",
                find_window=lambda title: 100,
                is_window_foreground=lambda hwnd: True,
                click=lambda hwnd, x, y: None,
                dry_run=True,
                min_confidence=0.6,
            ),
        )
        runner._hero_detector = SlotIdentityMemoryTests._Heroes(None, ("安妮", 1))  # noqa: SLF001
        runner._star_detector = SlotIdentityMemoryTests._Stars(None, ("安妮", 1))  # noqa: SLF001
        return runner

    def _snapshot(self, runner):
        return runner._detect_battle(_frame())  # noqa: SLF001

    def _喂满(self, runner, 帧数: int):
        for _ in range(帧数):
            snapshot = self._snapshot(runner)
        return snapshot

    def test_连着够多帧认不出身份就不再计入场上英雄数(self):
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()

        snapshot = self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES)

        self.assertEqual(1, snapshot.hero_count, "格 0 是布景，只剩安妮一个真英雄")

    def test_不到那么多帧仍然当英雄算(self):
        """落地动画那一两帧认不出是常态，那时它还是个英雄。"""
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()

        snapshot = self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES - 1)

        self.assertEqual(2, snapshot.hero_count)

    def test_已解锁格数跟着一起减_坐满的判定才不会变(self):
        """两个数一起减，「还有几个空格」才与画面一致。

        只减占用不减已解锁的话，凭空多出一个永远填不满的空位；只减已解锁不减
        占用则相反，会让「坐满」提前成立——而那正是僵局破例的触发条件。
        """
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()

        snapshot = self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES)

        self.assertEqual(1, snapshot.occupied_slots)
        self.assertEqual(2, snapshot.unlocked_slots)
        self.assertEqual(
            snapshot.unlocked_slots - snapshot.occupied_slots,
            1,
            "空格数必须和没有这条规则时一样",
        )

    def test_中途认出过一次就不再算布景(self):
        """真英雄只要被认出过一次，`_slot_identities` 就会一直沿用它。"""
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()
        self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES - 1)
        runner._hero_detector = SlotIdentityMemoryTests._Heroes(  # noqa: SLF001
            ("雪姬", 1), ("安妮", 1)
        )
        runner._star_detector = SlotIdentityMemoryTests._Stars(  # noqa: SLF001
            ("雪姬", 1), ("安妮", 1)
        )
        self._snapshot(runner)
        runner._hero_detector = SlotIdentityMemoryTests._Heroes(None, ("安妮", 1))  # noqa: SLF001
        runner._star_detector = SlotIdentityMemoryTests._Stars(None, ("安妮", 1))  # noqa: SLF001

        snapshot = self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES)

        self.assertEqual(2, snapshot.hero_count, "认出过一次，之后靠记忆沿用")

    def test_这一局里空过的格永远不会被判成布景(self):
        """**召唤出来的英雄有出生动画，那几帧认不出是常态。**

        布景与它有一条干净的分界：布景从我们看见这块棋盘的第一帧起就一直「占用」，
        它不可能从空格变过来；而召唤出来的英雄一定经历过 空→占用 这个跳变。

        中途接管（F8 恢复时人已经在战斗里）时这条不成立——那时场上所有英雄都是
        「一上来就占用」。可那种情况下会被误判的，本来就只有「连着 N 帧一次都认
        不出的真英雄」，也就是缺模板的那一类，而它的代价只是多召唤几个。
        """
        from wechat_helper.board_detector import SlotState
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()
        空着 = self._Board()
        空着.slots = (SlotState.EMPTY,) + 空着.slots[1:]
        空着.occupied_count, 空着.unlocked_count, 空着.empty_count = 1, 3, 2
        runner._board_detector = _FakeDetector(空着)  # noqa: SLF001
        self._snapshot(runner)  # 先看见它空着
        runner._board_detector = _FakeDetector(self._Board())  # noqa: SLF001

        snapshot = self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES + 3)

        self.assertEqual(2, snapshot.hero_count, "空过的格是真被召唤出来的，不许当布景")

    def test_判成布景之后已解锁下界要跟着重新起算(self):
        """`BoardUnlockFloor` 取本局历史最大值，而判定之前那几帧喂进去的是**含
        幽灵的读数**——不重新起算的话，下界会一直卡在那个偏大的数上。

        后果不是「差一格」这么轻：占用降到真值之后，`占用 >= 已解锁` 这一局就
        再也不成立，于是**僵局通道整局失效**（棋盘真锁死时没人救），「棋盘未满
        不合成」的英雄也永远等不到那个「满」。

        下界的前提是「格子只会解锁、读少了就是读错了」，所以它只升不降；这里
        是唯一一处**有正面证据**说明先前读多了的地方，重新起算不违反那条前提。
        """
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()

        self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES + 1)

        self.assertEqual(
            2,
            runner._unlock_floor.observe(None),  # noqa: SLF001
            "下界还停在含幽灵的 3 上",
        )

    def test_新的一局重新数(self):
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()
        self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES)

        runner._forget_slot_identities()  # noqa: SLF001
        snapshot = self._snapshot(runner)

        self.assertEqual(2, snapshot.hero_count)

    def test_判成布景之后不再留档(self):
        """留档是给「认不出的英雄」用的，布景不是英雄。

        **这一条只挡住判定之后的那些帧。** 判定之前那几帧照留，而
        `AnomalyArchive` 本来就每局每类只留一张——所以实机上「每局一张全是
        这一格」的噪声**不会因此消失**，要等这一格在识别层被判对才会。这里
        不假装解决了那件事。
        """
        from wechat_helper.runner import SCENERY_UNIDENTIFIED_FRAMES

        runner = self._runner()

        class _档案:
            def __init__(self):
                self.notes = []

            def note(self, kind, frame, detail):
                self.notes.append((kind, detail))

        archive = _档案()
        runner._archive = archive  # noqa: SLF001
        from wechat_helper.runner import ANOMALY_HERO

        self._喂满(runner, SCENERY_UNIDENTIFIED_FRAMES)
        判定时 = len([n for n in archive.notes if n[0] == ANOMALY_HERO])
        self._喂满(runner, 5)

        self.assertEqual(
            判定时,
            len([n for n in archive.notes if n[0] == ANOMALY_HERO]),
            "已经判成布景的格不该再当作「认不出的英雄」留档",
        )
        self.assertGreater(判定时, 0, "判定之前那几帧是真的还不知道，照留")
