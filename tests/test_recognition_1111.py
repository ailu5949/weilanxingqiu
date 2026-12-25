# -*- coding: utf-8 -*-
"""实机取材与跨帧回归；只标注已提供的二星死骑、一星特殊洛基。"""
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

from wechat_helper.board_detector import BoardDetector, recover_occupied_slots, slot_region_for
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.runner import AutomationRunner
from wechat_helper.star_detector import StarDetector, _to_gray
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge

ROOT = Path("用户游戏截图/洛基补充1111")


def frame(name):
    with Image.open(ROOT / name) as source:
        return source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)


class Recognition1111Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hero = HeroDetector.build()
        cls.star = StarDetector.build()
        cls.board = BoardDetector.build()

    def slots(self, image, mirrored=True):
        board = recover_occupied_slots(image, self.board.detect(image, mirrored=mirrored), self.star, mirrored=mirrored)
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._hero_detector, runner._star_detector = self.hero, self.star
        runner._slot_identities = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        return runner._board_slots(image, board, mirrored=mirrored)

    def test_两张图右侧两组二星死骑都可读(self):
        for name in ["ScreenShot_2026-11-11_085719_412.png", "ScreenShot_2026-11-11_085737_917.png"]:
            image = frame(name)
            self.assertIsNotNone(self.star.estimate_offset(_to_gray(image), mirrored=True))
            slots = self.slots(image)
            for index in (7, 8):
                with self.subTest(name=name, slot=index):
                    self.assertEqual(("死亡骑士", 2), slots[index])
            decision = decide_merge(slots, MergeRules(
                default_hero=HeroMergeRule(min_keep=0), merge_priority=("死亡骑士",),
            ))
            self.assertEqual((7, 8), decision.pair)

    def test_金绿普通洛基身份和星级跨帧可读(self):
        for name, index in [("20261111_125833_星级认不出.png", 10), ("20261111_132632_星级认不出.png", 10), ("20261111_143649_英雄认不出.png", 9)]:
            with self.subTest(name=name):
                self.assertEqual(("洛基", 1), self.slots(frame(name))[index])

    def test_紫色普通洛基不会被当成特殊(self):
        for name, indexes in [("20261111_135704_英雄认不出.png", (7, 9)), ("20261111_143649_英雄认不出.png", (3, 6))]:
            slots = self.slots(frame(name), mirrored=False)
            for index in indexes:
                with self.subTest(name=name, slot=index):
                    self.assertIsNotNone(slots[index])
                    self.assertEqual("洛基", slots[index][0])

    def test_特殊黑绿洛基在独立位置识别_不混入棋盘(self):
        from wechat_helper.loki_detector import copy_source_region
        image = frame("20261111_125833_星级认不出.png")
        slots = self.slots(image)
        self.assertEqual([], [i for i, s in enumerate(slots) if s and s[0] == "幻洛基"])
        for name in ["20261111_125833_星级认不出.png", "20261111_132632_星级认不出.png", "20261111_143649_英雄认不出.png"]:
            image = frame(name)
            region = copy_source_region(mirrored=True)
            identity = self.hero.identify(image, region)
            self.assertEqual("幻洛基", identity.hero)
            star = self.star.detect_region(image, region, identity.hero, mirrored=True)
            self.assertIsNotNone(star)
            self.assertEqual(1, star.star)

    def test_普通底部摆件不能成为特殊洛基源(self):
        from tests.test_runner import SlotIdentityMemoryTests
        runner = SlotIdentityMemoryTests()._runner()
        runner._hero_detector, runner._star_detector = self.hero, self.star
        for path in [Path("状态/召唤前_未召唤英雄.png"), Path("用户游戏截图/识别补充1027/ScreenShot_2026-10-27_143734_962.png")]:
            with Image.open(path) as source:
                image = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
            for mirrored in (False, True):
                with self.subTest(path=path, mirrored=mirrored):
                    self.assertIsNone(runner._detect_copy_source(image, mirrored=mirrored))

    def test_真实执行入口能接收特殊洛基的多个姿态(self):
        from tests.test_runner import SlotIdentityMemoryTests
        runner = SlotIdentityMemoryTests()._runner()
        runner._hero_detector, runner._star_detector = self.hero, self.star
        for name in ["ScreenShot_2026-11-11_085719_412.png", "ScreenShot_2026-11-11_085737_917.png", "20261111_132632_星级认不出.png", "20261111_143649_英雄认不出.png"]:
            with self.subTest(name=name):
                self.assertEqual(("幻洛基", 1), runner._detect_copy_source(frame(name), mirrored=True))

    def test_只借同帧对侧强一致锚点_单锚和错位不采信(self):
        image = _to_gray(frame("ScreenShot_2026-11-11_085719_412.png"))
        def hit(gray, index, anchor, padding, mirrored):
            if mirrored:
                return None
            return [(1, -5, .96), (2, -4, .886)][index] if index < 2 else None
        with patch("wechat_helper.star_detector._anchor_hit", side_effect=hit):
            self.assertEqual((-1, -4), self.star.estimate_offset(image, mirrored=True))
        for hits in [[(1, -5, .99)], [(1, -5, .99), (8, 0, .99)]]:
            def unmatched(gray, index, anchor, padding, mirrored):
                return hits[index] if index < len(hits) else None
            with patch("wechat_helper.star_detector._anchor_hit", side_effect=unmatched):
                self.assertIsNone(self.star.estimate_offset(image, mirrored=True))


if __name__ == "__main__":
    unittest.main()
