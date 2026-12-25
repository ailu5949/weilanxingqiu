# -*- coding: utf-8 -*-
"""特殊洛基复制同星主C：不升星、不消耗目标，真实拖动后独立回看。"""
from dataclasses import replace
import unittest

from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.policy.transform_policy import pick_transform_slot


class LokiCopyTests(unittest.TestCase):
    def pick(self, slots, carry="雷神", **kwargs):
        from wechat_helper.policy.loki_policy import pick_copy_pair
        return pick_copy_pair(slots, carry, **kwargs)

    def test_特殊洛基拖向同星主C(self):
        self.assertEqual((0, 1), self.pick([("幻洛基", 2), ("雷神", 2)]))

    def test_四星也能复制且优先高星(self):
        self.assertEqual((2, 3), self.pick([("幻洛基", 1), ("雷神", 1), ("幻洛基", 4), ("雷神", 4)]))

    def test_普通洛基与未知星级不同星不复制(self):
        for slots, carry in [
            ([("洛基", 2), ("雷神", 2)], "雷神"),
            ([("幻洛基", None), ("雷神", 2)], "雷神"),
            ([("幻洛基", 2), ("雷神", None)], "雷神"),
            ([("幻洛基", 1), ("雷神", 2)], "雷神"),
            ([("幻洛基", 2), ("雷神", 2)], ""),
        ]:
            with self.subTest(slots=slots, carry=carry):
                self.assertIsNone(self.pick(slots, carry))

    def test_失败组合换另一个目标(self):
        self.assertEqual((0, 2), self.pick([("幻洛基", 2), ("雷神", 2), ("雷神", 2)], excluded_pairs={(0, 1)}))

    def test_有同星主C时不随机合成_幻洛基不进入账号变身(self):
        slots = [("幻洛基", 3), ("幻洛基", 3), ("雷神", 3)]
        self.assertIsNone(decide_merge(slots, MergeRules(main_carry="雷神", default_hero=HeroMergeRule(min_keep=0))).pair)
        self.assertIsNone(pick_transform_slot(slots, "雷神"))

    def test_复制优先于变身和普通合成_准备阶段也一样(self):
        from tests.test_transform import _engine, _battle
        for ready in (False, True):
            engine, _ = _engine()
            battle = replace(_battle(2), copy_pair=(0, 1), merge_pair=(2, 3), ready_prompt=ready)
            intent = engine.step("BATTLE", .95, battle=battle)
            self.assertEqual("洛基复制拖动", intent.action)
            self.assertEqual(engine._slot_point(0), intent.drag_from)
            self.assertEqual(engine._slot_point(1), intent.drag_to)

    def test_回看期间不再复制(self):
        from tests.test_transform import _engine, _battle
        engine, _ = _engine()
        battle = replace(_battle(None), copy_pair=(0, 1), board_action_pending=True)
        self.assertIsNone(engine.step("BATTLE", .95, battle=battle))


class CopyFeedbackTests(unittest.TestCase):
    def setUp(self):
        from wechat_helper.policy.loki_policy import CopyFeedback
        self.feedback = CopyFeedback()
        self.slots = [("幻洛基", 2), ("雷神", 2)]

    def test_两帧源格变成同星主C才成功_目标保留(self):
        self.feedback.attempt((0, 1), self.slots)
        after = [("雷神", 2), ("雷神", 2)]
        self.assertIsNone(self.feedback.observe(after))
        self.assertEqual("copied", self.feedback.observe(after))
        self.assertFalse(self.feedback.pending)


