# -*- coding: utf-8 -*-
"""矿鼠之家的页面签名，全部拿实机截图跑。

锚点选取避开了两样东西：

- **顶栏那句「Lv.21 互助大厅」**。等级数字变宽会把后面的字整体推走，拿它当锚点等于
  埋一个「升到 100 级就失效」的雷。改用底栏的「好友」「日志」与左下的返回箭头——
  位置固定、图案不变。
- **矿坑里的一切**（矿鼠、矿石、倒计时）。那些正是每一帧都在变的东西。

弹框的锚点则取弹框自身（标题、红叉、那颗大按钮）：弹框一开，底下整页会被压暗，
`MINE_HOME` 的三个锚点分数一起掉下去，而弹框锚点是亮的，两者不会打架。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图" / "矿鼠之家"

#: 矿区主页面：底部那颗按钮的三种情形（收矿 / 雇佣 / 根本没有）都算。
_MINE_HOME_SHOTS = (
    "有没有收的矿，需要一键收矿.png",
    "有没有采的矿.png",
    "有闲置没有开采的矿，需要一键雇佣.png",
    "有空闲坑位没有采矿的页面，下面一键雇佣可快速采集.png",
    "ScreenShot_2026-07-29_021324_358.png",
)

#: 雇佣弹框：三种罗盘存量都不同，弹框本身一样。
_HIRE_DIALOG_SHOTS = (
    "ScreenShot_2026-07-29_021217_704.png",
    "一键雇佣，有黄金罗盘没有彩虹探测仪.png",
    "一键雇佣，有彩虹探测仪.png",
)

#: 主城：矿鼠之家图标上的气泡有三种，但页面还是同一个 `MAIN_CITY`。
_MAIN_CITY_SHOTS = (
    "矿未采集完.png",
    "有矿已经采集完了.png",
    "有矿空着没采（样式1）.png",
    "有矿空着没采（样式2）.png",
    "有矿空着没采（样式2-1）.png",
    "有矿空着没采（样式2-2）.png",
    "ScreenShot_2026-07-29_021140_445.png",
)


class MinePageSignatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """建一次分类器供全部用例共用——它要裁一遍全部锚点，约一秒。"""
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def _state(self, name: str) -> str:
        with Image.open(_SHOTS / name) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_矿区主页面被认成MINE_HOME(self):
        for name in _MINE_HOME_SHOTS:
            with self.subTest(截图=name):
                self.assertEqual(self._state(name), "MINE_HOME")

    def test_雇佣弹框被认成MINE_HIRE_DIALOG(self):
        for name in _HIRE_DIALOG_SHOTS:
            with self.subTest(截图=name):
                self.assertEqual(self._state(name), "MINE_HIRE_DIALOG")

    def test_主城仍然是主城(self):
        """新增两个状态不能把既有的主城识别挤掉。"""
        for name in _MAIN_CITY_SHOTS:
            with self.subTest(截图=name):
                self.assertEqual(self._state(name), "MAIN_CITY")

    def test_弹框开着时不会被当成矿区主页面(self):
        """认错的后果是去点底下那颗被压暗的按钮——点在弹框外面，等于关掉它，
        然后下一帧再打开，永远循环。"""
        for name in _HIRE_DIALOG_SHOTS:
            with self.subTest(截图=name):
                self.assertNotEqual(self._state(name), "MINE_HOME")

    def test_兑换商店开着时不会被当成矿区主页面(self):
        """兑换商店属于 P2，P1 不认它；但**绝不能**把它当成矿区主页面——
        那样会去点被商店挡住的按钮。认不出（UNKNOWN）才是这一版的正确表现。"""
        state = self._state("右上角商店购买黄金罗盘，每天最多只允许购买4次.png")

        self.assertNotEqual(state, "MINE_HOME")

    def test_矿区不会被认成任何战斗页(self):
        """棋盘页与矿区页都是「上面一片格子、底下一排按钮」，是最可能撞车的一对。"""
        战斗类 = {"BATTLE", "BOSS_CHEST", "VICTORY_RESULT", "FAILURE_RESULT"}
        for name in _MINE_HOME_SHOTS:
            with self.subTest(截图=name):
                self.assertNotIn(self._state(name), 战斗类)


if __name__ == "__main__":
    unittest.main()


class 兑换商店两页Tests(unittest.TestCase):
    """兑换黄金罗盘那条支线的两个页面。

    两页都是**弹框**，盖在矿区页之上。`MINE_HOME` 要求三个锚点全中、其中「井道
    横梁」正好落在弹框会盖住的位置，所以它们不会被误判成矿区主页面——那一条
    在弹框刚加进来时就该验一遍，认错的后果是去点被弹框挡住的按钮。
    """

    _SHOP = "右上角商店购买黄金罗盘，每天最多只允许购买4次.png"
    _BUY = "商店点击道具购买页，如图95-99则表示已经购买4次当日不再购买.png"

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.signatures = signatures
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures)
        )

    def _state(self, name: str) -> str:
        with Image.open(_SHOTS / name) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_兑换商店认得出(self):
        self.assertEqual(self._state(self._SHOP), "MINE_EXCHANGE_SHOP")

    def test_道具购买弹框认得出(self):
        self.assertEqual(self._state(self._BUY), "MINE_ITEM_PURCHASE")

    def test_两页互不误判(self):
        self.assertNotEqual(self._state(self._SHOP), "MINE_ITEM_PURCHASE")
        self.assertNotEqual(self._state(self._BUY), "MINE_EXCHANGE_SHOP")

    def test_都不会被判成矿区主页面(self):
        """认错的后果是去点被弹框挡住的按钮——那一下会落在弹框外面把它关掉。"""
        for name in (self._SHOP, self._BUY):
            with self.subTest(截图=name):
                self.assertNotEqual(self._state(name), "MINE_HOME")

    def test_矿区与雇佣弹框不会被判成商店(self):
        for name in _MINE_HOME_SHOTS + _HIRE_DIALOG_SHOTS:
            with self.subTest(截图=name):
                self.assertNotIn(
                    self._state(name), {"MINE_EXCHANGE_SHOP", "MINE_ITEM_PURCHASE"}
                )
