"""11月13日用户标注：右侧第8、11格（代码7、10）均为二星幻洛基。"""
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.board_detector import BoardDetector, recover_occupied_slots
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.star_detector import StarDetector
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.policy.loki_policy import pick_copy_pair


class PhantomFallbackTests(unittest.TestCase):
    rules = MergeRules(main_carry="雷神", default_hero=HeroMergeRule(min_keep=0))

    def test_无同星主C时两个幻洛基可按洛基合成(self):
        slots = [("幻洛基", 2), ("幻洛基", 2), ("雷神", 1)]
        self.assertIsNone(pick_copy_pair(slots, "雷神"))
        self.assertEqual((0, 1), decide_merge(slots, self.rules).pair)

    def test_幻洛基也能和普通同星洛基合成(self):
        self.assertEqual((0, 1), decide_merge([("幻洛基", 2), ("洛基", 2)], self.rules).pair)

    def test_有同星主C时保护幻洛基优先复制(self):
        slots = [("幻洛基", 2), ("幻洛基", 2), ("雷神", 2)]
        self.assertEqual((0, 2), pick_copy_pair(slots, "雷神"))
        self.assertIsNone(decide_merge(slots, self.rules).pair)

    def test_普通洛基的合成上限继续有效(self):
        rules = MergeRules(main_carry="雷神", default_hero=HeroMergeRule(min_keep=0),
            heroes={"洛基": HeroMergeRule(max_star=2, min_keep=0)})
        self.assertIsNone(decide_merge([("幻洛基", 2), ("洛基", 2)], rules).pair)

    def test_未知星级及四星不参与合成(self):
        for star in (None, 4):
            self.assertIsNone(decide_merge([("幻洛基", star), ("幻洛基", star)], self.rules).pair)

    def test_复制与合成均不修改原始识别身份(self):
        slots = [("幻洛基", 2), ("洛基", 2)]
        decide_merge(slots, self.rules)
        self.assertEqual([("幻洛基", 2), ("洛基", 2)], slots)


class Recognition1113Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = Image.open(Path("用户游戏截图/洛基补充1113/ScreenShot_2026-11-13_153320_366.png")).convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        cls.hero = HeroDetector.build()
        cls.star = StarDetector.build()
        cls.board = recover_occupied_slots(cls.image, BoardDetector.build().detect(cls.image, mirrored=True), cls.star, mirrored=True)

    def runner(self):
        from tests.test_loki_recognition import 洛基识别Tests
        fixture = 洛基识别Tests()
        fixture.hero, fixture.star = self.hero, self.star
        return fixture.new_runner()

    def test_两个二星幻洛基均通过真实棋盘识别链路(self):
        slots = self.runner()._board_slots(self.image, self.board, mirrored=True)
        for index in (7, 10):
            with self.subTest(slot=index + 1):
                self.assertEqual(("幻洛基", 2), slots[index])
        # 普通洛基和死骑仍保持各自身份，不能因补模板被吞掉。
        self.assertEqual("洛基", slots[8][0])
        self.assertEqual("死亡骑士", slots[9][0])

    def test_识别结果无二星雷神可合_有二星雷神则复制(self):
        slots = self.runner()._board_slots(self.image, self.board, mirrored=True)
        self.assertIsNone(pick_copy_pair(slots, "雷神"))
        self.assertEqual((7, 10), decide_merge(slots, PhantomFallbackTests.rules).pair)
        slots[1] = ("雷神", 2)
        self.assertEqual((7, 1), pick_copy_pair(slots, "雷神"))

    def test_runner先复制_无同星主C时正常合成拖动(self):
        from tests.test_runner import SlotIdentityMemoryTests
        from unittest.mock import patch
        runner = SlotIdentityMemoryTests()._runner()
        runner._hero_detector, runner._star_detector = self.hero, self.star
        runner._merge_rules = PhantomFallbackTests.rules
        runner._board_is_mirrored = lambda: True
        runner._note_scenery_slots = lambda *a: None
        runner._archive_board_anomalies = lambda *a: None
        self.assertEqual((7, 10), runner._find_merge_pair(self.image, self.board))
        self.assertIsNone(runner._last_copy_pair)
        slots = list(runner._last_slots[:12])
        slots[1] = ("雷神", 2)
        with patch.object(runner, "_board_slots", return_value=slots):
            self.assertIsNone(runner._find_merge_pair(self.image, self.board))
        self.assertEqual((7, 1), runner._last_copy_pair)

    def test_本帧底部金色摆件不能误当一星幻洛基(self):
        from tests.test_runner import SlotIdentityMemoryTests
        runner = SlotIdentityMemoryTests()._runner()
        runner._hero_detector, runner._star_detector = self.hero, self.star
        self.assertIsNone(runner._detect_copy_source(self.image, mirrored=True))


if __name__ == "__main__":
    unittest.main()
