# -*- coding: utf-8 -*-
"""坐骑技能接进战斗流程：`TeamWorkflowEngine._decide_battle` 里的那一步。

**排在合成/召唤/强化之前**。理由是坐骑技能与波次绑定而那三样不绑定：合成晚
一帧毫无损失（下一帧棋盘还是那样），而波次会走，配的是第 3 波、拖到第 5 波才
放就不是使用者要的东西了。反过来说，抢在前面的代价只是某一帧不合成。

点击坐标**由检测器现场量出**（`ActionKind.CLICK_AT`），不登记固定坐标——
图标位置实测有 ±2 像素抖动，而且这一格将来可能随界面调整挪位。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import BattleSnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_RELEASE_MOUNT,
    ActionKind,
    TeamMode,
    TeamWorkflowEngine,
)


def _engine(plan=None) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        mount_plan=plan if plan is not None else {"幽冥践踏": 3},
        # 合成要靠它把格位换成坐标；不接的话合成分支会暂停并返回 None，
        # 「没到波次时战斗决策照常」那条就测不出东西了。
        slot_point=lambda index: (100 + index, 200),
    )


def _battle(**overrides) -> BattleSnapshot:
    """一帧「没什么可做」的战斗快照：没得合成、钱也不够，免得别的规则抢戏。"""
    base = dict(
        hero_count=6,
        unlocked_slots=8,
        occupied_slots=6,
        can_afford_summon=False,
        can_afford_upgrade=False,
        min_heroes_on_board=5,
    )
    base.update(overrides)
    return BattleSnapshot(**base)


def _step(engine, battle):
    engine.step("BATTLE", 0.99, battle=battle)  # 先让状态机进入 BATTLE
    return engine.step("BATTLE", 0.99, battle=battle)


class MountReleaseInBattleTests(unittest.TestCase):
    def test_clicks_the_icon_when_the_planned_wave_arrives(self):
        intent = _step(
            _engine(),
            _battle(mount_skill="幽冥践踏", mount_point=(548, 609), wave=3),
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_RELEASE_MOUNT)
        self.assertIs(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (548, 609))

    def test_does_nothing_before_the_planned_wave(self):
        intent = _step(
            _engine(),
            _battle(mount_skill="幽冥践踏", mount_point=(548, 609), wave=2),
        )

        self.assertIsNone(intent)

    def test_mount_release_wins_over_merging(self):
        """有可合成组合时也先放技能——波次会走，棋盘不会。"""
        intent = _step(
            _engine(),
            _battle(
                merge_pair=(0, 1),
                mount_skill="幽冥践踏",
                mount_point=(548, 609),
                wave=3,
            ),
        )

        self.assertEqual(intent.action, ACTION_RELEASE_MOUNT)

    def test_battle_continues_normally_when_no_mount_is_due(self):
        """没到波次时战斗决策照常——这一步绝不能吞掉别的动作。"""
        intent = _step(
            _engine(),
            _battle(
                merge_pair=(0, 1),
                mount_skill="幽冥践踏",
                mount_point=(548, 609),
                wave=1,
            ),
        )

        self.assertIsNotNone(intent)
        self.assertNotEqual(intent.action, ACTION_RELEASE_MOUNT)

    def test_an_empty_plan_never_releases(self):
        intent = _step(
            _engine(plan={}),
            _battle(mount_skill="幽冥践踏", mount_point=(548, 609), wave=9),
        )

        self.assertIsNone(intent)

    def test_never_releases_without_a_click_point(self):
        """认出了技能却没有坐标 = 接线 bug。**盲点一下比不放危险得多**——
        落点可能在任何地方，而战斗页上到处都是能点的东西。"""
        intent = _step(
            _engine(),
            _battle(mount_skill="幽冥践踏", mount_point=None, wave=3),
        )

        self.assertIsNone(intent)

    def test_does_not_pause_the_run(self):
        """不放技能永远不是暂停的理由——它不影响这一局能不能打完。"""
        engine = _engine()
        _step(engine, _battle(mount_skill="幽冥践踏", mount_point=None, wave=None))

        self.assertIs(engine._controller.state, RuntimeState.RUNNING)


if __name__ == "__main__":
    unittest.main()
