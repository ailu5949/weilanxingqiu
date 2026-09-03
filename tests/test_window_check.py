# -*- coding: utf-8 -*-
"""`--window` 这份报告。

它存在的理由只有一个：**模拟器那圈壳该裁掉多少，只能实测**。`GetClientRect`
到底含不含那条标签栏，各家模拟器不一样；猜一个数填进配置的后果是坐标整体偏移，
而**点击照常 `executed`、日志一个字都看不出来**——「量出来的坐标要换算回实际
客户区」这个坑本项目已经犯过三次，每次都是这个表现。

报告本身是纯函数（`window_report`），Win32 那几句留在 `run_window_check` 里。
"""
from __future__ import annotations

import unittest

from wechat_helper.app import window_report

_两条跑法 = ("永远的蔚蓝星球", "雷电模拟器")


def _报(**kwargs) -> str:
    默认 = dict(
        titles=_两条跑法, matched_title=None, raw_size=None, inset=(0, 0, 0, 0)
    )
    默认.update(kwargs)
    return "\n".join(window_report(**默认))


class 找不到窗口Tests(unittest.TestCase):
    def test_说清楚要填的是顶层窗口的标题(self):
        """雷电把游戏名画在自己的标签页上，而 `GetWindowTextW` 读不到那个字。

        不点破的话，人会照着截图里看到的「永远的蔚蓝星球」去填，然后对着
        「找不到游戏窗口」查很久——那个名字明明就在屏幕上。
        """
        文本 = _报()

        self.assertIn("没找到", 文本)
        self.assertIn("顶层窗口", 文本)
        self.assertIn("雷电模拟器", 文本)


class 比例一致Tests(unittest.TestCase):
    def test_微信小程序那条路直接放行(self):
        文本 = _报(matched_title="永远的蔚蓝星球", raw_size=(598, 1116))

        self.assertIn("✅", 文本)
        self.assertNotIn("client_inset", 文本)


class 比例不一致Tests(unittest.TestCase):
    def test_给出可以直接粘的那一行(self):
        """顶上多出 29 像素的标签栏——报告要直接把该填的 JSON 写出来。"""
        文本 = _报(matched_title="雷电模拟器", raw_size=(598, 1145))

        self.assertIn("⚠", 文本)
        self.assertIn('"client_inset": { "雷电模拟器": [0, 29, 0, 0] }', 文本)

    def test_已经裁过一部分时给的是合计值_不是增量(self):
        """填进配置的是绝对值。给增量的话，照着填一次只裁掉差额，还得再来一轮。

        598 宽的画面应有 1116 高；实测客户区 1155，总共该裁 39，其中 10 已经
        在配置里了——报告要说 39，不是剩下的 29。
        """
        文本 = _报(matched_title="雷电模拟器", raw_size=(598, 1155), inset=(0, 10, 0, 0))

        self.assertIn("[0, 39, 0, 0]", 文本)

    def test_画面比应有的还矮就直说反推不出来(self):
        """那时该去改模拟器分辨率。硬给一个数会把人引向「照着填就好了」。"""
        文本 = _报(matched_title="雷电模拟器", raw_size=(598, 1000))

        self.assertIn("反推不出", 文本)
        self.assertNotIn('"client_inset"', 文本)


class 入口接线Tests(unittest.TestCase):
    def test_window_是一条独立支路_不跑素材检查(self):
        """素材检查要几秒并读一大堆图；查个窗口不该等它。"""
        import inspect

        from wechat_helper import app

        源码 = inspect.getsource(app.main)
        self.assertIn("args.window", 源码)
        self.assertIn("run_window_check()", 源码)


if __name__ == "__main__":
    unittest.main()


class 比例告警指向修法Tests(unittest.TestCase):
    """比例不对时那条告警要说得出下一步做什么。

    模拟器那条标签栏也算在客户区里，而「请检查窗口是不是被拉成了非标准比例」
    对模拟器的使用者毫无可操作性——窗口没被拉过，多出来的是壳。
    """

    def test_告警里提到_window(self):
        import logging

        from wechat_helper.runner import AutomationRunner

        with self.assertLogs("wechat_helper", level=logging.WARNING) as captured:
            self.assertFalse(
                AutomationRunner.check_client_size(
                    AutomationRunner.__new__(AutomationRunner), (561, 1012)
                )
            )

        self.assertIn("--window", "\n".join(captured.output))
        self.assertIn("client_inset", "\n".join(captured.output))


class 最小化Tests(unittest.TestCase):
    """最小化的窗口 `GetClientRect` 报的是个没有意义的小矩形（实测 144x20）。

    不点破的话，人会对着「宽高比 7.2000」去查模拟器的分辨率——那个方向什么都
    查不到。这与「只说『窗口不在前台』对使用者毫无帮助」是同一条。
    """

    def test_先说最小化_别再报那一串不作数的数字(self):
        文本 = _报(matched_title="雷电模拟器", raw_size=(144, 20), minimized=True)

        self.assertIn("最小化", 文本)
        self.assertNotIn("client_inset", 文本)
        self.assertNotIn("宽高比 7.2000", 文本)
