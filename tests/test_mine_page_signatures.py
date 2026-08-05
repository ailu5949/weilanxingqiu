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


class 买成功之后那个恭喜获得弹框Tests(unittest.TestCase):
    """买完罗盘会弹一个「恭喜获得」，底下写着「点击空白处关闭」。

    它整个不在签名表里，于是实机上买完就是 UNKNOWN，宽限时间一到直接暂停。
    这个弹框停留约 2.5~3 秒，而未知页面的宽限也是这个量级——实测第 2 个买完
    时它**刚好**在超时前自己消失了（02:50:40.9 → 02:50:43.4），第 3 个就没
    躲过去。**「有时能过」比「一定过不去」更难查**，所以必须认它。

    两张取材是同一个弹框的两次购买（钻石数 1497 / 1529），一张进模板、另一张
    是留出集。三个锚点在留出帧上 0.997~1.000，在别的页面 ≤0.37。
    """

    _REWARD = "购买成功.png"
    #: 留出集：程序自己存下来的现场画面，598×1116（另一张是 561×1040）。
    _REWARD_HELD_OUT = (
        Path(__file__).resolve().parents[1]
        / "用户游戏截图"
        / "矿鼠之家"
        / "购买成功_留出.png"
    )

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures)
        )

    def _state_of(self, path: Path) -> str:
        with Image.open(path) as image:
            return self.classifier.classify(image.convert("RGB")).state

    #: 一键收矿之后弹的是**同一个框**，只是里面的道具换成了晶体。
    _COLLECT_REWARD = "一键收矿完卡在这里.png"

    def test_换个道具也认得出_而且置信度不掉(self):
        """**锚点不许随框里的道具变化。**

        原先第三个锚点取的就是那格道具图标（取材时是黄金罗盘），收矿弹出来的是
        晶体，那一格只有 0.66，把三个锚点的均分从 0.96 拖到 0.855。命中数够（2/3）
        所以状态还是认得出，但**置信度是要拿去过阈值的**——它离阈值越近，就越靠
        运气。换成弹框自己的下沿之后三个锚点都与道具无关。

        使用者要的正是这个：「后面你应该加一些这样的容错手段，不要我每次都告诉你
        要点下面空白处关闭」。认的是这一类框，不是某一次的奖励。
        """
        signatures = load_page_signatures()
        matcher = build_anchor_matcher(signatures)
        with Image.open(_SHOTS / self._COLLECT_REWARD) as image:
            frame = image.convert("RGB")

        self.assertEqual(self.classifier.classify(frame).state, "MINE_PURCHASE_REWARD")
        # 逐个锚点断言，而不是只看均分：均分被别的锚点抬着，能盖住「有一个锚点
        # 其实是在认那件道具」这件事——而它正是置信度掉下去的原因。
        for anchor in signatures["MINE_PURCHASE_REWARD"].anchors:
            with self.subTest(anchor.name):
                detection = matcher.match_tolerant(
                    frame,
                    f"MINE_PURCHASE_REWARD::{anchor.name}",
                    anchor.region,
                    threshold=0.0,
                    padding=0.02,
                )

                self.assertIsNotNone(detection)
                self.assertGreater(detection.score, 0.85, "这个锚点在认道具，不是在认框")

    def test_两张都认得出(self):
        for path in (_SHOTS / self._REWARD, self._REWARD_HELD_OUT):
            with self.subTest(截图=path.name):
                self.assertEqual(self._state_of(path), "MINE_PURCHASE_REWARD")

    def test_不会被判成底下那几页(self):
        """认错的后果是去点被弹框盖住的东西——买到手的那一下再来一次。"""
        for path in (_SHOTS / self._REWARD, self._REWARD_HELD_OUT):
            with self.subTest(截图=path.name):
                self.assertNotIn(
                    self._state_of(path),
                    {"MINE_HOME", "MINE_EXCHANGE_SHOP", "MINE_ITEM_PURCHASE"},
                )

    def test_别的页面不会被判成它(self):
        商店两页 = (兑换商店两页Tests._SHOP, 兑换商店两页Tests._BUY)
        for name in _MINE_HOME_SHOTS + _HIRE_DIALOG_SHOTS + 商店两页:
            with self.subTest(截图=name):
                self.assertNotEqual(self._state_of(_SHOTS / name), "MINE_PURCHASE_REWARD")
