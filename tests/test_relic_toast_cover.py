# -*- coding: utf-8 -*-
"""遗迹夺宝页右下角被 Windows 通知（「电源和电池」）盖住时仍认得出。

实机 2026-12-16 01:35：程序截的是屏幕，系统通知浮在游戏窗口上，「城墙按钮」锚点被盖，
RELIC_HUNT 只中 3/4 → UNKNOWN → 日常任务 pause_unknown_state。其余三个锚点是固定的
界面壳（0.91~0.94），所以允许缺一个。只有这一张取材，没有留出集。
"""
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.page_signatures import AnchorPageClassifier, build_anchor_matcher, load_page_signatures

SAMPLE = Path(__file__).resolve().parents[1] / "用户游戏截图" / "遗迹夺宝通知遮挡" / "Windows通知遮住右下角_648x1183拉伸.png"


class 遗迹夺宝通知遮挡Tests(unittest.TestCase):
    def test_被通知盖住右下角仍是遗迹夺宝(self):
        sigs = load_page_signatures()
        c = AnchorPageClassifier(
            sigs, build_anchor_matcher(sigs, screenshot_root=SAMPLE.parents[1])
        )
        r = c.classify(Image.open(SAMPLE).convert("RGB"))
        self.assertEqual(r.state, "RELIC_HUNT")


if __name__ == "__main__":
    unittest.main()
