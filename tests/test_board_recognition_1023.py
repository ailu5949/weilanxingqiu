# -*- coding: utf-8 -*-
"""10 月 23 日实机补材：取材自比只验证接线，旧截图另做防误认验证。"""
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from wechat_helper.board_detector import BoardDetector, SlotState
from wechat_helper.star_detector import StarDetector
from wechat_helper.policy.transform_policy import pick_transform_slot
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.runner import AutomationRunner


ROOT = Path("用户游戏截图/识别补充1023")


class 实机补材Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.star = StarDetector.build()
        cls.hero = HeroDetector.build()

    def frame(self, time):
        with Image.open(next(ROOT.glob(f"*_{time}_*.png"))) as source:
            # 与 runner 一样先统一尺度；英雄身份识别使用参考尺度的模板。
            return source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)

    def slots(self, time):
        from wechat_helper.board_detector import recover_occupied_slots
        frame = self.frame(time)
        board = recover_occupied_slots(
            frame, BoardDetector.build().detect(frame, mirrored=True), self.star, mirrored=True,
        )
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._hero_detector = self.hero
        runner._star_detector = self.star
        runner._slot_identities = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        return runner._board_slots(frame, board, mirrored=True)

    def test_死骑星级与强袭星级(self):
        for time, index, hero, star in (
            ("034352", 5, "死亡骑士", 1),
            ("034352", 7, "死亡骑士", 1),
            ("084149", 9, "死亡骑士", 3),
            ("084149", 10, "死亡骑士", 2),
            ("084149", 1, "死亡骑士", 1),
            ("034352", 3, "强袭", 2),
            ("034352", 6, "强袭", 3),
            ("034352", 8, "强袭", 1),
        ):
            with self.subTest(time=time, index=index):
                result = self.star.identify(self.frame(time), index, mirrored=True)
                self.assertIsNotNone(result)
                self.assertEqual((hero, star), (result.hero, result.star))

    def test_三星死骑进入变身候选(self):
        slots = self.slots("084149")
        self.assertEqual(("死亡骑士", 3), slots[9])
        self.assertEqual(("死亡骑士", 2), slots[10])
        self.assertEqual(("死亡骑士", 1), slots[1])
        self.assertEqual(9, pick_transform_slot(slots, "强袭"))

    def test_第一张两只一星死骑能进入合成(self):
        from wechat_helper.policy.battle_policy import MergeRules, HeroMergeRule, decide_merge
        slots = self.slots("034352")
        self.assertEqual(("死亡骑士", 1), slots[5])
        self.assertEqual(("死亡骑士", 1), slots[7])
        decision = decide_merge(slots, MergeRules(
            heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
            merge_priority=("死亡骑士", "强袭"),
        ), heroes_on_board=8, unlocked_slots=9)
        self.assertEqual((5, 7), decision.pair)

    def test_一星强袭在未参与取材的格也读得出(self):
        for time, index in (("034352", 9), ("084149", 4), ("084149", 7)):
            with self.subTest(time=time, index=index):
                result = self.star.detect(self.frame(time), index, "强袭", mirrored=True)
                self.assertIsNotNone(result)
                self.assertEqual(1, result.star)

    def test_旧棋盘不凭空解锁格子(self):
        from wechat_helper.board_detector import recover_occupied_slots
        detector = BoardDetector.build()
        paths = sorted(Path("英雄/棋盘+英雄").rglob("*.png"))
        paths += [Path("状态/召唤前_未召唤英雄.png"), Path("状态/召唤后_7格占满且在底部生成新的空格子.png")]
        for path in paths:
            with Image.open(path) as source:
                frame = source.convert("RGB")
            for mirrored in (False, True):
                with self.subTest(path=path, mirrored=mirrored):
                    before = detector.detect(frame, mirrored=mirrored)
                    after = recover_occupied_slots(frame, before, self.star, mirrored=mirrored)
                    self.assertEqual(before.slots, after.slots)

    def test_低分或难以区分的匹配不纠正未解锁格(self):
        from wechat_helper.board_detector import BoardSnapshot, recover_occupied_slots
        board = BoardSnapshot(slots=(SlotState.LOCKED,))
        for score, margin in ((0.79, 0.3), (0.95, 0.14)):
            with self.subTest(score=score, margin=margin):
                detector = SimpleNamespace(
                    identify=lambda *args, **kwargs: SimpleNamespace(score=score, margin=margin)
                )
                result = recover_occupied_slots(self.frame("084149"), board, detector, mirrored=True)
                self.assertEqual(board.slots, result.slots)

    def test_111746死骑与妲己都进入合成候选(self):
        from wechat_helper.policy.battle_policy import MergeRules, HeroMergeRule, decide_merge
        slots = self.slots("111746")
        truth = {2: ("妲己", 1), 5: ("死亡骑士", 1), 6: ("妲己", 2),
                 7: ("死亡骑士", 1), 9: ("妲己", 2), 10: ("妲己", 1)}
        for index, expected in truth.items():
            with self.subTest(slot=index + 1):
                self.assertEqual(expected, slots[index])
        for hero, expected_pair in (("死亡骑士", (5, 7)), ("妲己", (2, 10))):
            with self.subTest(hero=hero):
                decision = decide_merge(slots, MergeRules(
                    heroes={hero: HeroMergeRule(min_keep=0)}, merge_priority=(hero,),
                ), heroes_on_board=9, unlocked_slots=10)
                self.assertEqual(expected_pair, decision.pair)

    def test_小尺寸原图的身份识别与标准尺度一致(self):
        with Image.open(next(ROOT.glob("*_111746_*.png"))) as source:
            small = source.convert("RGB")
        detector = BoardDetector.build()
        raw = self.hero.identify_board(small, detector.detect(small, mirrored=True), mirrored=True)
        normal = self.hero.identify_board(self.frame("111746"),
            detector.detect(self.frame("111746"), mirrored=True), mirrored=True)
        for index in (4, 7, 11):
            self.assertIsNotNone(raw[index])
            self.assertEqual(normal[index].hero, raw[index].hero)

    def test_身份滑窗错认时由连续两帧整格匹配纠正(self):
        from tests.test_runner import SlotIdentityMemoryTests
        from wechat_helper.hero_detector import HeroIdentity
        runner = SlotIdentityMemoryTests()._runner()
        frame = self.frame("111746")
        board = BoardDetector.build().detect(frame, mirrored=True)
        identities = [None] * 12
        identities[6] = HeroIdentity(hero="强袭", score=0.9)
        runner._hero_detector = SimpleNamespace(identify_board=lambda *args, **kwargs: identities)
        runner._star_detector = self.star
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        first = runner._board_slots(frame, board, mirrored=True)
        second = runner._board_slots(frame, board, mirrored=True)
        self.assertEqual(("强袭", None), first[6])
        self.assertEqual(("妲己", 2), second[6])