class CopyRunnerTests(unittest.TestCase):
    def setUp(self):
        from wechat_helper.policy.loki_policy import CopyFeedback
        self.feedback = CopyFeedback()
        self.slots = [("幻洛基", 2), ("雷神", 2)]

    def runner(self):
        from tests.test_runner import SlotIdentityMemoryTests
        return SlotIdentityMemoryTests()._runner()

    def test_真实执行进入复制回看_拒绝和演练不进入(self):
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
        runner = self.runner()
        runner._last_copy_pair = (0, 1)
        runner._last_slots = [("幻洛基", 2), ("雷神", 2)]
        intent = ActionIntent("洛基复制拖动", ActionKind.DRAG, "BATTLE", 1)
        runner._on_action_result(intent, ActionOutcome.DRY_RUN)
        self.assertFalse(runner._copy_feedback.pending)
        runner._on_action_result(intent, ActionOutcome.REJECTED_STALE_INTENT)
        self.assertFalse(runner._copy_feedback.pending)
        runner._on_action_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(runner._copy_feedback.pending)
        self.assertFalse(runner._merge_feedback.pending)

    def test_复制回看优先于下一次合成_成功重新识别(self):
        from wechat_helper.policy.loki_policy import CopyFeedback
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = self.runner()
        runner._hero_detector = runner._star_detector = object()
        runner._copy_feedback = CopyFeedback()
        runner._copy_feedback.attempt((0, 1), [("幻洛基", 2), ("雷神", 2)])
        runner._board_slots = lambda *a, **k: [("雷神", 2), ("雷神", 2)]
        board = BoardSnapshot(slots=(SlotState.OCCUPIED,) * 2)
        self.assertIsNone(runner._find_merge_pair(None, board))
        self.assertTrue(runner._copy_feedback.pending)
        self.assertIsNone(runner._find_merge_pair(None, board))
        self.assertFalse(runner._copy_feedback.pending)
        runner._forget_slot_identities()
        self.assertEqual(set(), runner._copy_feedback.excluded_pairs(runner._last_slots))

    def test_额外位置复制坐标随棋盘镜像和客户区尺寸变化(self):
        from wechat_helper.loki_detector import copy_source_region
        from wechat_helper.board_detector import slot_region_for
        runner = self.runner()
        runner._last_copy_pair = (12, 1)
        for mirrored in (False, True):
            runner._board_is_mirrored = lambda: mirrored
            runner._client_size = (1196, 2232)
            regions = (copy_source_region(mirrored=mirrored), slot_region_for(1, mirrored=mirrored))
            expected = tuple(((a + c) // 2 * 2, (b + d) // 2 * 2) for a, b, c, d in (r.to_pixels(598, 1116) for r in regions))
            self.assertEqual(expected, runner._copy_points())

    def test_快照真实接线会挑独立位置特殊洛基复制(self):
        from tests.test_recognition_1111 import frame
        from wechat_helper.board_detector import BoardDetector, recover_occupied_slots
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.star_detector import StarDetector
        runner = self.runner()
        runner._hero_detector = HeroDetector.build()
        runner._star_detector = StarDetector.build()
        runner._merge_rules = MergeRules(main_carry="雷神", default_hero=HeroMergeRule(min_keep=0))
        runner._board_is_mirrored = lambda: True
        runner._note_scenery_slots = lambda *a: None
        runner._archive_board_anomalies = lambda *a: None
        image = frame("20261111_125833_星级认不出.png")
        board = recover_occupied_slots(image, BoardDetector.build().detect(image, mirrored=True), runner._star_detector, mirrored=True)
        # 场上已有一星雷神时，应从额外位置拖向它；其他格的识别不影响本接线测试。
        runner._board_slots = lambda *a, **k: [("雷神", 1)] + [None] * 11
        runner._find_merge_pair(image, board)
        self.assertEqual((12, 0), runner._last_copy_pair)
        self.assertEqual(("幻洛基", 1), runner._last_slots[12])

    def test_复制拖动通过执行器送到鼠标层并进入独立回看(self):
        from tests.test_runner import MergeWiringTests, _frame, _running_controller
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.policy.battle_policy import BattleSnapshot
        drags = []
        runner = MergeWiringTests()._runner(_running_controller(), drags)
        runner._last_copy_pair = (12, 1)
        runner._last_slots = [None, ("雷神", 1)] + [None] * 10 + [("幻洛基", 1)]
        runner._detect_battle = lambda image: BattleSnapshot(
            hero_count=3, unlocked_slots=7, occupied_slots=3,
            can_afford_summon=True, can_afford_upgrade=True,
            copy_pair=(12, 1), copy_points=((392, 835), (490, 643)),
        )
        report = runner.tick(_frame(), timestamp_ms=1000)
        self.assertEqual("洛基复制拖动", report.intent.action)
        self.assertEqual(ActionOutcome.EXECUTED, report.outcome)
        self.assertEqual([(392, 835, 490, 643)], drags)
        self.assertTrue(runner._copy_feedback.pending)
        self.assertFalse(runner._merge_feedback.pending)

    def test_十二号独立源仅在复制等待时读取主C并连续两帧确认(self):
        from types import SimpleNamespace
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = self.runner()
        runner._last_slots = [("雷神", 1)] + [None] * 11 + [("幻洛基", 1)]
        runner._copy_feedback.attempt((12, 0), runner._last_slots)
        runner._hero_detector = SimpleNamespace(identify=lambda *a: SimpleNamespace(hero="雷神", score=.99))
        runner._star_detector = SimpleNamespace(detect_region=lambda *a, **k: SimpleNamespace(star=1, score=.99, margin=.5))
        runner._board_slots = lambda *a, **k: [("雷神", 1)] + [None] * 11
        board = BoardSnapshot(slots=(SlotState.OCCUPIED,) + (SlotState.EMPTY,) * 11)
        for pending in (True, False):
            self.assertIsNone(runner._find_merge_pair(object(), board))
            self.assertEqual(pending, runner._copy_feedback.pending)
        self.assertIsNone(runner._detect_copy_source(object(), mirrored=True))

    def test_未知读数或升星不能判复制成功(self):
        self.feedback.attempt((0, 1), self.slots)
        for after in [[None, ("雷神", 2)], [("雷神", None), ("雷神", 2)], [("雷神", 3), ("雷神", 2)]]:
            self.assertNotEqual("copied", self.feedback.observe(after))

    def test_超时暂避_内容变化或新局解禁(self):
        self.feedback.attempt((0, 1), self.slots)
        events = [self.feedback.observe(self.slots) for _ in range(5)]
        self.assertIn("blocked", events)
        self.assertIn((0, 1), self.feedback.excluded_pairs(self.slots))
        self.assertNotIn((0, 1), self.feedback.excluded_pairs([("幻洛基", 3), ("雷神", 3)]))
        self.feedback.attempt((0, 1), self.slots)
        self.feedback.reset()
        self.assertFalse(self.feedback.pending)


if __name__ == "__main__":
    unittest.main()
