# -*- coding: utf-8 -*-
"""机关技能：图标/血量识别（12-13 实拍三帧 + 同账号旧帧）与触发决策。"""
from __future__ import annotations

from pathlib import Path
import unittest

from PIL import Image

from wechat_helper.mechanism import MechanismDetector
from wechat_helper.policy.mechanism_policy import (
    CLOCK, DEFAULT_RULES, FIRE, MechanismPlan, MechanismRule, MechanismTracker,
)

SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"


def _read(name):
    return MechanismDetector.build().read(Image.open(SHOTS / name).convert("RGB"))


class 识别Tests(unittest.TestCase):
    def test_两个图标都亮着(self):
        r = _read("ScreenShot_2026-12-13_211344_420.png")
        self.assertTrue(r.clock_present and r.fire_present and r.fire_ready)
        self.assertGreater(r.wall_hp, 0.95)

    def test_爆燃冷却中不算可用(self):
        r = _read("ScreenShot_2026-12-13_211803_883.png")
        self.assertTrue(r.clock_present and r.fire_present)
        self.assertFalse(r.fire_ready)
        self.assertAlmostEqual(r.wall_hp, 25323 / 36610, delta=0.03)

    def test_时钟用掉后消失而爆燃位置不变(self):
        r = _read("wechat_2026-12-13_211855_413.png")
        self.assertFalse(r.clock_present)
        self.assertTrue(r.fire_present)
        self.assertEqual(r.fire_point, (47, 610))
        self.assertAlmostEqual(r.wall_hp, 26243 / 36610, delta=0.03)

    def test_没有机关的页面什么都读不出(self):
        r = _read("保卫宠物/本周Buff弹框.png")
        self.assertFalse(r.clock_present)


def _plan(**kw):
    return MechanismPlan(rules=dict(DEFAULT_RULES), **kw)


def _decide(t, tr, now, hp, fire=True, clock=True, plan=None):
    tr.observe(now, hp)
    return tr.decide(plan or _plan(), now, wall_hp=hp, fire_ready=fire, clock_present=clock)


class 决策Tests(unittest.TestCase):
    def test_开局保护期内不放(self):
        tr = MechanismTracker()
        self.assertIsNone(_decide(self, tr, 0, 0.5))
        self.assertIsNone(_decide(self, tr, 10, 0.5))
        self.assertEqual(_decide(self, tr, 25, 0.5)[0], CLOCK)

    def test_血满不放(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 1.0)
        self.assertIsNone(_decide(self, tr, 30, 1.0))

    def test_爆燃比时钟先到阈值(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 1.0)
        got = _decide(self, tr, 30, 0.9)
        self.assertEqual(got[0], FIRE)

    def test_时钟只放一次(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 1.0)
        self.assertEqual(_decide(self, tr, 30, 0.5)[0], CLOCK)
        tr.mark_released(CLOCK, 30)
        self.assertEqual(_decide(self, tr, 40, 0.5)[0], FIRE)

    def test_放出后间隔内不重复(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 1.0)
        self.assertEqual(_decide(self, tr, 30, 0.9)[0], FIRE)
        tr.mark_released(FIRE, 30)
        self.assertIsNone(_decide(self, tr, 31, 0.9, clock=False))

    def test_十秒内快速掉血触发(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 1.0)
        _decide(self, tr, 25, 1.0, fire=False, clock=False)
        got = _decide(self, tr, 30, 0.96, clock=False)
        self.assertEqual(got[0], FIRE)  # 掉 4% ≥ 3%

    def test_读不出血量不放(self):
        tr = MechanismTracker()
        tr.observe(0, None)
        self.assertIsNone(tr.decide(_plan(), 60, wall_hp=None, fire_ready=True, clock_present=True))

    def test_没配置就一个都不放(self):
        tr = MechanismTracker()
        _decide(self, tr, 0, 0.1, plan=MechanismPlan())
        self.assertIsNone(_decide(self, tr, 60, 0.1, plan=MechanismPlan()))


if __name__ == "__main__":
    unittest.main()


class 引擎接线Tests(unittest.TestCase):
    """`TeamWorkflowEngine` 里的那一步：血量够低才点图标，点完时钟不再点。"""

    def _engine(self, plan, clock):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamMode, TeamWorkflowEngine

        c = RuntimeController(); c.start()
        return TeamWorkflowEngine(
            controller=c, team_mode=TeamMode.MEMBER_JOIN, mechanism_plan=plan,
            slot_point=lambda i: (100 + i, 200), clock=clock,
        )

    def _battle(self, **kw):
        from wechat_helper.policy.battle_policy import BattleSnapshot
        base = dict(hero_count=6, unlocked_slots=8, occupied_slots=6, can_afford_summon=False,
                    can_afford_upgrade=False, min_heroes_on_board=5,
                    mech_clock_present=True, mech_fire_ready=True,
                    mech_clock_point=(47, 522), mech_fire_point=(47, 610))
        base.update(kw)
        return BattleSnapshot(**base)

    def test_血量低到阈值才点并且时钟只点一次(self):
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.team_workflow import ACTION_RELEASE_MECHANISM, ActionKind

        t = [0.0]
        e = self._engine(_plan(), lambda: t[0])
        e.step("BATTLE", 0.99, battle=self._battle(wall_hp=1.0))
        t[0] = 30
        self.assertIsNone(e.step("BATTLE", 0.99, battle=self._battle(wall_hp=1.0)))
        t[0] = 31
        got = e.step("BATTLE", 0.99, battle=self._battle(wall_hp=0.5))
        self.assertEqual(got.action, ACTION_RELEASE_MECHANISM)
        self.assertIs(got.kind, ActionKind.CLICK_AT)
        self.assertEqual(got.point, (47, 522))
        e.notify_result(got, ActionOutcome.EXECUTED)
        t[0] = 40
        nxt = e.step("BATTLE", 0.99, battle=self._battle(wall_hp=0.5))
        self.assertEqual(nxt.point, (47, 610))  # 时钟已放过，只剩爆燃

    def test_没配机关技能时战斗照常(self):
        e = self._engine(None, lambda: 100.0)
        e.step("BATTLE", 0.99, battle=self._battle(wall_hp=0.1))
        self.assertIsNone(e.step("BATTLE", 0.99, battle=self._battle(wall_hp=0.1)))


class 配置解析Tests(unittest.TestCase):
    def test_整节缺席等于不放(self):
        from wechat_helper.config import _parse_mechanism_plan
        self.assertFalse(_parse_mechanism_plan(None, "x").enabled())

    def test_正常解析与错误报出(self):
        from wechat_helper.config import ConfigError, _parse_mechanism_plan
        plan = _parse_mechanism_plan({"爆燃改装": {"城墙血量低于": 0.9}, "开局保护秒数": 5}, "x")
        self.assertEqual(plan.rules["爆燃改装"].hp_below, 0.9)
        self.assertEqual(plan.opening_guard, 5.0)
        for bad in ({"爆燃改装": {}}, {"爆燃改装": {"城墙血量低于": 2}}, {"定格时钟": 3}):
            with self.assertRaises(ConfigError):
                _parse_mechanism_plan(bad, "x")
