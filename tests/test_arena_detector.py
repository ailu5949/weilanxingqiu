# -*- coding: utf-8 -*-
"""竞技场页面上的读数：领票面板各行、快速战斗按钮、两个战力、强化/召唤买不买得起、胜利页「返回」。

全部用使用者的实机截图（`用户游戏截图/竞技场对战/`）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.arena_detector import ArenaDetector

_D = Path("用户游戏截图/竞技场对战")


def _图(名):
    return Image.open(_D / 名).convert("RGB")


class 领票面板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = ArenaDetector.build()

    def test_三行都能领_还能买(self):
        s = self.d.detect(_图("领取门票界面.png"), "ARENA_TICKET_PANEL")
        self.assertEqual((0, 1, 2), s.claimable_rows)
        self.assertTrue(s.buy_available)

    def test_都领过了_只剩买(self):
        s = self.d.detect(_图("门票全部领取完毕界面.png"), "ARENA_TICKET_PANEL")
        self.assertEqual((), s.claimable_rows)
        self.assertTrue(s.buy_available)

    def test_没票跳过来的面板(self):
        s = self.d.detect(_图("没票了继续点开始匹配_跳到竞技券窗口.png"), "ARENA_TICKET_PANEL")
        self.assertEqual((), s.claimable_rows)


class 快速战斗按钮Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = ArenaDetector.build()

    def test_左右都有(self):
        s = self.d.detect(_图("点击匹配会匹配到三个人，三个人战力都不同，加分也不同.png"), "ARENA_PICK_OPPONENT")
        self.assertEqual((True, True), (s.quick_left, s.quick_right))

    def test_各批都读得出来_不抛(self):
        for 名 in ("点击匹配画面1.png", "匹配不满意，点击右下角换一批1次后画面.png", "匹配不满意，点击右下角换一批3次后画面.png"):
            with self.subTest(名=名):
                s = self.d.detect(_图(名), "ARENA_PICK_OPPONENT")
                self.assertIn(s.quick_left, (True, False))
                self.assertIn(s.quick_right, (True, False))


    def test_中间那张也能快速战斗(self):
        """使用者 2026-12-28：中间明明能快速战斗，却只打左边。"""
        s = self.d.detect(_图("选择对手_三个都能快速战斗.png"), "ARENA_PICK_OPPONENT")
        self.assertEqual((True, True, True), (s.quick_left, s.quick_middle, s.quick_right))

    def test_中间是绿剑不算(self):
        s = self.d.detect(_图("点击匹配会匹配到三个人，三个人战力都不同，加分也不同.png"), "ARENA_PICK_OPPONENT")
        self.assertFalse(s.quick_middle)


class 战力Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = ArenaDetector.build()

    def test_对手低(self):
        s = self.d.detect(_图("对手战力比自己低.png"), "ARENA_CONFIRM")
        self.assertEqual((31190, 43384), (s.enemy_power, s.my_power))

    def test_对手高(self):
        s = self.d.detect(_图("对手战力比自己高.png"), "ARENA_CONFIRM")
        self.assertEqual((55744, 43384), (s.enemy_power, s.my_power))

    def test_缺哪些数字要报得出来(self):
        """样本里没有 2 和 6：含这两个数字的战力会读不出（按「比我高」处理）。--check 要点名。"""
        self.assertEqual(("2", "6"), self.d.missing_power_digits())


class 买得起Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = ArenaDetector.build()

    def _读(self, 名):
        s = self.d.detect(_图(名), "ARENA_BATTLE")
        return s.upgrade_ok, s.summon_ok

    def test_强化红_召唤白(self):
        self.assertEqual((False, True), self._读("战斗画面2-横向棋盘.png"))

    def test_都红(self):
        self.assertEqual((False, False), self._读("战斗画面3-横向单人棋盘.png"))

    def test_都白(self):
        self.assertEqual((True, True), self._读("战斗画面5.png"))

    def test_强化红_召唤白_另一张(self):
        self.assertEqual((False, True), self._读("战斗画面6.png"))


class 胜利返回Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = ArenaDetector.build()

    def test_两种版式都找得到返回(self):
        """多一块「输出统计」时两个按钮整体往下挪约 11%，所以位置要现找。"""
        for 名, 下限, 上限 in (("战斗胜利2.png", 0.80, 0.88), ("战斗胜利画面3.png", 0.92, 0.99)):
            with self.subTest(名=名):
                帧 = _图(名)
                s = self.d.detect(帧, "ARENA_VICTORY")
                self.assertIsNotNone(s.return_point)
                # 坐标在参考尺度 598x1116 上（runner 再统一换算回实际客户区）。
                x, y = s.return_point
                self.assertTrue(0.6 < x / 598 < 0.8, x / 598)
                self.assertTrue(下限 < y / 1116 < 上限, y / 1116)


if __name__ == "__main__":
    unittest.main()
