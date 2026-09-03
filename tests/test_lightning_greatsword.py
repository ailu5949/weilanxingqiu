# -*- coding: utf-8 -*-
"""剑仙新技能「闪电巨剑」的卡片模板：取材来自**手机截图**，验证来自实机留档。

## 为什么这一张特殊：源图是手机截图，不是客户端截图

既有的剑仙、哪吒模板全部裁自 561x1040 / 598x1116 的 Windows 客户端截图，与实机
参考尺度只差百分之几，等比缩一下就完事。这一张的源图是 `用户游戏截图/剑仙/
闪电巨剑.jpg`，**1080x2348 的手机截图**，宽高比 0.460 而客户端是 0.536——整帧
按参考尺度拉伸会把卡片压扁，`detect()` 在拉伸后的整帧上一张卡都认不出（实测
返回空列表），所以**不能照哪吒那批的办法把整帧 resize 过去**。

改用的办法是**按卡片自己的几何等比缩**：蓝色标题条与米色卡身这两条边界在两种
截图里都量得出来，拿它们当尺子，缩放系数是 1.80。这与「4 星海王那张裁图靠台座
下沿量尺度」是同一条——**锚点要挑两边都有、且没被内容挡住的那一块**。

## 三道验证，第二道才是真的

1. **同图另外两格**（圣灵庇护_天使、冰核增幅_雪姬）用**同一套裁剪流程**裁出来，
   拿既有模板去比是 0.996——这证明的是「手机截图这条路本身成立」，不是这张卡。
2. **两张实机留档帧**（`cache/待处理/技能卡认不出/` 2026-09-01 02:24 与 02:43，
   已搬进 `用户游戏截图/剑仙/闪电巨剑留出/`，`cache/` 不进版本库）左格正是这张
   卡，而且**没有参与取材**——它们此前认不出，补上模板之后认得出。这才是留出
   验证。**自比 1.000 什么也证明不了**，星级模板、好友名字截图都在这上面栽过。
3. 同两帧的另外两格必须**逐字不变**（留档 txt 里记着当时认得出的是谁）：新模板
   多一个近亲进库，不能把别人的领先幅度压没。

## 近亲

剑仙已有「闪电剑术」「闪电分化」「闪电强化」，四个技能前两字全同。实测新卡在
留档帧上领先次高分 0.11，另外靠 `DEFAULT_HIGH_CONFIDENCE`（0.92）那条并列出口
兜底——那条闸本来就是为这种近亲扎堆设的。
"""
from __future__ import annotations

import unittest

import cv2
import numpy as np
from PIL import Image

from wechat_helper.game_catalog import hero_skills
from wechat_helper.upgrade_detector import (
    SEARCH_BOTTOM,
    UpgradeCardDetector,
    _title_strip,
    _to_gray,
)

新卡 = ("闪电巨剑", "剑仙")

_手机截图 = "用户游戏截图/剑仙/闪电巨剑.jpg"

#: 手机截图里三张卡的裁剪框（浮点，PIL 的 `resize(box=...)` 直接吃）。
#:
#: 由两组地标反推：蓝色标题条的左右边（本图 x 33/379/724 起，宽 323）对齐模板里的
#: 第 6~184 列，米色卡身的上下边（本图 y 803~1375）对齐模板里的第 39~357 行。
#: 缩放系数因此是 1.80，裁完统一缩到 188x365——与既有模板同尺度，`_match` 里
#: 「模板比搜索区大就静默跳过」那一条才不会咬。
_手机卡框 = {
    0: (22.2, 732.9, 361.4, 1388.6),
    1: (368.2, 732.9, 706.4, 1388.6),
    2: (713.2, 732.9, 1052.4, 1388.6),
}
#: 同图另外两格是什么——逐格看过标题条登记的，不是按印象填的。
_手机同图既有卡 = {0: ("圣灵庇护", "天使"), 1: ("冰核增幅", "雪姬")}

#: 实机留档：帧 → 三格自左至右。左格就是这张新卡，另外两格抄自留档 txt。
_留出帧 = {
    "20260901_022413.png": (新卡, ("光矢协同", "天使"), ("冰核变大", "雪姬")),
    "20260901_024317.png": (新卡, ("流星坠落", "天使"), ("爆炸翻倍", "雪姬")),
}
_留出根 = "用户游戏截图/剑仙/闪电巨剑留出"


