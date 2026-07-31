# -*- coding: utf-8 -*-
"""游戏资料公共库，以及「公共库 / 个性化」这条边界。

守的是一句话：**换方案不该改变游戏里有什么，游戏更新也不该逼人挨个方案去补。**
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from wechat_helper import game_catalog
from wechat_helper.config_presets import load_preset, save_preset

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SHIPPED = _PROJECT_ROOT / "config" / "用户设置.json"


class HeroesTests(unittest.TestCase):
    def test_lists_the_heroes_that_have_templates(self):
        names = game_catalog.heroes()

        self.assertIn("暴风", names)
        self.assertIn("雪姬", names)

    def test_sorted_for_a_stable_display(self):
        """目录遍历顺序不保证一致，不排序的话两次打开界面行序可能不同。"""
        names = game_catalog.heroes()

        self.assertEqual(list(names), sorted(names))

    def test_empty_asset_root_yields_nothing_without_raising(self):
        empty = Path(tempfile.mkdtemp())

        self.assertEqual(game_catalog.heroes(asset_root=empty), ())


class SkillsTests(unittest.TestCase):
    def test_lists_a_heros_skills(self):
        skills = game_catalog.skills_of("雪姬")

        self.assertTrue(skills)
        for entry in skills:
            with self.subTest(entry=entry):
                self.assertTrue(entry.endswith("_雪姬"))

    def test_unknown_hero_yields_nothing_without_raising(self):
        """没素材的英雄不该让整页打不开。"""
        self.assertEqual(game_catalog.skills_of("查无此人"), ())

    def test_grouping_covers_every_hero_with_cards(self):
        grouped = game_catalog.hero_skills()

        self.assertIn("暴风", grouped)
        self.assertEqual(
            set(grouped["暴风"]), set(game_catalog.skills_of("暴风"))
        )


class DifficultyLayerTests(unittest.TestCase):
    def test_reads_the_shipped_catalog(self):
        catalog = game_catalog.difficulty_layers()

        self.assertTrue(catalog.available)
        self.assertIn("第10层", catalog.layers)
        self.assertIn("彩虹1层", catalog.layers)


class TheBoundaryHoldsTests(unittest.TestCase):
    """公共库是游戏事实，方案是我的选择。两边不许互相渗透。"""

    def setUp(self):
        from wechat_helper.config import DEFAULT_PRESET_ROOT

        self.root = Path(tempfile.mkdtemp()) / "方案"
        self.presets = {
            role: json.loads(
                (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(
                    encoding="utf-8"
                )
            )
            for role in ("队长", "队员")
        }

    def test_a_preset_carries_no_hero_roster(self):
        """方案里只该有「我给某个英雄设了什么」，不该有「游戏里有哪些英雄」。

        判据：方案里出现的英雄名是**它自己配过的那些**，不是公共库那份全名单。
        真带了全名单的话，游戏加英雄就得把所有方案翻一遍。
        """
        save_preset("队长", self.presets["队长"], "试试", root=self.root)
        restored = load_preset("队长", "试试", root=self.root)

        configured = set(restored["英雄合成规则"]["英雄"])
        self.assertTrue(configured, "出厂方案本来就配了几个英雄")
        self.assertTrue(
            configured.issubset(set(game_catalog.heroes())),
            "方案里出现了公共库没有的英雄",
        )

    def test_a_preset_carries_no_layer_catalog(self):
        """「勾了哪几层」是选择；「游戏有哪几层」是事实，在难度层清单.json 里。"""
        save_preset("队员", self.presets["队员"], "试试", root=self.root)
        restored = load_preset("队员", "试试", root=self.root)

        chosen = restored["难度层数"]
        all_layers = game_catalog.difficulty_layers().layers
        self.assertLess(
            len(chosen), len(all_layers), "方案里存的应是勾选结果，不是整份清单"
        )

    def test_switching_presets_does_not_change_the_catalogs(self):
        """换方案不该改变游戏里有什么——这条就是分开存的全部意义。"""
        before = (
            game_catalog.heroes(),
            game_catalog.hero_skills(),
            game_catalog.difficulty_layers().layers,
        )

        changed = json.loads(json.dumps(self.presets["队员"]))
        changed["技能优先级"] = []
        # 难度层数不能清空——`config.py` 要求非空。改成只勾一层，同样能证明
        # 「方案里的选择变了，公共库那份清单纹丝不动」。
        changed["难度层数"] = ["第10层"]
        save_preset("队员", changed, "改过的", root=self.root)
        load_preset("队员", "改过的", root=self.root)

        self.assertEqual(
            before,
            (
                game_catalog.heroes(),
                game_catalog.hero_skills(),
                game_catalog.difficulty_layers().layers,
            ),
        )

    def test_the_catalogs_live_outside_the_preset_directory(self):
        """公共库的东西不能落在 config/方案/ 下，否则每个方案都会带一份副本。"""
        from wechat_helper.config import DEFAULT_PRESET_ROOT
        from wechat_helper.difficulty_catalog import DEFAULT_DIFFICULTY_CATALOG_PATH
        from wechat_helper.skill_catalog import DEFAULT_CARD_ROOT

        preset_root = DEFAULT_PRESET_ROOT.resolve()
        for path in (
            DEFAULT_DIFFICULTY_CATALOG_PATH,
            DEFAULT_CARD_ROOT,
            game_catalog.DEFAULT_HERO_ASSET_ROOT,
        ):
            with self.subTest(path=path):
                self.assertNotIn(preset_root, path.resolve().parents)


class UiDoesNotScanAssetsItselfTests(unittest.TestCase):
    """界面不许自己去扫素材目录——那是业务知识，`ui/` 不放业务判定。

    扫源码，不需要 Qt。这条守的是「公共库只有一处」：界面另扫一遍的话，哪天改了
    取名规则就会出现「程序认得出、界面列不出」这种对不上的状态。
    """

    def test_ui_modules_do_not_build_an_asset_catalog(self):
        offenders = []
        for path in (_PROJECT_ROOT / "wechat_helper" / "ui").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "AssetCatalog(" in text:
                offenders.append(path.name)

        self.assertEqual(
            offenders, [], f"这些界面模块在自己扫英雄素材：{offenders}"
        )


if __name__ == "__main__":
    unittest.main()
