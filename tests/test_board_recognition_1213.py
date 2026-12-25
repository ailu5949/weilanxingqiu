# -*- coding: utf-8 -*-
"""12 月 13 日实机：右侧棋盘有两只幻天使（格 3 的 1 星、格 10 的 3 星），读不出星级所以合不了。

三个原因：
1. 幻天使借天使的灰度星级模板，而天使只有 1 张 3 星取材、1 星姿态也不全，右侧这两格
   星级分 0.496／0.378（门槛 0.60）。补星级取材（格 3、5、10，另有白蛇格 1、6、7、9）。
2. 3 星天使（格 5）、3 星幻天使（格 10）身份图只有一张 3 星模板，认不出身份。补两张实拍。
3. **3 星幻天使被当成普通天使**：三只并排，头发只占命中框一小块，粉色占比 0.117~0.14，
   旧门槛 0.16 放过去了（10-08 雷神那帧的 3 星幻天使同样被读成天使）。门槛改取 0.09。

取材格位都是这一帧的，读数是自比；**身份留出验证**是 10-08 雷神那帧的格 2（没参与取材）。
"""
import unittest
from pathlib import Path

from PIL import Image

from tests.test_board_recognition_1130 import _Shared, _frame
from wechat_helper.board_detector import SlotState
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge

SOURCE = Path("用户游戏截图/识别补充1213/ScreenShot_2026-12-13_130715_657.png")
LEISHEN_1008 = Path("用户游戏截图/雷神/ScreenShot_2026-10-08_175013_796.png")


class 幻天使Tests(_Shared):
    def test_整盘读出来_两只幻天使星级都认得出(self):
        board, slots = self._read(SOURCE, confirmed=set(range(12)))
        self.assertEqual(("天使", 1), slots[2])
        self.assertEqual(("幻天使", 1), slots[3])
        self.assertEqual(("天使", 3), slots[5])
        self.assertEqual(("幻天使", 3), slots[10])
        self.assertEqual(("白蛇", 3), slots[7])
        self.assertEqual(("白蛇", 3), slots[9])
        self.assertTrue(all(s is not None for s in slots[1:]), slots)

    def test_幻天使能当万能牌配同星级(self):
        _board, slots = self._read(SOURCE, confirmed=set(range(12)))
        # 去掉白蛇：只验「没有普通对子时万能牌能配同星级」这一条
        只剩 = tuple(None if (s and s[0] == "白蛇") else s for s in slots)
        decision = decide_merge(
            只剩,
            MergeRules(heroes={"天使": HeroMergeRule(min_keep=0),
                               "孙悟空": HeroMergeRule(min_keep=0)},
                       merge_priority=("天使", "孙悟空")),
            heroes_on_board=7, unlocked_slots=12)
        self.assertIsNotNone(decision.pair, decision)
        a, b = decision.pair
        self.assertTrue({a, b} & {3, 10}, decision)  # 有幻天使参与
        self.assertEqual(slots[a][1], slots[b][1])

    def test_留出_十月那帧的三星幻天使不再被读成天使(self):
        frame = _frame(LEISHEN_1008)
        board = self.board.detect(frame, mirrored=True)
        ids = self.hero.identify_board(frame, board, mirrored=True)
        self.assertEqual("幻天使", ids[2].hero)
        # 同帧金发的天使仍是天使
        self.assertEqual("天使", ids[10].hero)
        self.assertEqual("天使", ids[11].hero)


if __name__ == "__main__":
    unittest.main()
