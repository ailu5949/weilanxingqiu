# -*- coding: utf-8 -*-
"""工会任务：领任务奖励、每日捐献、美人鱼砍价（使用者 2026-10-05）。"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper import guild_workflow as gu
from wechat_helper.guild_detector import GuildBargainSnapshot, GuildTasksSnapshot


def _意图(action: str, state: str = "GUILD_HOME", confidence: float = 0.95) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=1, confidence=confidence
    )


class _计数器:
    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1


def _流程(*, 任务=True, 捐献=True, 砍价=True, 任务计数=None, 捐献计数=None, 砍价计数=None):
    流 = gu.GuildFlow(
        claim_tasks=任务, donate=捐献, bargain=砍价,
        tasks_progress=任务计数 or _计数器(),
        donate_progress=捐献计数 or _计数器(),
        bargain_progress=砍价计数 or _计数器(),
    )
    流.start_round()
    return 流


class 待做Tests(unittest.TestCase):
    def test_开着就该去(self):
        self.assertTrue(_流程().pending)

    def test_都关着就不去(self):
        self.assertFalse(_流程(任务=False, 捐献=False, 砍价=False).pending)

    def test_今天做过捐献砍价_重启仍要复查任务奖励(self):
        self.assertTrue(
            _流程(任务计数=_计数器(1), 捐献计数=_计数器(1), 砍价计数=_计数器(1)).pending
        )

    def test_只做过一样_还要去做别的(self):
        self.assertTrue(_流程(任务计数=_计数器(1)).pending)


class 公会任务奖励Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(捐献=False, 砍价=False, 任务计数=self.计数)

    def _走(self, state, **kw):
        return self.flow.step(state, 0.95, _意图, **kw)

    def _点成(self, action, state="GUILD_TASKS"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_公会页面上点公会任务(self):
        self.assertEqual(gu.ACTION_OPEN_TASKS, self._走("GUILD_HOME").action)

    def test_只点金黄的领取_不点青绿的前往(self):
        """**点错是有后果的**：「前往」会跳到别的页面去（打公会 BOSS、洗装备……），
        而这条支线只想领奖。"""
        快照 = GuildTasksSnapshot(claimable=(False, True, False, False))

        self.assertEqual(gu.ACTION_CLAIM_ROWS[1], self._走("GUILD_TASKS", tasks=快照).action)

    def test_没有可领的就去点三个宝箱(self):
        没得领 = GuildTasksSnapshot(claimable=(False,) * 4)

        for i in range(3):
            意 = self._走("GUILD_TASKS", tasks=没得领)
            self.assertEqual(gu.ACTION_CLAIM_CHESTS[i], 意.action)
            self._点成(意.action)

    def test_宝箱点完就关窗_并记当天(self):
        没得领 = GuildTasksSnapshot(claimable=(False,) * 4)
        for _ in range(3):
            self._点成(self._走("GUILD_TASKS", tasks=没得领).action)

        self.assertEqual(gu.ACTION_CLOSE_TASKS, self._走("GUILD_TASKS", tasks=没得领).action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出就不点(self):
        """读不出那一行是哪张脸时**什么都不点**——盲点可能点到「前往」。"""
        读不出 = GuildTasksSnapshot(claimable=(None,) * 4)

        意 = self._走("GUILD_TASKS", tasks=读不出)
        self.assertIn(意.action, gu.ACTION_CLAIM_CHESTS)

    def test_没有快照时也不点领取(self):
        意 = self._走("GUILD_TASKS")
        self.assertNotIn(意.action, gu.ACTION_CLAIM_ROWS)


class 每日捐献Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(任务=False, 砍价=False, 捐献计数=self.计数)

    def _走(self):
        return self.flow.step("GUILD_DONATE", 0.95, _意图)

    def _点成(self, action):
        self.flow.notify(_意图(action, "GUILD_DONATE"), ActionOutcome.EXECUTED)

    def test_先点免费(self):
        self.assertEqual(gu.ACTION_DONATE_FREE, self._走().action)

    def test_免费之后点两次钻石(self):
        """使用者 2026-10-05 拍板「免费 + 钻石两次都点」。"""
        self._点成(gu.ACTION_DONATE_FREE)

        for _ in range(gu.GEM_DONATIONS):
            意 = self._走()
            self.assertEqual(gu.ACTION_DONATE_GEM, 意.action)
            self._点成(意.action)

        self.assertEqual(gu.ACTION_CLOSE_DONATE, self._走().action)
        self.assertEqual(1, self.计数.completed)

    def test_钻石次数写死成两次(self):
        """**自动花钻石的地方不做成可调**：调大一次就是每天多烧钻石，
        而那种配置项没人会去复查。"""
        self.assertEqual(2, gu.GEM_DONATIONS)


class 美人鱼砍价Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(任务=False, 捐献=False, 砍价计数=self.计数)

    def _走(self, **kw):
        return self.flow.step("GUILD_BARGAIN", 0.95, _意图, **kw)

    def test_能砍就砍(self):
        意 = self._走(bargain=GuildBargainSnapshot(can_bargain=True))
        self.assertEqual(gu.ACTION_BARGAIN, 意.action)

    def test_砍完就记当天_不回头看按钮(self):
        self.flow.notify(_意图(gu.ACTION_BARGAIN, "GUILD_BARGAIN"), ActionOutcome.EXECUTED)

        self.assertEqual(1, self.计数.completed)

    def test_按钮是我要购买就走人_并记当天(self):
        意 = self._走(bargain=GuildBargainSnapshot(can_bargain=False))

        self.assertEqual(gu.ACTION_BARGAIN_BACK, 意.action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出就走人_但不记当天(self):
        意 = self._走(bargain=GuildBargainSnapshot(can_bargain=None))

        self.assertEqual(gu.ACTION_BARGAIN_BACK, 意.action)
        self.assertEqual(0, self.计数.completed)


class 禁令Tests(unittest.TestCase):
    def test_我要购买连动作名都没有(self):
        """使用者拍板：砍完直接返回，不点「我要购买」。"""
        with open(gu.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn('"我要购买"', 源)

    def test_不点前往(self):
        with open(gu.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn('"公会任务前往', 源)


class 收尾Tests(unittest.TestCase):
    def test_三样都做完就退回领地页(self):
        流 = _流程(任务=False, 捐献计数=_计数器(1), 砍价计数=_计数器(1))

        意 = 流.step("GUILD_HOME", 0.95, _意图)
        self.assertEqual(gu.ACTION_LEAVE_GUILD, 意.action)
        self.assertTrue(流.finished)

    def test_点满预算就收手(self):
        流 = _流程()
        for _ in range(gu.MAX_GUILD_ACTIONS):
            流.notify(_意图(gu.ACTION_DONATE_GEM, "GUILD_DONATE"), ActionOutcome.EXECUTED)

        self.assertEqual(
            gu.ACTION_CLOSE_DONATE, 流.step("GUILD_DONATE", 0.95, _意图).action
        )
        self.assertFalse(流.pending)

    def test_没登记坐标就收手(self):
        流 = _流程()
        流.notify(_意图(gu.ACTION_OPEN_TASKS), ActionOutcome.REJECTED_UNREGISTERED_ACTION)

        self.assertFalse(流.pending)

    def test_不做的时候站在这些页上照样要退出去(self):
        流 = _流程(任务=False, 捐献=False, 砍价=False)
        for state, 应 in (
            ("GUILD_TASKS", gu.ACTION_CLOSE_TASKS),
            ("GUILD_DONATE", gu.ACTION_CLOSE_DONATE),
            ("GUILD_BARGAIN", gu.ACTION_BARGAIN_BACK),
            ("GUILD_REWARD", gu.ACTION_REWARD_BLANK),
        ):
            with self.subTest(页=state):
                self.assertEqual(应, 流.step(state, 0.95, _意图).action)

    def test_别的页面一步都不走(self):
        self.assertIsNone(_流程().step("MAIN_CITY", 0.95, _意图))

    def test_每一页都有退法(self):
        self.assertEqual(gu.GUILD_STATES, set(gu.ESCAPE_ACTIONS))


if __name__ == "__main__":
    unittest.main()
