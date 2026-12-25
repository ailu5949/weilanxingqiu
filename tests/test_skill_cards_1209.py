# -*- coding: utf-8 -*-
"""12 月 9 日技能卡：固定整帧快照，区分稳定面板、取材帧和选卡动画。

只在稳定面板断言三格全认对；27 帧动画保留人工真值用于诊断，不拿缩小的卡补正常模板。
同一帧只要用于任何一张模板，整帧就不计入独立留出验证。
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.skill_catalog import scan_card_templates
from wechat_helper.upgrade_detector import UpgradeCardDetector

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图" / "技能卡补充1209"
SAMPLES = {"042952", "051442", "042949", "044235", "051321", "051418", "051434", "060128"}


class 技能卡1209Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = json.loads((SOURCE / "逐卡真值.json").read_text(encoding="utf-8"))
        cls.detector = UpgradeCardDetector.build()

    def test_稳定面板所有卡位认对且动画不混入准确率(self):
        counts = {"取材": 0, "留出": 0, "动画": 0}
        for record in self.records:
            if record["画面"] == "选卡动画":
                counts["动画"] += 1
                continue
            sample = any(f"_{time}_" in record["截图"] for time in SAMPLES)
            counts["取材" if sample else "留出"] += 1
            with Image.open(SOURCE / record["截图"]) as src:
                frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
            actual = {c.card_index: f"{c.skill_name}_{c.hero_name}" for c in self.detector.detect(frame)}
            for index, expected in enumerate(record["卡片"]):
                with self.subTest(截图=record["截图"], 卡位=index, 取材=sample):
                    self.assertEqual(expected, actual.get(index))
        self.assertEqual({"取材": 8, "留出": 26, "动画": 27}, counts)

    def test_所有辨认的技能均在权威目录且变体不污染清单(self):
        observed = {key for record in self.records for key in record["卡片"]}
        self.assertFalse(observed - set(scan_card_templates()))
        self.assertIn("出神入化_白蛇", scan_card_templates())

    def test_选卡动画允许漏认但不能被新模板认错(self):
        for record in self.records:
            if record["画面"] != "选卡动画":
                continue
            with Image.open(SOURCE / record["截图"]) as src:
                frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
            for card in self.detector.detect(frame):
                with self.subTest(截图=record["截图"], 卡位=card.card_index):
                    self.assertEqual(record["卡片"][card.card_index], f"{card.skill_name}_{card.hero_name}")


if __name__ == "__main__":
    unittest.main()
