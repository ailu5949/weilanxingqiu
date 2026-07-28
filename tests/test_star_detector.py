# -*- coding: utf-8 -*-
"""``wechat_helper.star_detector`` 的单元测试：棋盘格子里英雄的星级与朝向。

标注来源是用户对 `英雄/待标注_星级簇代表.png` 的逐簇标注（23 个簇覆盖 9 张
棋盘图的 66 个已占用格子）。模板取材清单固化在 `config/星级模板取材.json`，
每个（英雄, 星级, 朝向）组合取锚点分最高的一格。

**测试用的格子一律不是模板取材的那一格**，否则等于拿模板和自己比，必然
1.000，什么也证明不了。下面每条都取自与模板不同的棋盘截图。

判定方式与调参依据（实测，见提交说明）：

- 先用空台座下沿把格子**对齐**再比较。对齐质量由锚点匹配分给出，实测裁歪的
  格子锚点分 0.421~0.633，正常的 ≥0.98；门控取 0.90。加上门控后同组合相似度
  最低值从 -0.017 升到 0.521；
- 只在**同一英雄**的模板内部比（身份由 `HeroDetector` 先定），把 32 选 1
  降成 4 星 × 2 朝向的小范围；
- 留一法最近邻在 52 个可判格子上 **52/52 全对**，另有 8 个「该组合仅此一格」
  的格子在留一后被正确拒绝（返回 ``None``），没有硬猜。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.star_detector import StarDetector


def _detector() -> StarDetector:
    return StarDetector.build()


def _frame(path: str) -> Image.Image:
    with Image.open(path) as source:
        return source.convert("RGB")


class StarRecognitionTests(unittest.TestCase):
    """在**非取材**的截图上认出星级与朝向。"""

    def test_recognises_two_star_snow_queen_on_a_different_board(self):
        """雪姬2星朝右的模板取自「7个英雄_雪姬_2星」，这里用另一张图的同组合格。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png"), slot_index=5, hero="雪姬"
        )

        self.assertIsNotNone(result)
        self.assertEqual((result.star, result.direction), (2, "朝右"))

    def test_recognises_one_star_storm_on_a_different_board(self):
        """暴风1星朝右的模板取自「7个英雄_安妮_1星」。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/三星四星完整棋盘图/三星暴风完整棋盘图.png"),
            slot_index=2,
            hero="暴风",
        )

        self.assertIsNotNone(result)
        self.assertEqual((result.star, result.direction), (1, "朝右"))

    def test_recognises_one_star_annie_on_a_different_board(self):
        """安妮1星朝右的模板取自「6个英雄_暴风_2星」。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/7个英雄_安妮_1星.png"), slot_index=4, hero="安妮"
        )

        self.assertIsNotNone(result)
        self.assertEqual((result.star, result.direction), (1, "朝右"))

    def test_recognises_three_star_storm(self):
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/三星四星完整棋盘图/三星暴风完整棋盘图.png"),
            slot_index=10,
            hero="暴风",
        )

        self.assertIsNotNone(result)
        self.assertEqual((result.star, result.direction), (3, "朝右"))


class AlignmentGateTests(unittest.TestCase):
    """对齐不好的格子一律返回 ``None``，绝不拿歪掉的画面去比。"""

    def test_poorly_aligned_slot_yields_no_result(self):
        """该格实测锚点分 0.421（用户一眼看出「截图歪了、画面不完整」）。"""
        board = (
            "英雄/棋盘+英雄/三星四星完整棋盘图/"
            "四星雪姬向右完整棋盘图，右侧四星雪姬向左.png"
        )

        result = _detector().detect(_frame(board), slot_index=6, hero="暴风")

        self.assertIsNone(result, msg="对齐失败时必须返回未知，而不是给一个可能错的星级")

    def test_templates_cut_from_a_badly_aligned_slot_are_not_loaded(self):
        """暴风4星朝右唯一的取材格锚点分只有 0.633，歪模板会污染全部匹配。"""
        loaded = {(t.hero, t.star, t.direction) for t in _detector().templates}

        self.assertNotIn(("暴风", 4, "朝右"), loaded)
        self.assertIn(("暴风", 4, "朝左"), loaded, msg="同英雄的朝左模板取材正常，应保留")


class UnknownCombinationTests(unittest.TestCase):
    """素材没覆盖到的组合必须返回未知，而不是判成最像的那个。"""

    def test_returns_none_when_the_hero_has_no_templates(self):
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png"), slot_index=5, hero="不存在的英雄"
        )

        self.assertIsNone(result)


class BoardScanTests(unittest.TestCase):
    def test_only_occupied_slots_with_a_known_hero_are_examined(self):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png")
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        self.assertEqual(len(stars), len(board.slots))
        for index, identity in enumerate(identities):
            if identity is None:
                self.assertIsNone(stars[index], msg=f"格{index} 没有英雄，不该有星级")

    def test_recognised_stars_are_within_the_valid_range(self):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame("英雄/棋盘+英雄/7个英雄_雪姬_1星.png")
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        recognised = [s for s in stars if s is not None]
        self.assertTrue(recognised, msg="这张图上应至少认出一个星级")
        for star in recognised:
            self.assertIn(star.star, (1, 2, 3, 4))
            self.assertIn(star.direction, ("朝左", "朝右"))


if __name__ == "__main__":
    unittest.main()
