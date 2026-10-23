# -*- coding: utf-8 -*-
"""10 月 19 日留档复核：缺的八种技能，以及传导共振的跨卡位变体。

labels.json 的 training 标记指向实际裁模板的卡位；留出测试排除它们。
巨力斩击、体格强健各只有一次出现，只验证取材与入库，不宣称留出识别率。
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.policy.skill_policy import choose_skill, parse_skill_priorities
from wechat_helper.upgrade_detector import UpgradeCardDetector

_ROOT = Path(__file__).resolve().parents[1]
_DIR = _ROOT / "用户游戏截图" / "技能卡复核1019"


class 留档补卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = UpgradeCardDetector.build()
        cls.labels = json.loads((_DIR / "labels.json").read_text(encoding="utf-8"))
        cls.results = {}
        for frame in sorted({r["frame"] for r in cls.labels}):
            with Image.open(_DIR / frame) as image:
                cls.results[frame] = cls.detector.detect(image.convert("RGB"))

    def test_留出卡位全部认对且原有识别不丢失(self):
        for row in self.labels:
            if row["training"]:
                continue
            with self.subTest(frame=row["frame"], index=row["index"]):
                got = {c.card_index: f"{c.skill_name}_{c.hero_name}"
                       for c in self.results[row["frame"]]}
                self.assertEqual(row["expected"], got.get(row["index"]))

    def test_取材卡位入库后能读取(self):
        """这是裁切和加载检查，不能替代上一条独立留出验证。"""
        for row in self.labels:
            if not row["training"]:
                continue
            with self.subTest(skill=row["expected"]):
                got = {c.card_index: f"{c.skill_name}_{c.hero_name}"
                       for c in self.results[row["frame"]]}
                self.assertEqual(row["expected"], got.get(row["index"]))

    def test_传导共振恢复参与优先级选择(self):
        cards = self.results["20261019_172859_技能卡认不出.png"]
        decision = choose_skill(cards, parse_skill_priorities(["传导共振_强袭", "免伤护盾_死亡骑士"]),
                                can_refresh=False, refresh_used=False)
        self.assertEqual("select", decision.action)
        self.assertEqual(1, decision.card_index)


if __name__ == "__main__":
    unittest.main()
