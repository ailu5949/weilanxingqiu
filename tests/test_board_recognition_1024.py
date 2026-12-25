# -*- coding: utf-8 -*-
"""10 月 24 日实机：右下与最下排的两只 2 星死骑漏认。

格 8、11 分别补取材，两种攻击姿态不能互相覆盖。这是取材自比回归，
只验证这张截图接通棋盘、星级和合成链路，不代表未见动画的识别率。
"""
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import BoardDetector, SlotState, recover_occupied_slots
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.runner import AutomationRunner
from wechat_helper.star_detector import StarDetector


FRAME = Path(__file__).resolve().parent.parent / (
    "用户游戏截图/识别补充1024/ScreenShot_2026-10-24_104146_742.png"
)


class 右侧二星死骑Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.star = StarDetector.build()
        with Image.open(FRAME) as source:
            cls.frame = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        cls.raw_board = BoardDetector.build().detect(cls.frame, mirrored=True)
        cls.board = recover_occupied_slots(
            cls.frame, cls.raw_board, cls.star, mirrored=True,
        )
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._hero_detector = HeroDetector.build()
        runner._star_detector = cls.star
        runner._slot_identities = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        cls.slots = runner._board_slots(cls.frame, cls.board, mirrored=True)

    def test_右下死骑不再被当成未解锁(self):
        self.assertIs(SlotState.OCCUPIED, self.board.slots[8])

    def test_两种姿态都读成二星死骑(self):
        for index in (8, 11):
            with self.subTest(index=index):
                self.assertEqual(("死亡骑士", 2), self.slots[index])

    def test_两只二星死骑进入合成(self):
        decision = decide_merge(self.slots, MergeRules(
            heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
            merge_priority=("死亡骑士", "强袭"),
        ), heroes_on_board=self.board.occupied_count,
           unlocked_slots=self.board.unlocked_count)
        self.assertEqual((8, 11), decision.pair)

    def test_补材不把空格和机关格变成英雄(self):
        self.assertIs(SlotState.EMPTY, self.board.slots[0])
        for index in (1, 3):
            with self.subTest(index=index):
                self.assertIs(SlotState.LOCKED, self.board.slots[index])
                self.assertIsNone(self.slots[index])


if __name__ == "__main__":
    unittest.main()
