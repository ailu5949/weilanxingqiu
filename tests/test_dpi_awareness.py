# -*- coding: utf-8 -*-
"""进程 DPI 感知声明。

背景（实机实测）：用户显示器缩放 125%，用截图软件抓到的窗口是真实物理像素
（~602×1125），而 Python 进程默认 DPI 不感知，`GetClientRect` + `ImageGrab`
只看到 **482×900**——真实值的 1/1.25。不只是尺寸小 20%，画面细节本身也被
降采样压掉了一部分，导致按真实分辨率裁取的锚点模板比搜索区还大，匹配直接
失败，表现为「页面状态 UNKNOWN、置信度 0.000」。

这个失效方式很隐蔽：程序不报错、日志只说认不出页面，很容易被误当成模板不好
或阈值太严去调，而根因在完全不同的地方。因此本模块的返回值必须能区分
「已声明」与「声明失败」，让调用方在后者时明确告警。
"""
from __future__ import annotations

import unittest

from wechat_helper.window import enable_dpi_awareness

_KNOWN_LEVELS = ("per_monitor_v2", "per_monitor", "system", "unaware")


class DpiAwarenessTests(unittest.TestCase):
    def test_returns_a_known_level(self):
        self.assertIn(enable_dpi_awareness(), _KNOWN_LEVELS)

    def test_is_safe_to_call_more_than_once(self):
        """DPI 感知级别一旦设定就不能再改，重复调用会被系统拒绝。

        那不是错误——只说明已经设过了。绝不能因此抛异常把程序打断。
        """
        first = enable_dpi_awareness()
        second = enable_dpi_awareness()

        self.assertIn(first, _KNOWN_LEVELS)
        self.assertIn(second, _KNOWN_LEVELS)

    def test_reports_awareness_on_this_machine(self):
        """本项目只面向 Windows；这里若报 unaware，说明三级回退全部失效。"""
        self.assertNotEqual(
            enable_dpi_awareness(),
            "unaware",
            msg="无法声明 DPI 感知——截图会被降采样，所有识别都不可信",
        )


if __name__ == "__main__":
    unittest.main()
