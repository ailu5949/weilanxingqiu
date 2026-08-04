# -*- coding: utf-8 -*-
"""邀请挂件与「战斗邀请」弹框的识别。

挂件那条断言是本模块的重点：它会盖在**任意**非战斗页面上，而程序会在
`UNKNOWN` 页面上也照它点下去（对「未知页面一律不点」的一次有意破例）。
支撑这次破例的全部依据就是「模板本身足够硬」，所以误报必须为零。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.invite_detector import InviteDetector

_挂件页 = "用户游戏截图/接受组队邀请/01非战斗页面，右侧中部都有可能弹出合作邀请.png"
_弹框两条 = "用户游戏截图/接受组队邀请/02点击弹出的合作邀请提示，进入被邀请列表.png"
_弹框一条 = "用户游戏截图/组队当队员/队友邀请组队彩虹2.png"

#: 没有挂件的页面。挂件在这些上面一律不能命中——误报的后果是去点一个不存在的
#: 东西，而那一下会落在别的控件上。
_没有挂件的页面 = (
    "用户游戏截图/windows图10_游戏主页面.png",
    "用户游戏截图/关掉缩放后的截屏.png",
    "用户游戏截图/Windows图2_合作模式待机.png",
    "用户游戏截图/Windows图3_组队大厅.png",
    "用户游戏截图/Windows图4_邀请列表.png",
    "用户游戏截图/Windows图6_战斗页面.png",
    "用户游戏截图/Windows图9_胜利结算.png",
    "用户游戏截图/组队当队员/聊天窗_招募频道.png",
    "用户游戏截图/组队当队员/招募频道_选择难度.png",
    "用户游戏截图/组队当队员/加入队伍后.png",
    "用户游戏截图/组队当队员/彩虹2层，队员未准备状态.png",
    "用户游戏截图/矿鼠之家/ScreenShot_2026-07-29_021217_704.png",
)


def _load(path: str) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB")


class 挂件Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = InviteDetector()

    def test_取材页认得出挂件(self):
        snapshot = self.detector.detect(_load(_挂件页), state="HOME")

        self.assertTrue(snapshot.widget_present)
        self.assertIsNotNone(snapshot.widget_point)

    def test_挂件落点在画面右侧中部(self):
        frame = _load(_挂件页)

        x, y = self.detector.detect(frame, state="HOME").widget_point

        self.assertGreater(x, 0.70 * frame.width, msg=f"挂件在右侧，x={x}")
        self.assertTrue(0.55 * frame.height < y < 0.75 * frame.height, msg=f"y={y}")

    def test_没有挂件的页面一律不误报(self):
        """破例在 UNKNOWN 页面上也点，靠的就是这一条为零。"""
        for path in _没有挂件的页面:
            with self.subTest(截图=path):
                self.assertFalse(
                    self.detector.detect(_load(path), state="HOME").widget_present
                )

    def test_战斗中的页面根本不检测(self):
        """名单里的页面上连模板匹配都不做——省的不只是算力，更是不给误报机会。"""
        snapshot = self.detector.detect(_load(_挂件页), state="BATTLE")

        self.assertFalse(snapshot.widget_present)
        self.assertIsNone(snapshot.widget_point)


class 弹框Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = InviteDetector()

    def test_两条邀请读出两个接受坐标(self):
        frame = _load(_弹框两条)

        snapshot = self.detector.detect(frame, state="BATTLE_INVITE_DIALOG")

        self.assertEqual(len(snapshot.accept_points), 2)

    def test_一条邀请只读出一个(self):
        frame = _load(_弹框一条)

        snapshot = self.detector.detect(frame, state="BATTLE_INVITE_DIALOG")

        self.assertEqual(len(snapshot.accept_points), 1)

    def test_接受坐标落在右侧那一列(self):
        frame = _load(_弹框两条)

        snapshot = self.detector.detect(frame, state="BATTLE_INVITE_DIALOG")

        for point in snapshot.accept_points:
            with self.subTest(坐标=point):
                self.assertTrue(
                    0.62 * frame.width < point[0] < 0.90 * frame.width,
                    msg=f"「接受」在右侧那一列，x={point[0]}",
                )

    def test_第一条在第二条上面(self):
        frame = _load(_弹框两条)

        points = self.detector.detect(frame, state="BATTLE_INVITE_DIALOG").accept_points

        self.assertLess(points[0][1], points[1][1], msg="自上而下排列")

    def test_红叉坐标读得出(self):
        frame = _load(_弹框两条)

        snapshot = self.detector.detect(frame, state="BATTLE_INVITE_DIALOG")

        self.assertIsNotNone(snapshot.close_point)
        self.assertGreater(snapshot.close_point[0], 0.80 * frame.width)
        self.assertLess(snapshot.close_point[1], 0.20 * frame.height)

    def test_不在弹框页时不读列表(self):
        snapshot = self.detector.detect(_load(_弹框两条), state="HOME")

        self.assertEqual(snapshot.accept_points, ())


if __name__ == "__main__":
    unittest.main()
