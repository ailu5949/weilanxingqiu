# -*- coding: utf-8 -*-
"""12 月 13 日新技能卡：6 个此前库里没有的技能（白蛇 3、孙悟空 3）。

整帧在 用户游戏截图/技能卡补充1213/；取材帧自比不算准确率，只断言取材帧认对、
并且旧库里原有的卡不被新模板抢走（见 test_skill_cards_1209）。
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.upgrade_detector import UpgradeCardDetector

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图" / "技能卡补充1213"


class 技能卡1213Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = UpgradeCardDetector.build()
        cls.records = json.loads((SOURCE / "取材记录.json").read_text(encoding="utf-8"))

    def test_六个新技能在取材帧上认对(self):
        self.assertEqual(len(self.records), 6)
        for r in self.records:
            skill = Path(r["模板"]).stem
            with Image.open(SOURCE / r["截图"]) as src:
                frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
            actual = {c.card_index: f"{c.skill_name}_{c.hero_name}" for c in self.detector.detect(frame)}
            self.assertEqual(actual.get(r["卡位"]), skill, r["截图"])

    def test_新模板进了各方案的优先级(self):
        names = [Path(r["模板"]).stem for r in self.records]
        for path in (ROOT / "config" / "方案").glob("*/*.json"):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            text = "\n".join(map(str, data.get("技能优先级", [])))
            hero_has = {n for n in names if n.rsplit("_", 1)[1] in text}
            for n in hero_has:
                self.assertIn(n, text, path.name)


if __name__ == "__main__":
    unittest.main()
