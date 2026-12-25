# -*- coding: utf-8 -*-
"""2026-12-25 补的四张白蛇卡。帧文件名 `技能名_日期_时间_卡位.png`，除毒牙毕露外都没参与取材。"""
from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.upgrade_detector import UpgradeCardDetector

_帧 = Path(__file__).resolve().parents[1] / "用户游戏截图" / "技能卡补充1225"


class 白蛇补卡Tests(unittest.TestCase):
    def test_每一帧的目标卡位都认得出(self):
        识别器 = UpgradeCardDetector.build()
        帧们 = sorted(_帧.glob("*.png"))
        self.assertEqual(len(帧们), 4)
        for 路径 in 帧们:
            名字, *_, 卡位 = 路径.stem.split("_")
            with Image.open(路径) as 图:
                结果 = {c.card_index: (c.skill_name, c.hero_name)
                        for c in 识别器.detect(图.convert("RGB"))}
            with self.subTest(路径.name):
                self.assertEqual(结果.get(int(卡位)), (名字, "白蛇"))


if __name__ == "__main__":
    unittest.main()
