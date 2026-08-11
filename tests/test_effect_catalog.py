# -*- coding: utf-8 -*-
"""装备特效公共库：有哪些特效有名字模板。

**权威是素材本身**，不另建清单文件——与英雄名来自 `英雄/` 下的模板图、
技能名来自 `技能/提取卡片/` 同一条。拿素材当权威等于让「能识别的」和
「能配置的」自动一致。

配了却没有模板的特效 = **永远达不成且不报错**，与「配了没有卡片模板的技能」
「配了没有字模的难度层」同类，所以要有一个能被 `--check` 与界面调用的判定。
"""
from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path

from wechat_helper import effect_catalog
from wechat_helper.effect_catalog import (
    EFFECT_NO_TEMPLATE,
    EFFECT_OK,
    available_effects,
    classify_effect,
    effects_without_templates,
)
from wechat_helper.policy import reforge_policy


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


class 单一权威Tests(unittest.TestCase):
    """`_COUNT_TARGETS` 只能有一份权威（`reforge_policy.COUNT_TARGETS`），
    钉住「两处不再各写一份」——评审原文：日后 `reforge_policy` 新增第三个数
    条数目标，`effect_catalog` 若各写一份就不会同步感知，会把新目标误判成
    `EFFECT_NO_TEMPLATE`，把一个不存在的问题报给使用者。
    """

    def test_特效那份就是reforge_policy的key集合(self):
        self.assertEqual(
            effect_catalog._COUNT_TARGETS, frozenset(reforge_policy.COUNT_TARGETS)
        )

    def test_reforge_policy新增数条数目标后effect_catalog跟着变(self):
        original = dict(reforge_policy.COUNT_TARGETS)
        try:
            reforge_policy.COUNT_TARGETS["四条属性"] = 4
            reloaded = importlib.reload(effect_catalog)
            with tempfile.TemporaryDirectory() as tmp:
                # 改一处（reforge_policy），另一处（effect_catalog）跟着变：
                # 新目标不再需要名字模板就应该被判「可用」，不必改
                # effect_catalog.py 一个字。
                self.assertEqual(
                    reloaded.effects_without_templates(["四条属性"], root=Path(tmp)),
                    (),
                )
        finally:
            reforge_policy.COUNT_TARGETS.clear()
            reforge_policy.COUNT_TARGETS.update(original)
            importlib.reload(effect_catalog)


if __name__ == "__main__":
    unittest.main()
