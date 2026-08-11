# -*- coding: utf-8 -*-
"""装备特效公共库：有哪些特效有名字模板。

**权威是素材本身**，不另建清单文件——与英雄名来自 `英雄/` 下的模板图、
技能名来自 `技能/提取卡片/` 同一条。拿素材当权威等于让「能识别的」和
「能配置的」自动一致。

配了却没有模板的特效 = **永远达不成且不报错**，与「配了没有卡片模板的技能」
「配了没有字模的难度层」同类，所以要有一个能被 `--check` 与界面调用的判定。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from wechat_helper.effect_catalog import (
    EFFECT_NO_TEMPLATE,
    EFFECT_OK,
    available_effects,
    classify_effect,
    effects_without_templates,
)


class 素材即权威Tests(unittest.TestCase):
    def test_从目录里的png文件名读出特效名(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "银币装.png").write_bytes(b"")
            (root / "图腾装.png").write_bytes(b"")
            (root / "说明.txt").write_text("不是模板", encoding="utf-8")
            self.assertEqual(available_effects(root), ("图腾装", "银币装"))

    def test_目录不存在时是空的而不是报错(self):
        # 素材没铺开时程序必须还能起来，与「难度层清单读不到就退化」同一条。
        self.assertEqual(available_effects(Path("这个目录不存在")), ())

    def test_出厂素材里有银币装(self):
        self.assertIn("银币装", available_effects())


class 缺模板判定Tests(unittest.TestCase):
    def test_有图的算可用(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "银币装.png").write_bytes(b"")
            self.assertEqual(classify_effect("银币装", root=root), EFFECT_OK)
            self.assertEqual(classify_effect("图腾装", root=root), EFFECT_NO_TEMPLATE)

    def test_挑出配了却没图的那几个(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "银币装.png").write_bytes(b"")
            self.assertEqual(
                effects_without_templates(["银币装", "图腾装", "两条属性"], root=root),
                ("图腾装",),
            )

    def test_数条数的两个目标不需要模板(self):
        # 「两条属性」「三条属性」靠数粉色徽章，与名字模板无关。
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                effects_without_templates(["两条属性", "三条属性"], root=Path(tmp)), ()
            )


if __name__ == "__main__":
    unittest.main()
