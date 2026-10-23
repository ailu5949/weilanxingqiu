# -*- coding: utf-8 -*-
"""合成动作回看：合法对子优先，白拖后换组合，不按 executed 冒认成功。"""
import unittest
from dataclasses import replace

from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge


class 合成候选避让Tests(unittest.TestCase):
    def test_妲己合法对子优先于破例合强袭(self):
        rules = MergeRules(heroes={
            "妲己": HeroMergeRule(min_keep=0),
            "强袭": HeroMergeRule(min_keep=5, relax_keep_when_stuck=True),
        }, merge_priority=("强袭", "妲己"))
        result = decide_merge([
            ("强袭", 1), ("强袭", 1), ("妲己", 2), ("妲己", 2),
        ], rules, heroes_on_board=4, unlocked_slots=4)
        self.assertEqual((2, 3), result.pair)
        self.assertNotIn("破例", result.reason)

    def test_同英雄还有第三个时换另一对(self):
        result = decide_merge([("妲己", 1)] * 3, MergeRules(
            default_hero=HeroMergeRule(min_keep=0),
        ), excluded_pairs={(1, 0)})
        self.assertEqual((0, 2), result.pair)

    def test_盲合失败后换英雄(self):
        result = decide_merge([
            ("强袭", None), ("强袭", None), ("剑仙", None), ("剑仙", None),
        ], MergeRules(merge_priority=("强袭", "剑仙")),
            heroes_on_board=4, unlocked_slots=4, excluded_pairs={(0, 1)})
        self.assertEqual((2, 3), result.pair)

    def test_万能牌也要避开失败组合(self):
        result = decide_merge([
            ("幻天使", 1), ("妲己", 1), ("死亡骑士", 1),
        ], MergeRules(default_hero=HeroMergeRule(min_keep=0),
                      merge_priority=("妲己", "死亡骑士")),
            excluded_pairs={(0, 1)})
        self.assertEqual((0, 2), result.pair)

    def test_所有组合都失败就不再拖动(self):
        result = decide_merge([("妲己", None)] * 3,
            heroes_on_board=3, unlocked_slots=3,
            excluded_pairs={(0, 1), (0, 2), (1, 2)})
        self.assertIsNone(result.pair)


class 合成结果回看Tests(unittest.TestCase):
    def setUp(self):
        from wechat_helper.policy.merge_feedback import MergeFeedback
        self.feedback = MergeFeedback()
        self.slots = (("妲己", 1), ("妲己", 1), ("死亡骑士", 1))
        self.states = ("occupied",) * 3

    def test_拖动后先等画面确认(self):
        self.feedback.attempt((0, 1), self.slots)
        self.feedback.observe(self.slots, self.states)
        self.assertTrue(self.feedback.pending)
        self.assertEqual(set(), self.feedback.excluded_pairs(self.slots))

    def test_同一对一直没变化则避开且不反向重试(self):
        self.feedback.attempt((0, 1), self.slots)
        for _ in range(4):
            self.feedback.observe(self.slots, self.states)
        self.assertFalse(self.feedback.pending)
        self.assertIn((0, 1), self.feedback.excluded_pairs(self.slots))

    def test_源格空了说明合成已生效(self):
        self.feedback.attempt((0, 1), self.slots)
        after = (None, ("死亡骑士", 2), self.slots[2])
        self.feedback.observe(after, ("empty", "occupied", "occupied"))
        self.feedback.observe(after, ("empty", "occupied", "occupied"))
        self.assertFalse(self.feedback.pending)
        self.assertEqual(set(), self.feedback.excluded_pairs(after))

    def test_一帧锁格抖动不能当合成成功(self):
        self.feedback.attempt((0, 1), self.slots)
        self.feedback.observe((None, self.slots[1], self.slots[2]),
                              ("locked", "occupied", "occupied"))
        self.assertTrue(self.feedback.pending)

    def test_目标变了才允许原来失败的位置再试(self):
        self.feedback.attempt((0, 1), self.slots)
        for _ in range(4):
            self.feedback.observe(self.slots, self.states)
        changed = (("妲己", 2), ("妲己", 2), self.slots[2])
        self.assertEqual(set(), self.feedback.excluded_pairs(changed))

    def test_暂时认不出不清掉失败记录(self):
        self.feedback.attempt((0, 1), self.slots)
        for _ in range(4):
            self.feedback.observe(self.slots, self.states)
        self.assertIn((0, 1), self.feedback.excluded_pairs((None, None, self.slots[2])))

    def test_失败位置连续空过后同名同星重生也能再合(self):
        self.feedback.attempt((0, 1), self.slots)
        for _ in range(4):
            self.feedback.observe(self.slots, self.states)
        after = (None, self.slots[1], self.slots[2])
        for _ in range(2):
            self.feedback.observe(after, ("empty", "occupied", "occupied"))
        self.assertEqual(set(), self.feedback.excluded_pairs(self.slots))

    def test_离开战斗清空等待和失败记录(self):
        self.feedback.attempt((0, 1), self.slots)
        self.feedback.reset()
        self.assertFalse(self.feedback.pending)
        self.assertEqual(set(), self.feedback.excluded_pairs(self.slots))


