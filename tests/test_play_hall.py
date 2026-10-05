# -*- coding: utf-8 -*-
"""玩法大厅两条支线：星球矿场扫荡、遗迹夺宝扫荡（使用者 2026-10-05）。

路线：领地页 →「玩法大厅」→ 两张卡 → 各自的页面 → 扫荡 → 确认 →「恭喜获得」→ 返回。

使用者拍板的四条：
- 星球矿场**扫到剩余次数为 0**，**绝不点那颗买次数的「+」**（花钻石）；
- **不管层数**，进去停在哪层就扫哪层（弹框里本来也只有「扫荡上一层」一个选项）；
- 遗迹夺宝**每天扫一次就够**，按钮变成「挑战」就说明扫过了，直接返回；
- 两样都**每天一次**，做过当天不再做（跨天清零）。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper import play_hall_workflow as ph
from wechat_helper.play_hall_detector import PlanetMineSnapshot, RelicSnapshot


def _意图(action: str, state: str = "PLANET_MINE", confidence: float = 0.95) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=1, confidence=confidence
    )


class _计数器:
    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1


def _流程(*, 矿场=True, 遗迹=True, 矿场计数=None, 遗迹计数=None):
    流 = ph.PlayHallFlow(
        planet_mine=矿场, relic_hunt=遗迹,
        planet_progress=矿场计数 or _计数器(), relic_progress=遗迹计数 or _计数器(),
    )
    流.start_round()
    return 流


class 待做Tests(unittest.TestCase):
    def test_两样都开着就该去(self):
        self.assertTrue(_流程().pending)

    def test_两样都关着就不去(self):
        self.assertFalse(_流程(矿场=False, 遗迹=False).pending)

    def test_只开一样也要去(self):
        self.assertTrue(_流程(矿场=False).pending)
        self.assertTrue(_流程(遗迹=False).pending)

    def test_今天两样都做过了就不去(self):
        self.assertFalse(
            _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1)).pending
        )

    def test_今天只做过一样_还要去做另一样(self):
        self.assertTrue(_流程(矿场计数=_计数器(1)).pending)


class 星球矿场Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(遗迹=False, 矿场计数=self.计数)

    def _走(self, state, **kw):
        return self.flow.step(state, 0.95, _意图, **kw)

    def _点成(self, action, state="PLANET_MINE"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_大厅上点星球矿场那张卡(self):
        self.assertEqual(ph.ACTION_OPEN_PLANET_MINE, self._走("PLAY_HALL").action)

    def test_还有次数就点扫荡(self):
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=True))
        self.assertEqual(ph.ACTION_PLANET_SWEEP, 意.action)

    def test_弹框里点扫荡上一层(self):
        self.assertEqual(
            ph.ACTION_PLANET_SWEEP_CONFIRM, self._走("PLANET_MINE_SWEEP_PROMPT").action
        )

    def test_次数用光就走人_并记进当天(self):
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=False))

        self.assertEqual(ph.ACTION_PLANET_BACK, 意.action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出次数也走人_但不记当天(self):
        """**读不出与「没次数」要分开**：一个该去补素材，一个是真扫完了。
        记进当天的话，一次读不出就会把今天剩下的次数整个丢掉。"""
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=None))

        self.assertEqual(ph.ACTION_PLANET_BACK, 意.action)
        self.assertEqual(0, self.计数.completed)

    def test_没有快照也走人(self):
        self.assertEqual(ph.ACTION_PLANET_BACK, self._走("PLANET_MINE").action)

    def test_绝不点那颗买次数的加号(self):
        """它花钻石。与「投降」「本次登录不再提醒」同一条：**连坐标都不存在**。"""
        with open(ph.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn("买次数", 源.split('"""', 2)[-1])

    def test_扫完一次回到页面_还有次数就接着扫(self):
        self._点成(ph.ACTION_PLANET_SWEEP_CONFIRM, "PLANET_MINE_SWEEP_PROMPT")
        self._点成(ph.ACTION_REWARD_BLANK, "MINE_PURCHASE_REWARD")

        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=True))
        self.assertEqual(ph.ACTION_PLANET_SWEEP, 意.action)


