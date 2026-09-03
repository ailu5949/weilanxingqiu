# -*- coding: utf-8 -*-
"""认哪个窗口、以及客户区里要裁掉哪一圈。

## 为什么要认多个标题

游戏有两条跑法：Windows 微信小程序（窗口标题就是「永远的蔚蓝星球」），以及
安卓模拟器（雷电的顶层窗口标题是「雷电模拟器」，游戏名只是它自己画在标签页上
的字，`GetWindowTextW` 读不到）。两者的其余部分完全一样——点击走真实鼠标事件、
截图抓屏幕矩形、热键与窗口是谁无关——所以只差「按哪个名字去找」。

**优先级按配置里的先后，不按窗口枚举顺序。** 两个都开着时必须有个确定的答案，
而 `EnumWindows` 的顺序是 z 序、随便点一下就会变。

## 为什么要有客户区内边距

模拟器的客户区里混着它自己的壳（顶部那条标签栏，右侧可能还有工具条），而全套
区域都是 0.0~1.0 的**相对坐标**——壳算进去之后所有坐标整体偏移加缩放。所以要
把壳裁掉，让「客户区」只剩游戏画面。

**内边距必须按标题分别配**：小程序那条路一个像素都不能裁（裁了就把现在好好的
坐标弄坏），模拟器那条要裁掉标题栏。一份全局的数值表达不了这件事。

## 最要紧的一条：截图、点击、拖动必须裁同一圈

「视觉层量出来的坐标要换算回实际客户区」这个坑在本项目里犯过**三次**（招募频道
「加入」、彩虹层宝箱、矿区「一键收矿」），每次的表现都一样——点击照常
`executed`，日志一个字都看不出来。内边距是同一类东西：截图裁了而点击没裁，
就是整体偏移一个标题栏的高度，而且**不报错**。

所以裁剪只做在 `get_client_bounds` 这**一处**，另外三个函数全都经过它——下面有
一条扫源码的测试钉着这件事，加第四个消费者时也得走同一条路。
"""
from __future__ import annotations

import inspect
import unittest

from wechat_helper import window as win


class 选窗口Tests(unittest.TestCase):
    def test_单个字符串照旧可用(self):
        """老配置写的是一个字符串，升级后不能起不来。"""
        self.assertEqual(
            win.pick_window("永远的蔚蓝星球", [(1, "别的窗口"), (2, "永远的蔚蓝星球")]),
            2,
        )

    def test_子串就算命中(self):
        """雷电多开时标题会带实例名，微信那边也带过后缀。"""
        self.assertEqual(win.pick_window(["雷电模拟器"], [(7, "雷电模拟器-2")]), 7)

    def test_按配置里的先后定优先级_不按枚举顺序(self):
        """两个都开着时必须有确定的答案；`EnumWindows` 给的是 z 序。"""
        窗口 = [(1, "雷电模拟器"), (2, "永远的蔚蓝星球")]

        self.assertEqual(win.pick_window(["永远的蔚蓝星球", "雷电模拟器"], 窗口), 2)
        self.assertEqual(win.pick_window(["雷电模拟器", "永远的蔚蓝星球"], 窗口), 1)

    def test_一个都不匹配就是没找到(self):
        self.assertIsNone(win.pick_window(["永远的蔚蓝星球"], [(1, "记事本")]))

    def test_空标题的窗口不会被空串命中(self):
        """`"" in 任何字符串` 恒为真——配置层挡着空串，这里再兜一道。"""
        self.assertIsNone(win.pick_window([], [(1, "随便什么")]))


class 客户区内边距Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(win.set_client_insets, win.client_insets())

    def test_没配就是一个像素都不裁(self):
        win.set_client_insets({})
        self.assertEqual(win.inset_for_title("雷电模拟器"), (0, 0, 0, 0))

    def test_按标题子串挑(self):
        win.set_client_insets({"雷电模拟器": (0, 29, 0, 0)})

        self.assertEqual(win.inset_for_title("雷电模拟器-2"), (0, 29, 0, 0))
        self.assertEqual(win.inset_for_title("永远的蔚蓝星球"), (0, 0, 0, 0))

    def test_裁掉之后左上角右移下移_宽高变小(self):
        原 = win.ClientBounds(left=100, top=200, right=700, bottom=1400)

        裁 = win.apply_inset(原, (3, 29, 5, 7))

        self.assertEqual((裁.left, 裁.top, 裁.right, 裁.bottom), (103, 229, 695, 1393))
        self.assertEqual((裁.width, 裁.height), (592, 1164))

    def test_裁没了就报错_而不是交出一个空矩形(self):
        """空矩形会一路走到截图那一步才炸，报错在这里指得明白得多。"""
        with self.assertRaises(ValueError):
            win.apply_inset(win.ClientBounds(0, 0, 100, 100), (60, 0, 60, 0))

    def test_设置返回上一份_便于复位(self):
        win.set_client_insets({"甲": (1, 1, 1, 1)})
        上一份 = win.set_client_insets({"乙": (2, 2, 2, 2)})

        self.assertEqual(上一份, {"甲": (1, 1, 1, 1)})


class 裁剪只做在一处Tests(unittest.TestCase):
    """截图、点击、拖动都必须经过 `get_client_bounds`。

    这一条挡的是「加第四个消费者时自己去算屏幕坐标」——那样它就绕过了内边距，
    表现是点击整体偏移一个标题栏的高度，而**点击照常 executed、日志安静**。
    """

    def test_三个函数都走_get_client_bounds(self):
        for 函数 in (win.capture_client, win.click_client_point, win.drag_client_point):
            with self.subTest(函数=函数.__name__):
                源码 = inspect.getsource(函数)
                self.assertIn("get_client_bounds(", 源码)

    def test_get_client_bounds_自己会套内边距(self):
        self.assertIn("apply_inset(", inspect.getsource(win.get_client_bounds))


if __name__ == "__main__":
    unittest.main()


class 反推上边距Tests(unittest.TestCase):
    """`--window` 用它回答「该填多少」。

    模拟器的壳最常见的就是顶上那条标签栏，而游戏画面的宽高比是固定的——
    宽度不动，把高度减到「宽 ÷ 参考比值」，差出来的就是它。
    """

    参考 = (598, 1116)

    def test_顶上一条标题栏就能反推出来(self):
        # 598 宽的画面应有 1116 高；实测 1145 高，多出来的 29 就是标题栏。
        self.assertEqual(win.suggest_inset((598, 1145), self.参考), (0, 29, 0, 0))

    def test_本来就对的不用裁(self):
        self.assertIsNone(win.suggest_inset((598, 1116), self.参考))

    def test_画面比应有的还矮就说反推不出来(self):
        """那说明左右也有壳、或者模拟器分辨率本身设错了——该去改分辨率。

        硬给一个数会把人引向「照着填就好了」，而那只会裁得更不对。
        """
        self.assertIsNone(win.suggest_inset((598, 1000), self.参考))

    def test_按比例缩过的窗口一样算得出(self):
        """模拟器窗口被拖小时游戏画面等比缩，标题栏高度不变。"""
        # 448 宽的画面应有 836 高（448*1116/598 = 836.0）；加 29 的标题栏。
        self.assertEqual(win.suggest_inset((448, 865), self.参考), (0, 29, 0, 0))