class 合成回看接线Tests(unittest.TestCase):
    def runner(self):
        from tests.test_runner import SlotIdentityMemoryTests
        runner = SlotIdentityMemoryTests()._runner()
        runner._merge_rules = MergeRules(default_hero=HeroMergeRule(min_keep=0))
        return runner

    def intent(self):
        from wechat_helper.actions import ActionIntent, ActionKind
        return ActionIntent(action="合成拖动", kind=ActionKind.DRAG, state="BATTLE",
                            state_version=1, reason="测试合成", drag_from=(1, 1), drag_to=(2, 2))

    def test_真实执行回填进入等待_门控拒绝不进入(self):
        from wechat_helper.actions import ActionOutcome
        runner = self.runner()
        runner._last_merge_pair = (0, 1)
        runner._last_slots = [("妲己", 1), ("妲己", 1)]
        runner._on_action_result(self.intent(), ActionOutcome.REJECTED_STALE_INTENT)
        self.assertFalse(runner._merge_feedback.pending)
        runner._on_action_result(self.intent(), ActionOutcome.EXECUTED)
        self.assertTrue(runner._merge_feedback.pending)

    def test_真实合成路径等回看后换对(self):
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = self.runner()
        slots = [("妲己", 1)] * 3
        runner._last_slots = slots.copy()
        runner._last_merge_pair = (0, 1)
        runner._on_action_result(self.intent(), ActionOutcome.EXECUTED)
        runner._hero_detector = object()
        runner._star_detector = object()
        runner._board_slots = lambda *args, **kwargs: slots.copy()
        board = BoardSnapshot(slots=(SlotState.OCCUPIED,) * 3)
        self.assertIsNone(runner._find_merge_pair(None, board))
        for _ in range(5):
            pair = runner._find_merge_pair(None, board)
        self.assertEqual((0, 2), pair)

    def test_等待合成回看时不能又点英雄或召唤(self):
        from tests.test_transform import _engine, _battle
        engine, controller = _engine()
        battle = replace(_battle(transform_slot=0), board_action_pending=True)
        self.assertIsNone(engine.step("BATTLE", 0.95, battle=battle))
        from wechat_helper.runtime import RuntimeState
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_识别到明确的棋盘变化要重新数僵局(self):
        from tests.test_persistent_deadlock import _runner, _喂一帧, 不设保护, 实机格子
        from wechat_helper.runner import PERSISTENT_STUCK_FRAMES
        runner = _runner(不设保护)
        _喂一帧(runner, 占用=11, 本帧已解锁=11)
        for _ in range(PERSISTENT_STUCK_FRAMES - 1):
            _喂一帧(runner, 占用=10, 本帧已解锁=10)
        changed = 实机格子.copy()
        changed[5] = ("妲己", 2)
        result, _ = runner._merge_decision_from_slots(changed, heroes_on_board=10, unlocked_slots=10)
        self.assertFalse(result.forced)
        self.assertEqual(1, runner._stuck_streak)

    def test_变身后旧的联合匹配票数作废(self):
        from wechat_helper.actions import ActionOutcome
        runner = self.runner()
        runner._joint_observations[0] = ("妲己", 2, 1)
        runner._transform_target = 0
        runner._on_action_result(replace(self.intent(), action="变身术"), ActionOutcome.EXECUTED)
        self.assertNotIn(0, runner._joint_observations)

    def test_连续白召唤之后仍可强化(self):
        from tests.test_transform import _engine, _battle
        from wechat_helper.team_workflow import MAX_POINTLESS_SUMMONS
        engine, _ = _engine()
        engine._last_occupied_slots = 8
        engine.session.pointless_summons = MAX_POINTLESS_SUMMONS
        battle = replace(_battle(None), can_afford_summon=True, can_afford_upgrade=True)
        intent = engine.step("BATTLE", 0.95, battle=battle)
        self.assertIsNotNone(intent)
        self.assertEqual("强化按钮", intent.action)

    def test_确认空格后要重数僵局_不能把锁格抖动算成空格(self):
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = self.runner()
        runner._hero_detector = runner._star_detector = object()
        slots = [("妲己", 1)] * 3
        runner._board_slots = lambda *args, **kwargs: slots.copy()
        runner._find_merge_pair(None, BoardSnapshot(slots=(SlotState.OCCUPIED,) * 3))
        runner._stuck_streak = 40
        slots[0] = None
        locked = BoardSnapshot(slots=(SlotState.LOCKED, SlotState.OCCUPIED, SlotState.OCCUPIED))
        runner._observe_board_progress(slots, locked)
        self.assertEqual(40, runner._stuck_streak)
        empty = BoardSnapshot(slots=(SlotState.EMPTY, SlotState.OCCUPIED, SlotState.OCCUPIED))
        runner._observe_board_progress(slots, empty)
        self.assertEqual(40, runner._stuck_streak)
        runner._observe_board_progress(slots, empty)
        self.assertEqual(0, runner._stuck_streak)

    def test_确认合成时不准沿用等待期间重新记下的旧星级(self):
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = self.runner()
        runner._hero_detector = runner._star_detector = object()
        runner._last_slots = [("妲己", 1)] * 3
        runner._last_merge_pair = (0, 1)
        runner._on_action_result(self.intent(), ActionOutcome.EXECUTED)
        # 等待时攻击动画把目标新星级挡住，旧记忆又被填了回去。
        runner._slot_identities[1] = ("妲己", 1)
        slots = [None, ("妲己", 1), ("妲己", 1)]
        runner._board_slots = lambda *args, **kwargs: slots.copy()
        board = BoardSnapshot(slots=(SlotState.EMPTY, SlotState.OCCUPIED, SlotState.OCCUPIED))
        runner._find_merge_pair(None, board)
        pair = runner._find_merge_pair(None, board)
        self.assertIsNone(pair)
        self.assertNotIn(1, runner._slot_identities)
        self.assertIsNone(runner._last_slots[1])

    def test_实机妲己两星白拖后改合另一对一星妲己(self):
        from pathlib import Path
        from PIL import Image
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.board_detector import BoardDetector, recover_occupied_slots
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.star_detector import StarDetector
        runner = self.runner()
        runner._merge_rules = MergeRules(heroes={
            "妲己": HeroMergeRule(min_keep=0),
            "死亡骑士": HeroMergeRule(min_keep=0),
            "强袭": HeroMergeRule(min_keep=5, relax_keep_when_stuck=True),
        }, merge_priority=("强袭", "妲己", "死亡骑士"), main_carry="强袭")
        runner._hero_detector = HeroDetector.build()
        runner._star_detector = StarDetector.build()
        runner._board_is_mirrored = lambda: True
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        path = Path("用户游戏截图/识别补充1023/ScreenShot_2026-10-23_111746_836.png")
        with Image.open(path) as source:
            frame = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        board = recover_occupied_slots(frame, BoardDetector.build().detect(frame, mirrored=True),
                                       runner._star_detector, mirrored=True)
        for _ in range(3):
            pair = runner._find_merge_pair(frame, board)
        self.assertEqual((6, 9), pair)
        runner._last_merge_pair = pair
        runner._on_action_result(self.intent(), ActionOutcome.EXECUTED)
        self.assertIsNone(runner._find_merge_pair(frame, board))
        for _ in range(5):
            pair = runner._find_merge_pair(frame, board)
        self.assertEqual((2, 10), pair)
