# -*- coding: utf-8 -*-
"""``wechat_helper.hero_detector`` 的单元测试，用真实棋盘截图验证。

标注来源是棋盘截图的文件名：`三星暴风完整棋盘图` 意味着该局棋盘上至少有一个
三星暴风，`7个英雄_冰姬_1星` 意味着有一星冰姬。这类标注只能验证「认出了什么」，
不能验证每一格分别是什么（没有逐格标注），因此断言写成「该英雄必须出现在
识别结果中」，而不是「第几格是什么」。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.board_detector import BoardDetector
from wechat_helper.hero_detector import HeroDetector

BOARD_DIR = "英雄/棋盘+英雄"
HIGH_STAR_DIR = f"{BOARD_DIR}/三星四星完整棋盘图"


def _identify(path: str):
    frame = Image.open(path)
    board = BoardDetector.build().detect(frame)
    return HeroDetector.build().identify_board(frame, board)


class HeroIdentityTests(unittest.TestCase):
    """英雄身份：取该英雄全部模板的跨星级最高分，星级不参与身份判定。"""

    def test_recognises_baofeng_on_its_own_board(self):
        heroes = {hit.hero for hit in _identify(f"{HIGH_STAR_DIR}/三星暴风完整棋盘图.png") if hit}

        self.assertIn("暴风", heroes)

    def test_recognises_bingji_on_its_own_board(self):
        heroes = {hit.hero for hit in _identify(f"{BOARD_DIR}/7个英雄_冰姬_1星.png") if hit}

        self.assertIn("冰姬", heroes)

    def test_recognises_multiple_distinct_heroes_on_a_mixed_board(self):
        """混编棋盘上应当认出不止一种英雄，而不是把所有格子都判成同一个。"""
        heroes = {hit.hero for hit in _identify(f"{BOARD_DIR}/7个英雄_冰姬_1星.png") if hit}

        self.assertGreaterEqual(len(heroes), 2)


class StarLevelIsNotReportedTests(unittest.TestCase):
    """星级刻意不由本模块给出——模板匹配判不了小人数量。

    两种基于模板的判法都被数据否掉：格内滑窗时小模板匹配局部会赢过大模板
    匹配整体（三星格子被判成一二星）；整格归一化比对得分只有 0.18~0.53，
    星级同样随机。与其给一个调用方无从判断真假的数字，不如不给。
    """

    def test_identity_carries_no_star_field(self):
        hits = [hit for hit in _identify(f"{HIGH_STAR_DIR}/三星暴风完整棋盘图.png") if hit]

        self.assertTrue(hits)
        self.assertFalse(hasattr(hits[0], "star"))

    def test_identity_still_works_on_four_star_board(self):
        """四星是另一副形态，身份识别仍须认得出是同一个英雄。"""
        heroes = {hit.hero for hit in _identify(f"{HIGH_STAR_DIR}/四星暴风向左完整棋盘图.png") if hit}

        self.assertIn("暴风", heroes)


class UnoccupiedSlotTests(unittest.TestCase):
    def test_empty_and_locked_slots_yield_no_identity(self):
        """未占用的格子不做识别，直接给 None——空台座上没有英雄可认。"""
        path = "状态/召唤前_未召唤英雄.png"

        hits = _identify(path)

        self.assertTrue(all(hit is None for hit in hits), msg=f"空棋盘不应识别出英雄：{hits}")


if __name__ == "__main__":
    unittest.main()
