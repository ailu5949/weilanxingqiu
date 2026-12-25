# -*- coding: utf-8 -*-
"""开局召唤提速与变身时机（使用者 2026-11-30）。

1. 认页面时同一帧只转一次灰度——原先 254 个锚点各转一次整帧，每帧白花约 400ms。
2. 能合成就先合成再变身；暂时还合不了（场上英雄数下限、棋盘未满、准备阶段）的
   一对也留着，不拿去变身。
"""
from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from PIL import Image

from wechat_helper import cv_matcher
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.battle_policy import (
    HeroMergeRule,
    MergeRules,
    pending_merge_keys,
)
from wechat_helper.policy.transform_policy import pick_transform_slot
from wechat_helper.team_workflow import ACTION_MERGE, ACTION_PICK_HERO
from tests.test_transform import _battle, _engine


class 认页面同一帧只转一次灰度Tests(unittest.TestCase):
    def test_只转一次_结果与逐锚点转换相同(self) -> None:
        signatures = load_page_signatures()
        matcher = build_anchor_matcher(signatures)
        classifier = AnchorPageClassifier(signatures, matcher)
        with Image.open(Path("用户游戏截图/Windows图6_战斗页面.png")) as image:
            frame = image.convert("RGB").resize((598, 1116), Image.LANCZOS)
        real = cv_matcher.pil_to_gray_ndarray
        with mock.patch.object(cv_matcher, "pil_to_gray_ndarray", side_effect=real) as spy, \
                mock.patch("wechat_helper.page_signatures.pil_to_gray_ndarray",
                           side_effect=spy, create=True):
            result = classifier.classify(frame)
        self.assertEqual(1, spy.call_count)
        self.assertEqual("BATTLE", result.state)
        for name, hit in result.anchor_hits.items():
            anchor = next(a for a in signatures["BATTLE"].anchors if a.name == name)
            alone = matcher.match_tolerant(
                frame, f"BATTLE::{name}", anchor.region,
                threshold=signatures["BATTLE"].min_confidence,
                padding=anchor.search_padding if anchor.search_padding is not None else 0.02,
            )
            self.assertEqual(alone, hit)


class 合成排在变身前面Tests(unittest.TestCase):
    def test_有可合的一对就先合成(self) -> None:
        engine, _ = _engine()
        battle = replace(_battle(10), can_afford_summon=True, merge_pair=(0, 1))
        self.assertEqual(ACTION_MERGE, engine.step("BATTLE", 0.95, battle=battle).action)

    def test_没有可合的才变身(self) -> None:
        engine, _ = _engine()
        battle = replace(_battle(10), can_afford_summon=True)
        self.assertEqual(ACTION_PICK_HERO, engine.step("BATTLE", 0.95, battle=battle).action)


_两只妲己 = [("妲己", 2), ("妲己", 2), ("雷神", 2), None]


def _rules(**妲己) -> MergeRules:
    return MergeRules(
        min_heroes_on_board=6, main_carry="雷神",
        heroes={"妲己": HeroMergeRule(**{"min_keep": 0, **妲己})},
    )


def _pick(slots, rules):
    return pick_transform_slot(
        slots, "雷神", min_star=2, max_star=4,
        reserved=pending_merge_keys(slots, rules),
    )


class 待合的一对不拿去变身Tests(unittest.TestCase):
    def test_英雄数没到下限时两只妲己也留着(self) -> None:
        self.assertIsNone(_pick(_两只妲己, _rules()))

    def test_棋盘未满不合成只是时机没到_也留着(self) -> None:
        self.assertIsNone(_pick(_两只妲己, _rules(merge_only_when_full=True)))

    def test_另有落单的就变落单的(self) -> None:
        slots = _两只妲己 + [("海王", 2)]
        self.assertEqual(4, _pick(slots, _rules()))

    def test_星级不同凑不成对_照常变(self) -> None:
        self.assertEqual(1, _pick([("妲己", 2), ("妲己", 3)], _rules()))

    def test_设置上永远合不了的照常变(self) -> None:
        for 说明, 设置 in (
            ("最高星级", {"max_star": 2}),
            ("最少保留", {"min_keep": 1}),
            ("总星级上限", {"max_total_star": 4}),
            ("出现几星后停合", {"stop_after_star": 2}),
        ):
            with self.subTest(说明):
                self.assertIsNotNone(_pick(_两只妲己, _rules(**设置)))

    def test_四星不可合成_照常变(self) -> None:
        self.assertIsNotNone(_pick([("妲己", 4), ("妲己", 4)], _rules()))

    def test_主C攒够停合后谁都不合_照常变(self) -> None:
        rules = replace(_rules(), carry_enough_count=1, carry_enough_star=2)
        self.assertIsNotNone(_pick(_两只妲己, rules))


class 生产接线Tests(unittest.TestCase):
    def test_runner_挑变身格时带上待合的对子(self) -> None:
        from wechat_helper.policy.transform_policy import TransformSettings
        from wechat_helper.runner import AutomationRunner

        runner = AutomationRunner.__new__(AutomationRunner)
        runner._transform = TransformSettings(min_star=2, max_star=4)
        runner._merge_rules = _rules()
        runner._last_slots = _两只妲己 + [("海王", 2)]
        runner._engine = None
        self.assertEqual(4, runner._pick_transform_slot())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
