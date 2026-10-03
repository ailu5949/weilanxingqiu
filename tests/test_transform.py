# -*- coding: utf-8 -*-
"""变身术：场上有非主C的 3 星、而主C还没有 3 星时，先把它变掉（使用者 2026-09-30）。

游戏规则（使用者说明）：
- 点棋盘上的英雄，顶上弹出英雄详情面板，那一格头顶出现「变身术」按钮；
- 点了之后**随机**变成别的 3 星英雄——不一定是主C；
- **每局 2 次**；变出来还不是主C就接着用第二次；
- 不想变的话点棋盘外空白处关掉面板。

## 流程

战斗页：挑一格非主C 3 星点下去（`ACTION_PICK_HERO`）→ 英雄详情页：看得见按钮就点
（`ACTION_TRANSFORM`，次数 +1），看不见就等两帧，还看不见就本局放弃变身并关面板。
没有待变身的英雄时，英雄详情页一律点空白处关掉（`ACTION_CLOSE_HERO_DETAIL`）——
那一页可能是别的原因点出来的，挡着战斗页。

## 只有一张取材

页面签名与按钮模板都只取自 `用户游戏截图/三个新英雄/变身术_点了三星死亡骑士.png`，
**没有留出集**。按钮模板在其余 618 张截图上最高 0.62，阈值 0.75。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import TeamMode, load_regions_config
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.battle_policy import BattleSnapshot
from wechat_helper.policy.invite_policy import BLIND_STATES
from wechat_helper.policy.transform_policy import MAX_TRANSFORMS_PER_BATTLE, pick_transform_slot
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_CLOSE_HERO_DETAIL,
    ACTION_PICK_HERO,
    ACTION_TRANSFORM,
    MEMBER_IN_TEAM_STATES,
    TEAM_STATES,
    HeroDetailSnapshot,
    TeamWorkflowEngine,
)
from wechat_helper.runner import OUT_OF_BATTLE_STATES
from wechat_helper.transform_detector import TransformButtonDetector
from wechat_helper.actions import ActionOutcome

STATE = "HERO_DETAIL"
_SHOT = Path("用户游戏截图/三个新英雄/变身术_点了三星死亡骑士.png")


class 挑哪一格Tests(unittest.TestCase):
    def test_非主C的三星要变(self) -> None:
        slots = [("死亡骑士", 3), ("强袭", 2), None]
        self.assertEqual(0, pick_transform_slot(slots, "强袭"))

    def test_主C已经有三星就不变(self) -> None:
        slots = [("死亡骑士", 3), ("强袭", 3)]
        self.assertIsNone(pick_transform_slot(slots, "强袭"))

    def test_没设主C就不变(self) -> None:
        self.assertIsNone(pick_transform_slot([("死亡骑士", 3)], ""))

    def test_只变三星(self) -> None:
        """变身术的规则是「变成别的 3 星」，低星与 4 星都不在这条规则里。"""
        self.assertIsNone(pick_transform_slot([("死亡骑士", 2), ("妲己", 4), None], "强袭"))

    def test_星级读不出的不变(self) -> None:
        """读不出就不知道是不是 3 星——次数只有两次，白用一次代价不小。"""
        self.assertIsNone(pick_transform_slot([("死亡骑士", None)], "强袭"))

    def test_每局两次是游戏规则(self) -> None:
        self.assertEqual(2, MAX_TRANSFORMS_PER_BATTLE)


def _battle(transform_slot):
    return BattleSnapshot(
        hero_count=8,
        unlocked_slots=10,
        occupied_slots=8,
        can_afford_summon=False,
        can_afford_upgrade=False,
        transform_slot=transform_slot,
    )


def _engine():
    controller = RuntimeController()
    controller.start()
    engine = TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        slot_point=lambda index: (100 + index, 500),
    )
    return engine, controller


def _ok(engine, intent) -> None:
    engine.notify_result(intent, ActionOutcome.EXECUTED)


_按钮 = HeroDetailSnapshot(button_point=(390, 710))
_没按钮 = HeroDetailSnapshot(button_point=None)


class 引擎流程Tests(unittest.TestCase):
    def test_点英雄_再点变身术(self) -> None:
        engine, _ = _engine()
        pick = engine.step("BATTLE", 0.95, battle=_battle(10))
        self.assertEqual(ACTION_PICK_HERO, pick.action)
        self.assertEqual((110, 500), pick.point)
        _ok(engine, pick)

        tap = engine.step(STATE, 0.95, hero_detail=_按钮)
        self.assertEqual(ACTION_TRANSFORM, tap.action)
        self.assertEqual((390, 710), tap.point)
        _ok(engine, tap)
        self.assertEqual(1, engine.session.transforms_used)

    def test_变完面板还在就关掉(self) -> None:
        engine, _ = _engine()
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        _ok(engine, engine.step(STATE, 0.95, hero_detail=_按钮))

        close = engine.step(STATE, 0.95, hero_detail=_按钮)
        self.assertEqual(ACTION_CLOSE_HERO_DETAIL, close.action)

    def test_每局最多两次(self) -> None:
        engine, _ = _engine()
        for _ in range(MAX_TRANSFORMS_PER_BATTLE):
            _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
            _ok(engine, engine.step(STATE, 0.95, hero_detail=_按钮))
        intent = engine.step("BATTLE", 0.95, battle=_battle(10))
        self.assertTrue(intent is None or intent.action != ACTION_PICK_HERO)

    def test_下一局次数重新算(self) -> None:
        engine, _ = _engine()
        engine.session.transforms_used = MAX_TRANSFORMS_PER_BATTLE
        engine.session.reset()
        self.assertEqual(0, engine.session.transforms_used)

    def test_看不见按钮就放弃这一局的变身(self) -> None:
        engine, _ = _engine()
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        intents = [engine.step(STATE, 0.95, hero_detail=_没按钮) for _ in range(4)]
        self.assertIn(ACTION_CLOSE_HERO_DETAIL, [i.action for i in intents if i])
        again = engine.step("BATTLE", 0.95, battle=_battle(10))
        self.assertTrue(again is None or again.action != ACTION_PICK_HERO)

    def test_没打算变身时这一页一律关掉(self) -> None:
        engine, _ = _engine()
        close = engine.step(STATE, 0.95, hero_detail=_按钮)
        self.assertEqual(ACTION_CLOSE_HERO_DETAIL, close.action)

    def test_点了英雄面板却没出来_等几帧就放弃(self) -> None:
        """再点一次同一格可能把面板开了又关，所以不重点，等一等再放弃。"""
        engine, _ = _engine()
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        for _ in range(5):
            intent = engine.step("BATTLE", 0.95, battle=_battle(10))
            self.assertTrue(intent is None or intent.action != ACTION_PICK_HERO)
        self.assertFalse(engine.session.transform_pending)

    def test_没有坐标就不点(self) -> None:
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6
        )
        intent = engine.step("BATTLE", 0.95, battle=_battle(10))
        self.assertTrue(intent is None or intent.action != ACTION_PICK_HERO)


class 页面与接线Tests(unittest.TestCase):
    def test_认得出英雄详情页(self) -> None:
        signatures = load_page_signatures()
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        with Image.open(_SHOT) as image:
            self.assertEqual(STATE, classifier.classify(image.convert("RGB")).state)

    def test_锚点不许取随英雄变的内容(self) -> None:
        for anchor in load_page_signatures()[STATE].anchors:
            for 内容 in ("头像", "名字", "技能", "说明", "召唤", "冷却"):
                self.assertNotIn(内容, anchor.name)

    def test_归合作模式引擎管_仍算在战斗里(self) -> None:
        self.assertIn(STATE, TEAM_STATES)
        self.assertIn(STATE, BLIND_STATES)
        self.assertIn(STATE, MEMBER_IN_TEAM_STATES)
        self.assertNotIn(STATE, OUT_OF_BATTLE_STATES)

    def test_关面板点在两块棋盘中间的空地上(self) -> None:
        region = load_regions_config()[ACTION_CLOSE_HERO_DETAIL]
        x, y = region.x + region.width / 2, region.y + region.height / 2
        self.assertTrue(0.45 < x < 0.55, x)
        self.assertTrue(0.50 < y < 0.65, y)


class 按钮识别Tests(unittest.TestCase):
    def test_认得出按钮_点在圆心(self) -> None:
        detector = TransformButtonDetector.build()
        with Image.open(_SHOT) as image:
            frame = image.convert("RGB").resize((598, 1116), Image.LANCZOS)
        snap = detector.detect(frame)
        self.assertIsNotNone(snap.button_point)
        x, y = snap.button_point
        self.assertTrue(385 <= x <= 402 and 704 <= y <= 720, snap.button_point)

    def test_战斗页上没有按钮(self) -> None:
        detector = TransformButtonDetector.build()
        for path in sorted(Path("用户游戏截图/三个新英雄/棋盘对齐").glob("*.png")):
            with self.subTest(截图=path.name):
                with Image.open(path) as image:
                    self.assertIsNone(detector.detect(image.convert("RGB")).button_point)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
