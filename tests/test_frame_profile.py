# -*- coding: utf-8 -*-
"""画面规格：「小程序窗口」（默认）与「9:16 应用窗口」（使用者 2026-10-04）。

**9:16 画面 = 小程序画面去掉最上面那条微信标题栏，其余排版一模一样**（实测：把小程序
截图按宽度放大 1.209 倍，在 9:16 截图里逐条找，十几条的上下偏移都稳定在 -61~-65，正好
是那条标题栏的高度）。所以 9:16 不需要另一套模板：裁掉那个软件自己的壳（顶栏 + 右侧
工具栏），按宽度对齐、在上方补一条白边补回标准比例，现有识别原样可用；点击时 y 减掉那条
补边再落到屏幕上。

样本在 `用户游戏截图/9比16/`（使用者那台电脑上的实机截图，是整窗截图，带 1 像素窗口边框）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import frame_profile as fp

_样本 = Path("用户游戏截图/9比16")

#: 文件 → 换算后应认成的页面。「个人闯关」不在助手的范围里，必须认不出来。
_期望 = {
    "首页.png": "HOME",
    "挂机奖励.png": "IDLE_REWARD",
    "模式选择_竞技场.png": "MODE_SELECT_ARENA",
    "竞技场.png": "ARENA",
    "矿区.png": "MINE_HOME",
    "模式选择_合作模式.png": "MODE_SELECT_COOP",
    "合作模式待机.png": "COOP_IDLE",
    "组队大厅_等待队友.png": "TEAM_LOBBY_EMPTY",
    "战斗_无工具栏_1.png": "BATTLE",
    "战斗_无工具栏_2.png": "BATTLE",
    "强化选卡_无工具栏.png": "UPGRADE_SELECTION",
    "个人闯关_不在支持范围.png": "UNKNOWN",
}


class 补边Tests(unittest.TestCase):
    def test_九比十六补到标准比例(self):
        self.assertEqual(60, fp.top_pad(723, 1289))

    def test_标准比例不补(self):
        self.assertEqual(0, fp.top_pad(598, 1116))

    def test_比标准还瘦长时不补负数(self):
        self.assertEqual(0, fp.top_pad(500, 1116))

    def test_补出来的图_上面是白边_下面是原图(self):
        原 = Image.new("RGB", (100, 170), (10, 20, 30))
        补 = fp.pad_top(原, 16)
        self.assertEqual((100, 186), 补.size)
        self.assertEqual((255, 255, 255), 补.getpixel((50, 5)))
        self.assertEqual((10, 20, 30), 补.getpixel((50, 100)))

    def test_不补时原样返回(self):
        原 = Image.new("RGB", (10, 10))
        self.assertIs(原, fp.pad_top(原, 0))


class 点击换算Tests(unittest.TestCase):
    def test_虚拟画面上的点减掉补边落到游戏区(self):
        self.assertEqual((100, 440), fp.to_game_point(100, 500, pad=60))

    def test_点在补出来的白边里就不点(self):
        """那块是凭空补的，屏幕上对应的是那个软件自己的顶栏甚至桌面。"""
        self.assertIsNone(fp.to_game_point(100, 30, pad=60))

    def test_不补时原样(self):
        self.assertEqual((5, 6), fp.to_game_point(5, 6, pad=0))


class 量壳Tests(unittest.TestCase):
    def test_首页量出顶栏与右侧工具栏(self):
        左, 上, 右, 下 = fp.measure_app_shell(Image.open(_样本 / "首页.png").convert("RGB"))
        self.assertLessEqual(左, 2)
        self.assertTrue(39 <= 上 <= 41, 上)
        self.assertTrue(44 <= 右 <= 47, 右)
        self.assertLessEqual(下, 2)

    def test_没有工具栏时右边不裁(self):
        左, 上, 右, 下 = fp.measure_app_shell(Image.open(_样本 / "战斗_无工具栏_1.png").convert("RGB"))
        self.assertTrue(39 <= 上 <= 41, 上)
        self.assertLessEqual(右, 2)

    def test_选错规格也认得出(self):
        """小程序画面顶上那条白色标题栏也是一整条纯色，会被当成壳裁掉——但随后又补回
        一条白边，几乎等于原图。所以人在小程序窗口里误选了 9:16，也不会因此坏掉。"""
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))
        帧 = Image.open("用户游戏截图/windows图10_游戏主页面.png").convert("RGB")
        self.assertEqual("HOME", 分类器.classify(fp.normalize_916(帧).resize((598, 1116))).state)

    def test_量不出顶栏就不算这种窗口(self):
        self.assertIsNone(fp.measure_app_shell(Image.new("RGB", (400, 700), (30, 30, 30))))


class 整条换算后认得出Tests(unittest.TestCase):
    """量壳 → 裁掉 → 补边，交给**现有**的页面识别，一个模板都不改。"""

    @classmethod
    def setUpClass(cls):
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def test_每一页都认成对的(self):
        for 文件, 期望 in _期望.items():
            with self.subTest(文件=文件):
                帧 = fp.normalize_916(Image.open(_样本 / 文件).convert("RGB"))
                # 换算出来的是标准比例（差一个像素以内）——之后 runner 照常缩到 598x1116。
                宽, 高 = 帧.size
                self.assertLessEqual(abs(高 - round(宽 * 1116 / 598)), 1)
                self.assertEqual(期望, self.分类器.classify(帧.resize((598, 1116))).state)


if __name__ == "__main__":
    unittest.main()


class 顺手修掉的小程序漏认Tests(unittest.TestCase):
    """为 9:16 收窄锚点时顺带修掉的：这些在小程序窗口里本来就认不出（锚点框进了随层数
    变的背景、随号变的数字），而「队友已进来」那一页绝不能因此被认成空大厅。"""

    @classmethod
    def setUpClass(cls):
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def _认(self, 路径):
        return self.分类器.classify(Image.open("用户游戏截图/" + 路径).convert("RGB")).state

    def test_空的组队大厅_换了层数背景也认得出(self):
        for 路径 in ("等待邀请界面.png", "组队当队长邀请公会或者指定好友/01队长等待窗口.png",
                     "组队当队长邀请公会或者指定好友/05关闭邀请窗等队友加入.png"):
            with self.subTest(路径=路径):
                self.assertEqual("TEAM_LOBBY_EMPTY", self._认(路径))

    def test_队友已进来的那一页不许认成空大厅(self):
        """「队长」牌子和「挑战」按钮有队友时也在，只有「邀请」卡片能区分——所以三个全中。"""
        self.assertNotEqual(
            "TEAM_LOBBY_EMPTY",
            self._认("组队当队长邀请公会或者指定好友/07彩虹关-已经匹配到队友，队友还未准备.png"),
        )

    def test_竞技场上的恭喜获得两种判法都算对(self):
        """两者同帧同时成立，靠的是两种结果都安全（CLAUDE.md），不靠分类器分胜负。"""
        self.assertIn(self._认("竞技场/03点击获取后提示成功.png"), {"ARENA", "MINE_PURCHASE_REWARD"})
