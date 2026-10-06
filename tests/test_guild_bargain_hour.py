# -*- coding: utf-8 -*-
"""美人鱼砍价的「几点以后才砍」（使用者 2026-10-06）。

使用者的原话：「美人鱼砍价开关后面，增加一个时间选择：每日几点后购买，有：立即购买
/1点/2点…/24点 这些选项，选一个，如果当前任何日常任务执行到此时间点或者之后，
且这个美人鱼砍价后一直没有购买过，则立即购买，记录每日仅购买一次。」

为什么要这个：砍价是**公会里所有人一起砍**，砍得越晚、别人砍过的越多，价格越低。
所以使用者想把自己这一刀留到晚上再砍。

**判据是「当前时刻 ≥ 设定的那个点」**，不是「正好在那个点」——挂机程序不保证那一刻
恰好在跑，错过就再也不砍了。到点之后的任何一轮日常任务都会把它做掉，每天仍只做一次
（跨天清零那份 `DailyProgress` 本来就管着）。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.guild_policy import BARGAIN_NOW, bargain_due


class 到点没有Tests(unittest.TestCase):
    def test_立即购买任何时候都算到点(self):
        for 时 in (0, 7, 13, 23):
            with self.subTest(现在=时):
                self.assertTrue(bargain_due(BARGAIN_NOW, now_hour=时))

    def test_不到点就不砍(self):
        self.assertFalse(bargain_due(20, now_hour=19))

    def test_正好到点就砍(self):
        self.assertTrue(bargain_due(20, now_hour=20))

    def test_过了点也砍(self):
        """**不是「正好在那个点」**：挂机程序不保证那一刻恰好在跑，
        按「正好」判的话错过一次就一整天不砍了。"""
        self.assertTrue(bargain_due(20, now_hour=23))

    def test_二十四点等于当天最后一小时(self):
        """选单里给到「24点」，而一天只有 0~23 点。24 当成 23 处理——
        **不能当成第二天的 0 点**，那会变成「今天永远不砍」。"""
        self.assertFalse(bargain_due(24, now_hour=22))
        self.assertTrue(bargain_due(24, now_hour=23))


class 取值范围Tests(unittest.TestCase):
    def test_立即购买是零(self):
        self.assertEqual(0, BARGAIN_NOW)

    def test_配置读得出来(self):
        from wechat_helper.config import ConfigError, _parse_guild

        g = _parse_guild({"领取任务奖励": False, "每日捐献": False, "美人鱼砍价": True,
                          "砍价时间": 20})
        self.assertEqual(20, g.bargain_after_hour)

        with self.assertRaises(ConfigError):
            _parse_guild({"领取任务奖励": False, "每日捐献": False, "美人鱼砍价": True,
                          "砍价时间": 25})

    def test_这一项可缺省_缺了就是立即购买(self):
        from wechat_helper.config import _parse_guild

        g = _parse_guild({"领取任务奖励": False, "每日捐献": False, "美人鱼砍价": True})
        self.assertEqual(BARGAIN_NOW, g.bargain_after_hour)


class 接进流程Tests(unittest.TestCase):
    def _流程(self, 时间, now_hour):
        from wechat_helper import guild_workflow as gu

        class _计数器:
            completed = 0

            def record_completed(self):
                self.completed += 1

        流 = gu.GuildFlow(
            claim_tasks=False, donate=False, bargain=True,
            bargain_progress=_计数器(),
            bargain_after_hour=时间,
            now_hour=lambda: now_hour,
        )
        流.start_round()
        return 流

    def test_没到点这一轮就不去砍(self):
        self.assertFalse(self._流程(20, 19).pending)

    def test_到点了就去砍(self):
        self.assertTrue(self._流程(20, 20).pending)

    def test_立即购买照旧(self):
        self.assertTrue(self._流程(0, 3).pending)


if __name__ == "__main__":
    unittest.main()
