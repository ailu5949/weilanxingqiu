# -*- coding: utf-8 -*-
"""难度层清单，以及「配了也勾不上」这个静默失效的出口。

招募频道里认层名靠字模，而 `recruit_detector._LAYER_SAMPLES` 目前只有 8 个层有
取材（彩虹1~5层、第10~12层）。`_row_layer()` 对没有字模的层刻意返回 None、绝不
凑一个最接近的——凑出来会勾错层。

于是配一个没有字模的层（例如第9层）会**静默失效**：招募频道里那一行被判成
「认不出」并跳过，程序照跑、日志安静，只是永远匹配不上。这正是本项目最难查的
一类症状，也是这个模块存在的唯一理由。

因此难度层清单虽然全列，但必须能区分「可选」与「缺字模」，界面据此置灰。清单
本身**不参与校验**——权威是 `config.py` 的 `_DIFFICULTY_LAYER_PATTERN`；清单
缺失或损坏时一律退化而不抛异常，因为游戏加层时程序必须还能跑，一个便利清单
没有资格让整个程序起不来。
"""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from wechat_helper import difficulty_catalog
from wechat_helper.difficulty_catalog import LayerStatus
from wechat_helper.recruit_detector import RECOGNIZABLE_LAYERS, _LAYER_SAMPLES

#: 与 config.py 的 _DIFFICULTY_LAYER_PATTERN 同义。这里独立写一份是为了在清单
#: 加了畸形层名时当场发现，而不是等到启动才被解析器拦下。
_LAYER_PATTERN = re.compile(r"^(第\d+层|彩虹\d+层)$")

#: 当前确实有字模的层：第1~12层 + 彩虹1~17层（2026-10-09 又补了 14~17，取自手机截图）。
#: 清单里还有彩虹18、19层，**没有字模**。
#:
#: 写成固定清单而不是从 `_LAYER_SAMPLES` 推导：增删取材时这条会红，逼人有意识地
#: 同步，而不是让「能认出哪些层」悄悄漂移。这条绊线刚刚发挥过作用——2026-08-04
#: 补齐取材时它如实变红，提醒把清单从 8 层改到 25 层。
_LAYERS_WITH_TEMPLATES = tuple(
    [f"第{i}层" for i in range(1, 13)] + [f"彩虹{i}层" for i in range(1, 18)]
)


class RecognizableLayersTests(unittest.TestCase):
    """字模取材与公开常量必须一致，否则界面会说「能勾」而实机永远勾不上。"""

    def test_recognizable_layers_matches_the_sample_table(self):
        self.assertEqual(
            set(RECOGNIZABLE_LAYERS), {layer for _f, _i, layer in _LAYER_SAMPLES}
        )

    def test_recognizable_layers_is_exactly_the_twenty_nine_known_layers(self):
        self.assertEqual(sorted(RECOGNIZABLE_LAYERS), sorted(_LAYERS_WITH_TEMPLATES))

    def test_every_recognizable_layer_is_listed_in_the_shipped_catalog(self):
        """有字模却不在清单里 = 界面根本列不出它，使用者永远看不到它可选。"""
        catalog = difficulty_catalog.load_difficulty_catalog()

        for layer in RECOGNIZABLE_LAYERS:
            self.assertIn(layer, catalog.layers)


class ShippedCatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = difficulty_catalog.load_difficulty_catalog()

    def test_shipped_catalog_loads(self):
        self.assertTrue(self.catalog.available)

    def test_shipped_catalog_has_thirty_one_layers(self):
        """第1~12层 + 彩虹1~19层。

        2026-08-04 实机把弹框整个滚了一遍数出来 25 层（第1~12层 + 彩虹1~13层），
        2026-10-08 使用者要求加到彩虹19层。清单少写的层，界面根本列不出来，使用者
        不会知道它存在。
        """
        self.assertEqual(len(self.catalog.layers), 31)

    def test_彩虹18和19层在清单里_但还没有字模(self):
        """**它们是静默失效的典型**：清单有、字模没有——界面置灰、`--check` 点名，
        配了也勾不上。补一张含它们的截图并取材之后，这条会如实变红，
        到时把它们挪进 `_LAYERS_WITH_TEMPLATES`。"""
        新 = tuple(f"彩虹{n}层" for n in range(18, 20))
        for 层 in 新:
            with self.subTest(层=层):
                self.assertIn(层, self.catalog.layers)
                self.assertIs(
                    difficulty_catalog.classify_layer(层, self.catalog),
                    LayerStatus.NO_TEMPLATE,
                )

    def test_shipped_catalog_layer_names_all_match_the_config_pattern(self):
        for layer in self.catalog.layers:
            self.assertRegex(layer, _LAYER_PATTERN)

    def test_shipped_catalog_has_no_duplicates(self):
        self.assertEqual(len(set(self.catalog.layers)), len(self.catalog.layers))

    def test_description_is_not_mistaken_for_a_layer_name(self):
        self.assertNotIn("说明", self.catalog.layers)

    def test_normal_layers_come_before_rainbow_layers(self):
        """弹框里自上而下难度递增，第10~12层在彩虹段上方。清单顺序即界面顺序。"""
        rainbow_indexes = [
            index
            for index, layer in enumerate(self.catalog.layers)
            if layer.startswith("彩虹")
        ]
        normal_indexes = [
            index
            for index, layer in enumerate(self.catalog.layers)
            if not layer.startswith("彩虹")
        ]

        self.assertLess(max(normal_indexes), min(rainbow_indexes))


