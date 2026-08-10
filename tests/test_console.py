# -*- coding: utf-8 -*-
"""控制台输出必须走 UTF-8，否则简中 Windows 上一个「⚠」就把程序打断。

## 这是个一直都在的 bug，打包只是让它躲不掉

`python -m wechat_helper --check` 在简中 Windows 的默认控制台（GBK / cp936）上
**跑不完**：报告里有个 `⚠`，`print` 直接抛 `UnicodeEncodeError` 并以退出码 1
结束。平时加 `-X utf8` 跑就撞不上，所以一直没发现——而打包版没有那个开关，
朋友双击就是这个下场，而且崩在最后一行、前面的检查结果全都正常打印过了，
看着像「检查完了但又报错」，极难联想到编码。

**整个项目的输出都是中文**（CLAUDE.md 明写），所以这不是边角情况：任何一个
GBK 装不下的字符都会炸，`⚠` 只是恰好排在最前面的那个。

## 三条实现要求

1. **`errors="replace"`**：万一还有别的字符装不下，输出一个问号也比中断整个
   程序好——这是**报告**，不是数据。
2. **流可能是 `None`**：打包成 windowed（`console=False`）之后
   `sys.stdout` / `sys.stderr` 就是 `None`，直接 `.reconfigure` 会抛
   `AttributeError`，而那时连报错都看不见。
3. **绝不抛异常**：它跑在所有入口的第一行，为它崩掉整个程序毫无道理。
"""
from __future__ import annotations

import io
import sys
import unittest
from unittest import mock

from wechat_helper.console import use_utf8_output


class 把输出改成UTF8Tests(unittest.TestCase):
    def test_重新配置了标准输出(self):
        stream = io.TextIOWrapper(io.BytesIO(), encoding="gbk")

        with mock.patch.object(sys, "stdout", stream):
            use_utf8_output()

            self.assertEqual(stream.encoding.lower(), "utf-8")

    def test_装不下的字符换成问号而不是中断(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="gbk")

        with mock.patch.object(sys, "stdout", stream):
            use_utf8_output()
            print("⚠ 警告", file=sys.stdout)
            sys.stdout.flush()

        self.assertIn("警告", raw.getvalue().decode("utf-8", errors="replace"))


class 绝不因为它自己崩掉Tests(unittest.TestCase):
    def test_流是None时安静返回(self):
        """windowed 模式（`console=False`）下 stdout/stderr 就是 None。"""
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            use_utf8_output()  # 不抛异常即通过

    def test_流不支持重新配置时安静返回(self):
        class _老式流:
            encoding = "gbk"

        with mock.patch.object(sys, "stdout", _老式流()):
            use_utf8_output()

    def test_重新配置失败时安静返回(self):
        class _会拒绝的流:
            encoding = "gbk"

            def reconfigure(self, **kwargs):
                raise ValueError("这个流不让改")

        with mock.patch.object(sys, "stdout", _会拒绝的流()):
            use_utf8_output()


if __name__ == "__main__":
    unittest.main()
