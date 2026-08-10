# -*- coding: utf-8 -*-
"""读「战斗邀请」弹框里每一条的层数。

## 为什么要单独做一套字模

邀请弹框里的层数是**第三套数字**——浅底棕字、更粗更圆。现成的两套都认不出它：
拿战斗页那套（深底白字）去比，「1」最像「7」0.345（次高「1」0.326，几乎并列）、
「3」最像「9」**−0.048**；难度弹框那 25 层的字模又是整块层名、且是另一种字形。

## 为什么按数字切，不按整块层名做模板

难度弹框那边给 25 层每层做了一整块层名模板，因为那 25 层是**同一个列表滚出来
的**，拍六张就全了。邀请弹框只显示**别人恰好邀请你去的那些层**，滚不出别的——
攒了两天也只碰到 9 种。按数字切的话，10 个字模就能拼出全部 25 层。

## 结构是规整的，宽窄就分得开

实测 16 张素材、共 19 行，连通块的形态只有三种：

    宽窄宽    第N层        宽度 [17, 9~11, 17]
    宽窄窄宽  第NN层       宽度 [17, 9~11, 9~11, 17]
    宽宽窄宽  彩虹N层      宽度 [17, 17, 9, 17]

汉字恒 17 宽、数字 9~11 宽，中间空着一大截。**所以「彩虹」不需要模板**——数一下
前面有几个宽块就知道是哪种前缀，比给「彩虹」做模板少一样会坏的东西。

## 掩码的门槛必须放宽到 200

默认的 `dark_digit_mask` 是 `value < 150`，而这行字的 value 中位是 159：150 会把
「彩」切成三块、把笔画切断。200 之后 16 张全部切成上面那三种形态之一。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.invite_layer_reader import (
    DEFAULT_SHOT_ROOT,
    MISSING_DIGITS,
    InviteLayerReader,
)

#: 留出集：**没有参与裁字模**的那几行。取材图上的分数全是自比，自比什么也
#: 证明不了——星级模板那次的教训一字不差。
_HELD_OUT = (
    ("20260808_013427_战斗邀请.png", 0, "彩虹1层"),
    ("20260808_033332_战斗邀请.png", 0, "第11层"),
    ("20260809_122433_战斗邀请.png", 0, "第7层"),
    ("20260809_122433_战斗邀请.png", 1, "彩虹1层"),
    ("20260809_165816_战斗邀请.png", 0, "第10层"),
    ("20260809_165816_战斗邀请.png", 1, "第8层"),
)


def _frame(name: str) -> Image.Image:
    with Image.open(Path(DEFAULT_SHOT_ROOT) / name) as image:
        return image.convert("RGB")


class 留出集Tests(unittest.TestCase):
    """这一组才是这套字模成不成立的证据。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.reader = InviteLayerReader.build()

    def test_没参与裁字模的行也读得对(self):
        for name, row, expected in _HELD_OUT:
            with self.subTest(截图=name, 行=row):
                self.assertEqual(self.reader.read_row(_frame(name), row), expected)

    def test_两种前缀都覆盖到了(self):
        """只验普通层的话，「彩虹」那一支等于没测。"""
        layers = {layer for *_rest, layer in _HELD_OUT}

        self.assertTrue(any(layer.startswith("彩虹") for layer in layers))
        self.assertTrue(any(layer.startswith("第") for layer in layers))

    def test_一位数与两位数都覆盖到了(self):
        """两位数那一支曾经在难度弹框上翻过车（窄框把「10」裁成「1」）。"""
        layers = {layer for *_rest, layer in _HELD_OUT}

        self.assertIn("第10层", layers)
        self.assertIn("第11层", layers)


class 取材Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reader = InviteLayerReader.build()

    def test_取材那几行当然也读得对(self):
        """自比过不了的话，说明切分与标注根本对不上——那是取材写错了。"""
        for name, row, expected in InviteLayerReader.SAMPLES:
            with self.subTest(截图=name, 行=row):
                self.assertEqual(self.reader.read_row(_frame(name), row), expected)

    def test_空行读出来是空(self):
        """一屏最多三条，只有一条时另外两行是纯背景——**必须读成 None**。

        读出一个确定的错层名，比读不出来危险得多（难度层那次的原话）。
        """
        reader = self.reader

        self.assertIsNone(reader.read_row(_frame("20260808_013427_战斗邀请.png"), 1))
        self.assertIsNone(reader.read_row(_frame("20260808_013427_战斗邀请.png"), 2))

    def test_整屏一次读完(self):
        frame = _frame("20260809_165201_战斗邀请.png")

        self.assertEqual(self.reader.read_layers(frame), ("第9层", "第10层"))

    def test_只有一条时只回一条(self):
        frame = _frame("20260808_013427_战斗邀请.png")

        self.assertEqual(self.reader.read_layers(frame), ("彩虹1层",))


class 缺字模Tests(unittest.TestCase):
    """**4 与 6 还没攒到。** 与「配了没有卡片模板的技能」是同一类静默失效：
    程序照跑、日志安静，只是那几层永远接不上。所以它必须能被问出来、并且
    在 `--check` 与界面上被点名。
    """

    def test_缺的数字说得出来(self):
        self.assertEqual(MISSING_DIGITS, ("4", "6"))

    def test_缺的层数得出来(self):
        from wechat_helper.invite_layer_reader import layers_without_glyphs

        gaps = layers_without_glyphs(["第4层", "第12层", "彩虹6层", "彩虹1层"])

        self.assertEqual(gaps, ("第4层", "彩虹6层"))

    def test_没配的层不算缺口(self):
        from wechat_helper.invite_layer_reader import layers_without_glyphs

        self.assertEqual(layers_without_glyphs(["第12层", "彩虹1层"]), ())


if __name__ == "__main__":
    unittest.main()
