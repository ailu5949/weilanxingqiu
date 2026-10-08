# -*- coding: utf-8 -*-
"""2026-10-09 从 `cache/待处理/技能卡认不出/` 的整帧存档里补的技能卡模板。

日志一直在报「强化面板有 N 张卡认不出」：死亡骑士的七张技能卡（亡灵护主、死灵战神、护盾增幅、
反弹护盾、控制痛击、高速打击、强化打击）与强袭的机体超频没有模板。69 个认不出的卡位聚成 27 簇、
对应 9 个技能；每个技能取一张当模板，其余 61 个卡位是留出——**57 个读对，剩下 4 个是狐尾爱心**。

狐尾爱心是**我自己 2.10.0 补九尾爱心时弄坏的**：两张标题只差一个字，老的狐尾爱心模板在真卡上只有
0.915，九尾爱心 0.881，领先 0.034 < 0.10 且没到 0.92，于是认不出。重裁一张之后两者拉开。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

_ROOT = Path(__file__).resolve().parents[1]
_DIR = _ROOT / "用户游戏截图" / "技能卡补充"

#: 帧 → {卡位: 期望技能}。**机体超频只有这一帧**，是取材帧本身，自比不算验证。
_帧 = {
    "20261008_032356": {0: "亡灵护主_死亡骑士", 2: "护盾增幅_死亡骑士"},
    "20261009_005445": {2: "强化打击_死亡骑士", 0: "反弹护盾_死亡骑士"},
    "20261009_024105": {0: "高速打击_死亡骑士", 1: "死灵战神_死亡骑士"},
    "20261008_023920": {2: "狐尾爱心_妲己"},
    "20261008_032334": {0: "控制痛击_死亡骑士"},
    "20261008_024723": {0: "机体超频_强袭"},
}


class 补的技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.upgrade_detector import UpgradeCardDetector

        cls.detector = UpgradeCardDetector.build()

    def test_八张新模板都在(self):
        for 技能, 英雄 in (
            ("亡灵护主", "死亡骑士"), ("死灵战神", "死亡骑士"), ("护盾增幅", "死亡骑士"),
            ("反弹护盾", "死亡骑士"), ("控制痛击", "死亡骑士"), ("高速打击", "死亡骑士"),
            ("强化打击", "死亡骑士"), ("机体超频", "强袭"),
        ):
            with self.subTest(技能=技能):
                self.assertTrue((_ROOT / "技能" / "提取卡片" / 英雄 / f"{技能}_{英雄}.png").exists())

    def test_存档整帧里的卡位全部认对(self):
        for 帧名, 卡位 in _帧.items():
            got = {
                c.card_index: f"{c.skill_name}_{c.hero_name}"
                for c in self.detector.detect(Image.open(_DIR / f"{帧名}.png").convert("RGB"))
            }
            for 位, 期望 in 卡位.items():
                with self.subTest(帧=帧名, 卡位=位):
                    self.assertEqual(got.get(位), 期望)

    def test_狐尾爱心与九尾爱心互不抢(self):
        """两张标题只差一个字。2.10.0 补九尾爱心之后老的狐尾爱心模板就认不出了。"""
        from tests.test_leishen_assets import _卡 as _雷神整帧  # 九尾爱心在这批整帧里

        got = {
            c.card_index: f"{c.skill_name}_{c.hero_name}"
            for c in self.detector.detect(
                Image.open(_ROOT / "用户游戏截图" / "雷神" / "ScreenShot_2026-10-08_174942_721.png").convert("RGB")
            )
        }
        self.assertEqual(got.get(1), "九尾爱心_妲己")
        self.assertTrue(_雷神整帧)  # 只为引用，保证这批整帧还在


if __name__ == "__main__":
    unittest.main()
