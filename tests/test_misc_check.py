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


# 图腾洗炼已停用（`config.TOTEM_REFORGE_RETIRED`，2026-10-03）。这一组测的是
# **洗炼机制本身**——它没删、哪天要恢复只翻那个常量——所以整个模块临时拨回 False。
# 「停用后一律按关」由 `tests/test_reforge_retired.py` 钉着。
_停用补丁 = []


def setUpModule() -> None:
    from unittest import mock

    for 目标 in ("wechat_helper.config.TOTEM_REFORGE_RETIRED",):
        补丁 = mock.patch(目标, False)
        补丁.start()
        _停用补丁.append(补丁)


def tearDownModule() -> None:
    while _停用补丁:
        _停用补丁.pop().stop()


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

    def test_开了外层关了洗炼时不说合作模式已让路(self):
        """`active = enabled and reforge.enabled`，engine_router 用的也是它。

        `enabled=True, reforge.enabled=False` 时 `active` 为 False，
        `_misc_only` 为 False，`_coop_running` 完全不受影响——合作模式照常跑。
        这条曾经打印「合作模式已让路、洗炼又没事做」，两句话都是假的：
        使用者会以为副本不打了，实际照打。
        """
        文本 = _报告(MiscTaskSettings(enabled=True, reforge=TotemReforgeSettings()))
        self.assertNotIn("跳过合作模式", 文本)
        self.assertNotIn("已让路", 文本)
        self.assertIn("配置未生效", 文本)
        self.assertIn("不影响合作模式", 文本)

    def test_材料行成功路径与失败路径引用同一个常量(self):
        """路径只能有一份权威，字面量副本会漂移。"""
        from wechat_helper import app

        文本 = _报告(MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("项链",), targets=("银币装",), match_all=False),
        ))
        self.assertIn(str(app._MISC_MATERIAL_SAMPLE), 文本)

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