class LoadFallbackTests(unittest.TestCase):
    """清单读不到时一律退化，绝不抛异常——它只是界面的便利清单，不是运行必需品。"""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "难度层清单.json"

    def tearDown(self):
        self._dir.cleanup()

    def _write(self, payload: object) -> None:
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def _load_expecting_a_warning(self) -> difficulty_catalog.DifficultyCatalog:
        """载入并要求**留下一条 WARNING**。

        退化本身是对的，但悄悄退化不行：界面会突然变成手工输入框，而日志里什么
        都没有，使用者只能猜。用 assertLogs 同时钉住这条性质并收掉测试输出的噪音。
        """
        with self.assertLogs("wechat_helper.difficulty_catalog", level="WARNING"):
            return difficulty_catalog.load_difficulty_catalog(self.path)

    def test_missing_file_degrades_instead_of_raising(self):
        catalog = self._load_expecting_a_warning()

        self.assertFalse(catalog.available)
        self.assertEqual(catalog.layers, ())

    def test_broken_json_degrades(self):
        self.path.write_text("{ 这不是 JSON", encoding="utf-8")

        self.assertFalse(self._load_expecting_a_warning().available)

    def test_layers_field_of_wrong_type_degrades(self):
        self._write({"层数": "第10层"})

        self.assertFalse(self._load_expecting_a_warning().available)

    def test_root_that_is_not_an_object_degrades(self):
        self._write(["第10层"])

        self.assertFalse(self._load_expecting_a_warning().available)

    def test_non_string_entries_are_dropped(self):
        self._write({"层数": ["第10层", 11, "第12层"]})

        catalog = difficulty_catalog.load_difficulty_catalog(self.path)

        self.assertEqual(catalog.layers, ("第10层", "第12层"))

    def test_file_order_is_preserved(self):
        """界面按清单顺序渲染，而弹框里的顺序就是难度递增顺序，不能重排。"""
        self._write({"层数": ["彩虹1层", "第10层"]})

        catalog = difficulty_catalog.load_difficulty_catalog(self.path)

        self.assertEqual(catalog.layers, ("彩虹1层", "第10层"))


class ClassifyLayerTests(unittest.TestCase):
    """「没有字模」这一档拿 `第13层` 当例子——一个**游戏里还不存在**的层。

    此前用的是第9层，那时它确实没字模。2026-08-04 补齐取材之后，游戏现有的 25 层
    全都认得出，再拿其中任何一层当「没字模」的例子都是假的。而这一档不能删：
    游戏日后加层时，清单补了、字模没补，就正是这个状态——配了也永远勾不上、
    而且不报错，本机制存在的全部理由就是拦住它。
    """

    def setUp(self):
        self.catalog = difficulty_catalog.DifficultyCatalog(
            layers=("第13层", "第10层"), available=True
        )

    def test_layer_in_catalog_with_a_template_is_selectable(self):
        self.assertIs(
            difficulty_catalog.classify_layer("第10层", self.catalog),
            LayerStatus.SELECTABLE,
        )

    def test_layer_in_catalog_without_a_template_is_marked_no_template(self):
        """第13层还不存在、自然没有字模：配了也勾不上，界面必须置灰而不是让人选。"""
        self.assertIs(
            difficulty_catalog.classify_layer("第13层", self.catalog),
            LayerStatus.NO_TEMPLATE,
        )

    def test_layer_outside_the_catalog_is_marked_not_in_catalog(self):
        """游戏加层而清单没跟上时，配置里那个层照样要显示出来，不能报错。"""
        self.assertIs(
            difficulty_catalog.classify_layer("彩虹14层", self.catalog),
            LayerStatus.NOT_IN_CATALOG,
        )


class LayersWithoutTemplatesTests(unittest.TestCase):
    """供 `--check` 用：把配置里那些永远勾不上的层挑出来。"""

    def test_picks_out_the_layers_that_can_never_be_ticked(self):
        self.assertEqual(
            difficulty_catalog.layers_without_templates(("第13层", "第10层")), ("第13层",)
        )

    def test_returns_empty_when_every_configured_layer_has_a_template(self):
        self.assertEqual(
            difficulty_catalog.layers_without_templates(("第10层", "彩虹1层")), ()
        )

    def test_keeps_the_configured_order(self):
        self.assertEqual(
            difficulty_catalog.layers_without_templates(("第13层", "第10层", "彩虹18层")),
            ("第13层", "彩虹18层"),
        )


if __name__ == "__main__":
    unittest.main()
