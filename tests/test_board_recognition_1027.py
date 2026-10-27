# -*- coding: utf-8 -*-
"""10 月 27 日实机：右侧两个 3 星死亡骑士（格 8、9）不合成。

使用者说的「9 位、10 位」从 1 数，即代码里的格 8、9。原先这两格星级只有 0.44~0.48
（门槛 0.60），格 8 还因蓝色特效被判成未解锁；星级读不出就不参与配对，变身术也挑不到它们。
格 8、9（3 星）与格 6（2 星）都补进星级取材。**这三格全是取材自比，没有留出格**——
同一张图里两只 3 星死骑姿态不同，拿格 8 做模板时格 9 只有 0.47，说明换个攻击动作仍可能认不出。
"""
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import BoardDetector, SlotState, recover_occupied_slots
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.runner import AutomationRunner
from wechat_helper.star_detector import StarDetector

FRAME = Path("用户游戏截图/识别补充1027/ScreenShot_2026-10-27_143734_962.png")


class 右侧三星死骑Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.star = StarDetector.build()
        cls.hero = HeroDetector.build()
        with Image.open(FRAME) as source:
            cls.frame = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        cls.board = recover_occupied_slots(
            cls.frame, BoardDetector.build().detect(cls.frame, mirrored=True), cls.star, mirrored=True,
        )
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._hero_detector = cls.hero
        runner._star_detector = cls.star
        runner._slot_identities = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        cls.slots = runner._board_slots(cls.frame, cls.board, mirrored=True)

    def test_格8不再被当成未解锁(self):
        self.assertIs(SlotState.OCCUPIED, self.board.slots[8])

    def test_两只三星与一只二星读得出(self):
        self.assertEqual(("死亡骑士", 3), self.slots[8])
        self.assertEqual(("死亡骑士", 3), self.slots[9])
        self.assertEqual(("死亡骑士", 2), self.slots[6])

    def test_两只三星进入合成(self):
        decision = decide_merge(self.slots, MergeRules(
            heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
            merge_priority=("死亡骑士", "强袭"),
        ), heroes_on_board=10, unlocked_slots=10)
        self.assertEqual((8, 9), decision.pair)


if __name__ == "__main__":
    unittest.main()
