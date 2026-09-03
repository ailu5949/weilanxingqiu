# -*- coding: utf-8 -*-
"""哪吒的技能卡，外加天使的「战神化身」与雪姬的「冰箭爆炸」。

## 归属由使用者标，不是我猜的

CLAUDE.md 记着：拿卡面立绘去比 `英雄/` 的棋盘模板**实测毫无区分度**（全部
0.37~0.49，两套画风）。所以 11 个新技能的归属全部来自使用者 2026-08-31 的确认
——其中「冰火交锋」归哪吒、「冰箭爆炸」归雪姬这两条我原先猜反了一个。
猜错的后果是静默的：优先级表里写 `冰火交锋_雪姬` 永远匹配不上任何模板。

## 顺手修掉两处误认

补 `冰箭爆炸_雪姬` 之前，那两张卡被认成**近亲「冰核爆炸」**（库里另一个真实
存在的雪姬技能），分数够、领先也够，是一个「自信的错答」。这正是
「认错比认不出危险得多」的实例，也再次印证那条：**领先次高分那道闸防不防得住，
取决于库里还剩什么，不是它自己的性质**——库里缺了正确答案时，它拦不住任何东西。

## 哪些没有留出验证

样本只有一张的：万化分身、三昧真火、冰火交锋、巨灵乾坤、冰箭爆炸。
**自比 1.000 什么也证明不了**，这五个目前只是「建得出模板」，不是「验证过」。
碰到第二张含它们的选卡截图就能补上。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.upgrade_detector import UpgradeCardDetector

_ROOT = Path(__file__).resolve().parents[1]
_素材 = _ROOT / "用户游戏截图" / "哪吒" / "哪吒技能"
_参考 = (598, 1116)

#: 使用者确认过的归属。
_归属 = {
    "万化分身": "哪吒", "乾坤万身": "哪吒", "混天绫": "哪吒", "风火轮": "哪吒",
    "三昧真火": "哪吒", "二度分化": "哪吒", "神力倍增": "哪吒", "巨灵乾坤": "哪吒",
    "冰火交锋": "哪吒",
    "战神化身": "天使",
    "冰箭爆炸": "雪姬",
}

#: 技能 → ((截图, 卡位, 取材还是留出), ...)
_样本 = {
    "万化分身": (
        ("ScreenShot_2026-08-31_082651_899.png", 1, "取材"),
    ),
    "乾坤万身": (
        ("ScreenShot_2026-08-31_083245_077.png", 0, "取材"),
        ("ScreenShot_2026-08-31_112419_747.png", 2, "留出"),
    ),
    "混天绫": (
        ("ScreenShot_2026-08-31_083245_077.png", 1, "取材"),
        ("ScreenShot_2026-08-31_083700_357.png", 2, "留出"),
        ("ScreenShot_2026-08-31_112201_279.png", 2, "留出"),
        ("ScreenShot_2026-08-31_120101_412.png", 0, "留出"),
        ("ScreenShot_2026-08-31_121118_896.png", 1, "留出"),
    ),
    "战神化身": (
        ("ScreenShot_2026-08-31_083245_077.png", 2, "取材"),
        ("ScreenShot_2026-08-31_120538_552.png", 2, "留出"),
        ("天使技能-3号右侧战神化身.png", 2, "留出"),
    ),
    "风火轮": (
        ("ScreenShot_2026-08-31_083612_888.png", 1, "取材"),
        ("ScreenShot_2026-08-31_112409_922.png", 0, "留出"),
        ("ScreenShot_2026-08-31_120334_371.png", 0, "留出"),
        ("ScreenShot_2026-08-31_120538_552.png", 0, "留出"),
        ("ScreenShot_2026-08-31_120910_307.png", 0, "留出"),
    ),
    "神力倍增": (
        ("ScreenShot_2026-08-31_083700_357.png", 1, "取材"),
        ("ScreenShot_2026-08-31_120910_307.png", 2, "留出"),
    ),
    "三昧真火": (
        ("ScreenShot_2026-08-31_120313_033.png", 2, "取材"),
    ),
    "二度分化": (
        ("ScreenShot_2026-08-31_120334_371.png", 2, "取材"),
        ("ScreenShot_2026-08-31_121159_132.png", 0, "留出"),
    ),
    "冰火交锋": (
        ("ScreenShot_2026-08-31_120538_552.png", 1, "取材"),
    ),
    "巨灵乾坤": (
        ("ScreenShot_2026-08-31_121159_132.png", 2, "取材"),
    ),
    "冰箭爆炸": (
        ("天使技能-3号右侧战神化身.png", 1, "取材"),
    ),
}


def _帧(name: str) -> Image.Image:
    return Image.open(_素材 / name).convert("RGB").resize(_参考, Image.LANCZOS)


class 新技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_十一个技能都有模板(self):
        有 = {(t.skill_name, t.hero_name) for t in self.detector._templates}
        for 技能, 英雄 in _归属.items():
            with self.subTest(技能=技能):
                self.assertIn((技能, 英雄), 有)

    def test_每一张样本都认对(self):
        for 技能, 项 in _样本.items():
            for 截图, 卡位, _记 in 项:
                with self.subTest(技能=技能, 截图=截图, 卡位=卡位):
                    命中 = [c for c in self.detector.detect(_帧(截图)) if c.card_index == 卡位]
                    self.assertTrue(命中, f"{技能} 认不出")
                    self.assertEqual(技能, 命中[0].skill_name)
                    self.assertEqual(_归属[技能], 命中[0].hero_name)

    def test_留出集才是证据(self):
        """取材帧自比 1.000 什么也证明不了。"""
        留出 = [(t, s, k) for t, 项 in _样本.items() for s, k, 记 in 项 if 记 == "留出"]
        self.assertGreaterEqual(len(留出), 10, "留出集太小，这条就没有意义了")
        for 技能, 截图, 卡位 in 留出:
            with self.subTest(技能=技能, 截图=截图):
                命中 = [c for c in self.detector.detect(_帧(截图)) if c.card_index == 卡位]
                self.assertTrue(命中)
                self.assertEqual(技能, 命中[0].skill_name)

    def test_冰箭爆炸不再被认成冰核爆炸(self):
        """补模板之前这两张是「自信的错答」——近亲把它们吃掉了。"""
        for 截图, 卡位 in (("天使技能-3号右侧战神化身.png", 1),):
            with self.subTest(截图=截图):
                命中 = [c for c in self.detector.detect(_帧(截图)) if c.card_index == 卡位]
                self.assertTrue(命中)
                self.assertEqual("冰箭爆炸", 命中[0].skill_name)

    def test_哪吒的技能进了公共库(self):
        from wechat_helper.game_catalog import hero_skills

        有 = set(hero_skills().get("哪吒") or ())
        for 技能, 英雄 in _归属.items():
            if 英雄 != "哪吒":
                continue
            with self.subTest(技能=技能):
                self.assertIn(f"{技能}_哪吒", 有)


if __name__ == "__main__":
    unittest.main()
