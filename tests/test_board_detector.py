# -*- coding: utf-8 -*-
"""``wechat_helper.board_detector`` 的单元测试，全部用真实战斗截图验证。

两张截图构成互补的验证集：

- `状态/召唤前_未召唤英雄.png`：开局 7 格全空，其余 5 个候选位未解锁；
- `状态/召唤后_7格占满且在底部生成新的空格子.png`：开局 7 格占满，底部
  随机解锁出第 8 格且为空。

这两张图覆盖了三种格子状态各自的典型样子，也覆盖了「解锁位置随机」这条
规则的实际表现（第 8 格出现在开局 7 格之外）。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.board_detector import (
    BOARD_COLUMNS,
    BOARD_ROWS,
    BoardDetector,
    SlotState,
)
from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config

EMPTY_BOARD = "状态/召唤前_未召唤英雄.png"
FULL_BOARD = "状态/召唤后_7格占满且在底部生成新的空格子.png"


def _detector() -> BoardDetector:
    return BoardDetector.build()


class EmptyBoardTests(unittest.TestCase):
    def test_initial_board_has_seven_empty_slots_and_five_locked(self):
        snapshot = _detector().detect(Image.open(EMPTY_BOARD))

        self.assertEqual(snapshot.empty_count, 7)
        self.assertEqual(snapshot.occupied_count, 0)
        self.assertEqual(snapshot.locked_count, 5)
        self.assertEqual(snapshot.unlocked_count, 7)


class FullBoardTests(unittest.TestCase):
    def test_seven_occupied_plus_one_randomly_unlocked_empty_slot(self):
        snapshot = _detector().detect(Image.open(FULL_BOARD))

        self.assertEqual(snapshot.occupied_count, 7)
        self.assertEqual(snapshot.empty_count, 1)
        self.assertEqual(snapshot.locked_count, 4)
        self.assertEqual(snapshot.unlocked_count, 8)

    def test_newly_unlocked_slot_is_outside_the_initial_seven(self):
        """第 8 格解锁在开局 7 格之外，正是「解锁位置随机」的实际表现。"""
        snapshot = _detector().detect(Image.open(FULL_BOARD))

        empty_indexes = [i for i, state in enumerate(snapshot.slots) if state is SlotState.EMPTY]

        self.assertEqual(len(empty_indexes), 1)
        self.assertNotIn(empty_indexes[0], BoardDetector.INITIAL_SLOT_INDEXES)


class CrossValidationTests(unittest.TestCase):
    """用未参与调参的棋盘截图交叉验证，文件名里的英雄数即为标注。

    `6个英雄_暴风_2星` 曾暴露过一个真实缺陷：2 星英雄是并排两个小人，会盖住
    台座左边框，只看左边沿会把该格误判为未解锁（漏掉一个英雄）。因此改为
    下沿与左边沿取较高者。这条用例把该场景固定下来。
    """

    def test_board_with_six_heroes_reports_six_occupied(self):
        snapshot = _detector().detect(Image.open("英雄/棋盘+英雄/6个英雄_暴风_2星.png"))

        self.assertEqual(snapshot.occupied_count, 6)

    def test_board_with_seven_heroes_reports_seven_occupied(self):
        snapshot = _detector().detect(Image.open("英雄/棋盘+英雄/7个英雄_冰姬_1星.png"))

        self.assertEqual(snapshot.occupied_count, 7)


class GridConsistencyTests(unittest.TestCase):
    def test_derived_initial_slots_match_calibrated_regions(self):
        """推断出的网格必须与 `regions.json` 中实测标定的开局 7 格吻合。

        12 个候选位里只有 7 个是在截图上逐个画框验证过的，另外 5 个由网格
        外推得到。这条测试把外推锁在实测值上：一旦网格常数被改动到与标定
        坐标不符，立刻失败。
        """
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = _detector()

        for order, index in enumerate(BoardDetector.INITIAL_SLOT_INDEXES, start=1):
            with self.subTest(slot=order):
                derived = detector.slot_region(index)
                calibrated = regions[f"英雄格子_{order:02d}"]
                self.assertAlmostEqual(derived.x, calibrated.x, places=3)
                self.assertAlmostEqual(derived.y, calibrated.y, places=3)

    def test_grid_covers_twelve_candidate_positions(self):
        self.assertEqual(len(BOARD_COLUMNS) * len(BOARD_ROWS), 12)


class SlotUnlockRuleTests(unittest.TestCase):
    """`slot_unlocked = min(7 + summon_count // 5, 12)` 与画面实测的对照。"""

    def test_detected_unlocked_count_never_below_seven(self):
        for path in (EMPTY_BOARD, FULL_BOARD):
            with self.subTest(path=path):
                snapshot = _detector().detect(Image.open(path))

                self.assertGreaterEqual(snapshot.unlocked_count, 7)
                self.assertLessEqual(snapshot.unlocked_count, 12)


if __name__ == "__main__":
    unittest.main()
