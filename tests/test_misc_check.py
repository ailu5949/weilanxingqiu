# -*- coding: utf-8 -*-
"""`--check` 里杂项任务那一段。

三件必须说出来的事，每一件都对应一种「不说就查不出来」的实机故障：

1. 跳过合作模式——不说的话，「怎么一整晚一局副本都没打」找不到原因；
2. 缺模板的特效——它永远达不成且不报错，与缺卡片模板的技能同类；
3. 材料行读不读得出——它读不出等于刹车和心跳一起失明。
"""
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout

from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings


def _报告(设置: MiscTaskSettings) -> str:
    from wechat_helper.app import report_misc_tasks   # 名字按实际实现
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        report_misc_tasks(设置)
    return buffer.getvalue()


class 报告Tests(unittest.TestCase):
    def test_开着时说清会跳过合作模式(self):
        文本 = _报告(MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("项链",), targets=("银币装",), match_all=False),
        ))
        self.assertIn("跳过合作模式", 文本)

    def test_关着时不说跳过(self):
        self.assertNotIn("跳过合作模式", _报告(MiscTaskSettings()))

    def test_缺模板的特效被点名(self):
        文本 = _报告(MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("项链",), targets=("图腾装",), match_all=False),
        ))
        self.assertIn("图腾装", 文本)
        self.assertIn("模板", 文本)

    def test_有模板的不被点名为缺(self):
        文本 = _报告(MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("项链",), targets=("银币装",), match_all=False),
        ))
        self.assertNotIn("银币装：缺", 文本)

    def test_把洗炼位置与目标都印出来(self):
        # 「报的与配的一致」——期望值从入参推导，不写死字面量。
        设置 = TotemReforgeSettings(
            enabled=True, slots=("戒指", "靴子"), targets=("银币装", "三条属性"),
            match_all=True)
        文本 = _报告(MiscTaskSettings(enabled=True, reforge=设置))
        for 名 in 设置.slots + 设置.targets:
            with self.subTest(名=名):
                self.assertIn(名, 文本)
        self.assertIn("同时满足", 文本)
