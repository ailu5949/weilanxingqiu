# -*- coding: utf-8 -*-
"""变身术：符合设置星级的非主C，排在合成之后、召唤之前（使用者 2026-11-30）。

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
from dataclasses import replace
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
    ACTION_SUMMON,
    ACTION_SUMMON_FAST,
    TRANSFORM_WAIT_FRAMES,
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
_SHOTS = (
    _SHOT,
    Path("用户游戏截图/三个新英雄/变身术_点了安妮_实机未认出.png"),
    Path("用户游戏截图/三个新英雄/变身术_点了天使_实机.png"),
)


class 挑哪一格Tests(unittest.TestCase):
    def test_非主C的三星要变(self) -> None:
        slots = [("死亡骑士", 3), ("强袭", 2), None]
        self.assertEqual(0, pick_transform_slot(slots, "强袭"))

    def test_主C已经有三星仍变其他三星(self) -> None:
        slots = [("死亡骑士", 3), ("强袭", 3)]
        self.assertEqual(0, pick_transform_slot(slots, "强袭"))

    def test_主C星级更高也不挡住符合设置的非主C(self) -> None:
        self.assertEqual(1, pick_transform_slot([("强袭", 4), ("妲己", 3)], "强袭"))

    def test_只有主C时不能拿主C变身(self) -> None:
        self.assertIsNone(pick_transform_slot([("强袭", 3)], "强袭"))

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
    def test_变身优先于召唤_准备阶段也一样(self) -> None:
        for ready in (False, True):
            for pair in ((None, (0, 1)) if ready else (None,)):
                with self.subTest(ready=ready, merge_pair=pair):
                    engine, _ = _engine()
                    battle = replace(_battle(10), can_afford_summon=True,
                                     merge_pair=pair, ready_prompt=ready)
                    intent = engine.step("BATTLE", 0.95, battle=battle)
                    self.assertEqual(ACTION_PICK_HERO, intent.action)

    def test_等待变身面板时不合成不召唤(self) -> None:
        for ready in (False, True):
            engine, _ = _engine()
            _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
            battle = replace(_battle(None), can_afford_summon=True,
                             merge_pair=(0, 1), ready_prompt=ready)
            with self.subTest(ready=ready):
                self.assertIsNone(engine.step("BATTLE", 0.95, battle=battle))

    def test_变身等待超时后恢复召唤(self) -> None:
        engine, _ = _engine()
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        battle = replace(_battle(10), can_afford_summon=True)
        for _ in range(TRANSFORM_WAIT_FRAMES):
            self.assertIsNone(engine.step("BATTLE", 0.95, battle=battle))
        self.assertTrue(engine.session.transform_gave_up)
        self.assertEqual(ACTION_SUMMON, engine.step("BATTLE", 0.95, battle=battle).action)

    def test_准备阶段次数用完就照常铺场(self) -> None:
        engine, _ = _engine()
        engine.session.transforms_used = MAX_TRANSFORMS_PER_BATTLE
        battle = replace(_battle(10), can_afford_summon=True, ready_prompt=True)
        self.assertEqual(ACTION_SUMMON_FAST, engine.step("BATTLE", 0.95, battle=battle).action)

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
        """三个英雄、三张实机帧，**换了英雄、换了地图都要认得出**。

        原签名的两个「面板角」锚点框进了面板外的战场背景，只在取材那一局（死亡骑士）
        认得出；实机 2026-10-04 01:43 换成安妮就掉到 0.71／0.46，一局停死。天使那张
        是 10-02 同样没认出、被存进 `cache/未识别页面/` 的帧——它的类型标签是「辅助」
        不是「召唤」，所以类型标签也不能当锚点。
        """
        signatures = load_page_signatures()
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        for shot in _SHOTS:
            with self.subTest(shot=shot.name), Image.open(shot) as image:
                self.assertEqual(STATE, classifier.classify(image.convert("RGB")).state)

    def test_三张帧上都找得到变身术按钮(self) -> None:
        detector = TransformButtonDetector.build()
        for shot in _SHOTS:
            with self.subTest(shot=shot.name), Image.open(shot) as image:
                self.assertIsNotNone(detector.detect(image.convert("RGB")).button_point)

    def test_锚点只取面板自己的壳_不碰面板外(self) -> None:
        """面板左右外沿之外是战场，随地图变。锚点的横向范围必须落在面板里
        （x 0.04~0.96）——原签名的两个角锚点就是越过了这条线。"""
        for anchor in load_page_signatures()[STATE].anchors:
            with self.subTest(anchor=anchor.name):
                self.assertGreaterEqual(anchor.region.x, 0.04)
                self.assertLessEqual(anchor.region.x + anchor.region.width, 0.96)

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


class 详情页认不出时的保底Tests(unittest.TestCase):
    """实机 2026-10-04 01:43：点了三星安妮准备变身，详情面板弹出来了却认不出（签名的
    角锚点框进了面板外的战场背景，换个英雄就对不上），页面一直是 UNKNOWN，20 秒宽限后 `pause_unknown_state`，
    一局停在那儿。使用者拍板的保底：**认不出就点战场空白处**把面板关掉。签名已经修了，这条保底留着
    兜下一次（别的英雄、别的地图上还可能有没见过的版式）。

    口子开得很窄：只在「刚点了英雄准备变身」之后、连着 `TRANSFORM_UNKNOWN_FRAMES` 帧
    认不出时点**一次**，并放弃这一局的变身（面板认不出就找不到按钮，再点只会重演）。
    其余任何 UNKNOWN 画面照旧一下都不点。
    """

    def _点过英雄(self):
        engine, controller = _engine()
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        return engine, controller

    def test_点了英雄后认不出_点空白处关面板(self) -> None:
        from wechat_helper.page_signatures import UNKNOWN_STATE
        from wechat_helper.team_workflow import TRANSFORM_UNKNOWN_FRAMES

        engine, _ = self._点过英雄()
        intents = [engine.step(UNKNOWN_STATE, 0.0) for _ in range(TRANSFORM_UNKNOWN_FRAMES)]

        self.assertEqual([None] * (TRANSFORM_UNKNOWN_FRAMES - 1), intents[:-1])
        self.assertEqual(ACTION_CLOSE_HERO_DETAIL, intents[-1].action)
        self.assertEqual(UNKNOWN_STATE, intents[-1].state)

    def test_只点一次_并放弃这一局的变身(self) -> None:
        from wechat_helper.page_signatures import UNKNOWN_STATE

        engine, _ = self._点过英雄()
        intents = [engine.step(UNKNOWN_STATE, 0.0) for _ in range(6)]

        self.assertEqual(1, sum(1 for i in intents if i is not None and i.action == ACTION_CLOSE_HERO_DETAIL))
        self.assertTrue(engine.session.transform_gave_up)
        again = engine.step("BATTLE", 0.95, battle=_battle(10))
        self.assertTrue(again is None or again.action != ACTION_PICK_HERO)

    def test_没点过英雄时认不出照旧一下都不点(self) -> None:
        from wechat_helper.page_signatures import UNKNOWN_STATE

        engine, _ = _engine()
        engine.step("BATTLE", 0.95, battle=_battle(None))
        intents = [engine.step(UNKNOWN_STATE, 0.0) for _ in range(6)]
        self.assertNotIn(ACTION_CLOSE_HERO_DETAIL, [intent.action for intent in intents if intent])

    def test_宽限计时照旧_真卡死仍然暂停(self) -> None:
        """点了空白处之后要是还认不出（不是面板，是别的画面），宽限照常走、到点照样暂停。"""
        from wechat_helper.page_signatures import UNKNOWN_STATE

        时刻 = [0.0]
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6,
            slot_point=lambda index: (100 + index, 500), clock=lambda: 时刻[0],
            unknown_grace_seconds=20,
        )
        _ok(engine, engine.step("BATTLE", 0.95, battle=_battle(10)))
        for t in range(0, 25):
            时刻[0] = float(t)
            engine.step(UNKNOWN_STATE, 0.0)

        self.assertEqual("pause_unknown_state", controller.last_action)


class 门控只为空白处开口子Tests(unittest.TestCase):
    """执行层「UNKNOWN 一律不点」是总闸，这里只放行关详情面板那一下。"""

    def _executor(self):
        from wechat_helper.actions import ActionExecutor
        from wechat_helper.page_signatures import UNKNOWN_STATE

        controller = RuntimeController()
        controller.start()
        executor = ActionExecutor(
            controller=controller,
            click_points={ACTION_CLOSE_HERO_DETAIL: (300, 670), "召唤按钮": (400, 1000)},
            window_titles="永远的蔚蓝星球",
            find_window=lambda _t: 1,
            is_window_foreground=lambda _h: True,
            dry_run=True,
            min_confidence=0.6,
            cooldown_seconds=0.0,
        )
        executor.confirm_state(UNKNOWN_STATE, 7)
        return executor, UNKNOWN_STATE

    def _intent(self, action, state):
        from wechat_helper.actions import ActionIntent, ActionKind

        return ActionIntent(action=action, kind=ActionKind.CLICK, state=state,
                            state_version=7, confidence=0.0)

    def test_空白处在认不出的页面上放行(self) -> None:
        executor, UNKNOWN = self._executor()
        outcome = executor.execute(self._intent(ACTION_CLOSE_HERO_DETAIL, UNKNOWN))
        self.assertNotIn("REJECTED", outcome.name)

    def test_别的动作在认不出的页面上照旧拦(self) -> None:
        executor, UNKNOWN = self._executor()
        outcome = executor.execute(self._intent("召唤按钮", UNKNOWN))
        self.assertEqual(ActionOutcome.REJECTED_UNKNOWN_STATE, outcome)

    def test_放行名单就这一个_且与引擎用的是同一个名字(self) -> None:
        from wechat_helper.actions import UNKNOWN_STATE_SAFE_ACTIONS

        self.assertEqual(frozenset({ACTION_CLOSE_HERO_DETAIL, "未知页边缘空白"}), UNKNOWN_STATE_SAFE_ACTIONS)


class 保底经过_router_也交得出去Tests(unittest.TestCase):
    """runner 的顺序是 `router.step` → `confirm_state(router.current_state, router.state_version)`
    → `execute`。意图的标签必须与 router 报的一致，否则执行器判成 `rejected_stale_intent`。"""

    def test_router_交出保底意图且标签对得上(self) -> None:
        from wechat_helper.page_signatures import UNKNOWN_STATE
        from tests.test_engine_router import _router

        router, _ = _router(coop_enabled=True, team_mode=TeamMode.MEMBER_JOIN)
        router._team._slot_point = lambda index: (100 + index, 500)
        _ok(router._team, router.step("BATTLE", 0.95, battle=_battle(10)))

        intents = [router.step(UNKNOWN_STATE, 0.0) for _ in range(2)]
        保底 = intents[-1]

        self.assertEqual(ACTION_CLOSE_HERO_DETAIL, 保底.action)
        self.assertEqual((保底.state, 保底.state_version),
                         (router.current_state, router.state_version))
