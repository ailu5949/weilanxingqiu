# -*- coding: utf-8 -*-
"""洗炼页的识别。只产出数据，不做任何判定——判定在 `policy/reforge_policy`。

**认选中部位靠黄色角框，不认装备名**：那是中文艺术字（「彩虹皇冠」「彩虹戒指」），
程序没有中文 OCR。

**自动洗炼的勾选框只取方块，不含右边那四个字**：字对两种状态完全一样，带上只会
稀释差异，与矿区按钮「刻意不含下方文字」同一条。

**裁与比都在参考尺度 598×1116 上**，识别器自己缩。星级模板那次正是栽在
「此前每张取材图都是 598~600 宽，漏洞看不出来」上，而这里手上的截图是 561×1040。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.reforge_detector import ReforgeDetector

_截图 = Path("用户游戏截图/装备洗炼")


def _读(名字: str):
    with Image.open(_截图 / 名字) as image:
        frame = image.convert("RGB")
    return ReforgeDetector().detect(frame)


class 选中部位Tests(unittest.TestCase):
    """六张不同截图，选中的是六个不同部位——这就是留出验证（六个部位全覆盖）。"""

    def test_六张图各认出各自选中的那一个(self):
        for 名字, 部位 in (
            ("04洗炼页面.png", "皇冠"),
            ("银币装示例.png", "号角"),
            ("ScreenShot_2026-08-11_151818_460.png", "戒指"),
            ("ScreenShot_2026-08-11_151842_877.png", "靴子"),
            ("ScreenShot_2026-08-11_151758_636.png", "项链"),
            ("ScreenShot_2026-08-11_151852_174.png", "铠甲"),
        ):
            with self.subTest(名字=名字):
                self.assertEqual(_读(名字).selected_slot, 部位)

    def test_六个部位都给出落点(self):
        快照 = _读("04洗炼页面.png")
        self.assertEqual(
            set(快照.slot_points),
            {"项链", "戒指", "皇冠", "号角", "靴子", "铠甲"},
        )

    def test_落点按从左到右排(self):
        点 = _读("04洗炼页面.png").slot_points
        横坐标 = [点[名][0] for 名 in ("项链", "戒指", "皇冠", "号角", "靴子", "铠甲")]
        self.assertEqual(横坐标, sorted(横坐标))


class 自动洗炼勾选Tests(unittest.TestCase):
    def test_没勾时判False(self):
        self.assertIs(_读("04洗炼页面.png").auto_checked, False)

    def test_勾上时判True(self):
        self.assertIs(_读("银币装示例.png").auto_checked, True)


class 落点Tests(unittest.TestCase):
    def test_三个按钮都有落点(self):
        快照 = _读("04洗炼页面.png")
        self.assertIsNotNone(快照.auto_point)
        self.assertIsNotNone(快照.reforge_point)
        self.assertIsNotNone(快照.replace_point)

    def test_洗炼在右替换在左(self):
        快照 = _读("04洗炼页面.png")
        self.assertLess(快照.replace_point[0], 快照.reforge_point[0])


class 尺度Tests(unittest.TestCase):
    def test_原生尺寸与缩放后结论一致(self):
        # 识别器自己缩到 598×1116，所以喂什么尺寸都该得出同一个部位。
        # 星级模板那次的教训：漏了这一步时，561 宽下判错、598 宽下判对。
        with Image.open(_截图 / "银币装示例.png") as image:
            原图 = image.convert("RGB")
        缩放 = 原图.resize((598, 1116), Image.LANCZOS)
        自动 = ReforgeDetector()
        self.assertEqual(自动.detect(原图).selected_slot, 自动.detect(缩放).selected_slot)