class 遗迹夺宝Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(矿场=False, 遗迹计数=self.计数)

    def _走(self, state, **kw):
        return self.flow.step(state, 0.95, _意图, **kw)

    def _点成(self, action, state="RELIC_HUNT"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_大厅上点遗迹夺宝那张卡(self):
        self.assertEqual(ph.ACTION_OPEN_RELIC, self._走("PLAY_HALL").action)

    def test_按钮是扫荡就点它(self):
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=True))
        self.assertEqual(ph.ACTION_RELIC_SWEEP, 意.action)

    def test_确认框点确定(self):
        self.assertEqual(ph.ACTION_RELIC_CONFIRM, self._走("RELIC_SWEEP_PROMPT").action)

    def test_奖励页点空白处(self):
        self.assertEqual(ph.ACTION_RELIC_REWARD_BLANK, self._走("RELIC_REWARD").action)

    def test_按钮变成挑战说明扫过了_走人并记当天(self):
        """**不继续挑战**（使用者拍板）：那要真打一局，而这条支线只为每日任务。"""
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=False))

        self.assertEqual(ph.ACTION_RELIC_BACK, 意.action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出按钮也走人_但不记当天(self):
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=None))

        self.assertEqual(ph.ACTION_RELIC_BACK, 意.action)
        self.assertEqual(0, self.计数.completed)

    def test_扫完点掉奖励页就记当天(self):
        self._点成(ph.ACTION_RELIC_REWARD_BLANK, "RELIC_REWARD")

        self.assertEqual(1, self.计数.completed)


class 收尾Tests(unittest.TestCase):
    def test_两样都做完就关掉大厅(self):
        流 = _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1))
        self.assertEqual(ph.ACTION_CLOSE_HALL, 流.step("PLAY_HALL", 0.95, _意图).action)

    def test_关掉大厅就算这一趟做完(self):
        流 = _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1))
        流.notify(_意图(ph.ACTION_CLOSE_HALL, "PLAY_HALL"), ActionOutcome.EXECUTED)

        self.assertTrue(流.finished)

    def test_点满预算就收手(self):
        流 = _流程()
        for _ in range(ph.MAX_HALL_ACTIONS):
            流.notify(_意图(ph.ACTION_PLANET_SWEEP), ActionOutcome.EXECUTED)

        self.assertEqual(ph.ACTION_PLANET_BACK, 流.step("PLANET_MINE", 0.95, _意图).action)
        self.assertFalse(流.pending)

    def test_没登记坐标就收手(self):
        流 = _流程()
        流.notify(_意图(ph.ACTION_PLANET_SWEEP), ActionOutcome.REJECTED_UNREGISTERED_ACTION)

        self.assertFalse(流.pending)

    def test_不做的时候站在这些页上照样要退出去(self):
        """认得出、却没人管的页面是静默永久卡死。"""
        流 = _流程(矿场=False, 遗迹=False)
        for state, 应 in (
            ("PLAY_HALL", ph.ACTION_CLOSE_HALL),
            ("PLANET_MINE", ph.ACTION_PLANET_BACK),
            ("RELIC_HUNT", ph.ACTION_RELIC_BACK),
        ):
            with self.subTest(页=state):
                self.assertEqual(应, 流.step(state, 0.95, _意图).action)

    def test_别的页面一步都不走(self):
        self.assertIsNone(_流程().step("MAIN_CITY", 0.95, _意图))


class 接线Tests(unittest.TestCase):
    def test_六个新页面都归日常任务引擎管(self):
        from wechat_helper.daily_workflow import DAILY_STATES

        self.assertLessEqual(ph.HALL_STATES, DAILY_STATES)

    def test_每一页都有退法(self):
        self.assertEqual(ph.HALL_STATES, set(ph.ESCAPE_ACTIONS))


if __name__ == "__main__":
    unittest.main()


class 禁令Tests(unittest.TestCase):
    def test_买扫荡次数那颗加号连坐标都没登记(self):
        """它花钻石。与「投降」「本次登录不再提醒」同一条：不是「认了但不点」，
        是从一开始就没量过、没进 `regions.json`，物理上点不到。"""
        import json
        from pathlib import Path

        regions = json.loads(
            Path("config/regions.json").read_text(encoding="utf-8")
        )
        for 名 in regions:
            with self.subTest(动作=名):
                self.assertNotIn("买次数", 名)
                self.assertNotIn("星球矿场加号", 名)

    def test_遗迹夺宝不会去点挑战(self):
        """「挑战」要真打一局，而这条支线只为完成每日任务（使用者拍板）。"""
        with open(ph.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn('"遗迹夺宝挑战"', 源)