def _裁手机卡(卡位: int) -> np.ndarray:
    with Image.open(_手机截图) as 源:
        卡 = 源.convert("RGB").resize((188, 365), Image.LANCZOS, box=_手机卡框[卡位])
    return np.asarray(卡)


class 闪电巨剑模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_进了公共库(self):
        """公共库的权威就是模板目录本身，所以这一条同时是「模板补齐了没有」。"""
        # `hero_skills()` 交出的是「技能名_英雄名」这个整条目，与优先级表里写的一致。
        self.assertIn("_".join(新卡), hero_skills().get(新卡[1]) or ())

    def test_手机截图那一套裁剪流程本身成立(self):
        """同图另外两格用同一个裁剪框裁出来，必须匹配上既有模板。

        验的是**流程**不是这张卡：这两格的模板早就存在、且裁自客户端截图，
        手机源能对上它们，说明「按卡片自身几何等比缩」这条路没有引入偏差。
        """
        模板 = {}
        for t in self.detector._templates:
            键 = (t.skill_name, t.hero_name)
            模板.setdefault(键, []).append(t.image)

        for 卡位, 期望 in _手机同图既有卡.items():
            with self.subTest(卡位=卡位, 期望=期望):
                卡 = _裁手机卡(卡位)
                搜索条 = _to_gray(卡[: int(卡.shape[0] * SEARCH_BOTTOM)])
                得分 = max(
                    float(cv2.matchTemplate(搜索条, 图, cv2.TM_CCOEFF_NORMED).max())
                    for 图 in 模板[期望]
                )
                self.assertGreater(得分, 0.95, f"{期望} 只有 {得分:.4f}")

    def test_两张实机留档帧上认得出_而且没参与取材(self):
        """真正的留出验证：模板裁自手机截图，这两帧来自实机、此前认不出。"""
        for 帧名, 期望 in _留出帧.items():
            with self.subTest(帧名):
                with Image.open(f"{_留出根}/{帧名}") as 源:
                    帧 = 源.convert("RGB")
                卡 = self.detector.detect(帧)
                self.assertEqual(
                    [(c.skill_name, c.hero_name) for c in 卡], list(期望)
                )
                self.assertEqual([c.card_index for c in 卡], [0, 1, 2])

    def test_同帧另外两格不受新模板影响(self):
        """多一个近亲进库不能把别人的领先幅度压没——这两格在补模板前就认得出。

        上一条已经逐格比过，这一条单独把「没变」这件事写下来：日后有人放宽或
        收紧领先幅度门槛时，红的是这一条，指的方向就明确得多。
        """
        for 帧名, 期望 in _留出帧.items():
            with self.subTest(帧名):
                with Image.open(f"{_留出根}/{帧名}") as 源:
                    帧 = 源.convert("RGB")
                实得 = {c.card_index: (c.skill_name, c.hero_name) for c in self.detector.detect(帧)}
                self.assertEqual(实得.get(1), 期望[1])
                self.assertEqual(实得.get(2), 期望[2])

    def test_模板与既有模板同尺度(self):
        """`_match` 对「比搜索区大」的模板是静默 `continue`——尺寸错了不会报错。"""
        标题条 = [
            t.image.shape
            for t in self.detector._templates
            if (t.skill_name, t.hero_name) == 新卡
        ]
        self.assertTrue(标题条, "闪电巨剑没有模板")
        其余 = {
            t.image.shape[0]
            for t in self.detector._templates
            if (t.skill_name, t.hero_name) != 新卡
        }
        self.assertEqual({标题条[0][0]}, 其余 & {标题条[0][0]}, "标题条高度与既有模板不一致")


class 闪电巨剑取材记录Tests(unittest.TestCase):
    def test_只有一张取材_留出集是那两张实机帧(self):
        """写下来免得日后误以为它还有别的取材。

        这张卡目前只在一张手机截图上出现过；再碰到含它的**客户端**截图时，值得
        补一张裁自客户端的模板（或变体），那时这条断言要跟着改。
        """
        self.assertEqual(len(_手机卡框), 3)
        self.assertEqual(len(_留出帧), 2)
