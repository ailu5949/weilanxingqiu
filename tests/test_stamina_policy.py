# -*- coding: utf-8 -*-
"""体力门槛的纯逻辑：够就打，不够只做日常。

游戏事实（使用者 2026-08-07 给出）：每局 20 点，领双倍额外再要 20 点（合计
40），每 6 分钟自动恢复 1 点，数字显示在顶栏那个鸡腿图标后面。

三档判定：

    ≥ 40      打，照配置领双倍
    20 ~ 39   **照常打**，这一局跳过双倍
    < 20      不匹配，只做日常

**中间那一档是关键**：体力不足以领双倍时不该连副本也不打——20 点就能打一局，
凭什么因为领不了双倍而整局放弃。

体力数字**只在合作模式那四页读得出**（COOP_IDLE / TEAM_LOBBY_EMPTY /
TEAM_READY / MEMBER_WAITING，实测 13/13），而队员点「加入」是在招募频道，
那一页读不到——所以读数必须跨页记住，并按恢复速度往上补估。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.stamina_policy import (
    RECOVER_SECONDS_PER_POINT,
    STAMINA_PER_BATTLE,
    STAMINA_PER_DOUBLE_REWARD,
    StaminaTracker,
    StaminaVerdict,
)


class 游戏事实Tests(unittest.TestCase):
    """这三个数是游戏规则，不是个人打法——写死成常量，不进配置。"""

    def test_三个常量(self):
        self.assertEqual(STAMINA_PER_BATTLE, 20)
        self.assertEqual(STAMINA_PER_DOUBLE_REWARD, 20)
        self.assertEqual(RECOVER_SECONDS_PER_POINT, 360)


class 三档判定Tests(unittest.TestCase):
    def _verdict(self, points: int) -> StaminaVerdict:
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(points)
        return tracker.verdict()

    def test_够领双倍时两样都做(self):
        got = self._verdict(40)

        self.assertTrue(got.can_match)
        self.assertTrue(got.can_claim_double)

    def test_只够打一局时照常打但跳过双倍(self):
        """这一档最容易写错成「不够 40 就不打」，那会让 20~39 整段停摆。"""
        for points in (20, 25, 39):
            with self.subTest(体力=points):
                got = self._verdict(points)

                self.assertTrue(got.can_match, "20 点就能打一局，不该整局放弃")
                self.assertFalse(got.can_claim_double)

    def test_不够一局就不匹配(self):
        for points in (0, 1, 19):
            with self.subTest(体力=points):
                got = self._verdict(points)

                self.assertFalse(got.can_match)
                self.assertFalse(got.can_claim_double)


class 读不出来当作够用Tests(unittest.TestCase):
    """使用者拍板：合作那四页实测 13/13 都读得出，读不出属罕见。

    判成「不够」会让程序**彻底不打副本**，代价远大于白点一次匹配，何况游戏
    那边本来就会拦住体力不足的开局。与「钻石读不出就一个都不买」方向相反，
    因为那边花掉的是不可逆的硬通货，这边最多白点一下。
    """

    def test_一次都没读到时放行(self):
        got = StaminaTracker(clock=lambda: 0.0).verdict()

        self.assertTrue(got.can_match)
        self.assertTrue(got.can_claim_double)
        self.assertIsNone(got.points)

    def test_读不出来不会覆盖上一次的读数(self):
        clock = _Clock()
        tracker = StaminaTracker(clock=clock)
        tracker.observe(10)

        tracker.observe(None)

        self.assertEqual(tracker.verdict().points, 10)
        self.assertFalse(tracker.verdict().can_match)


class _Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class 恢复估算Tests(unittest.TestCase):
    """每 6 分钟 1 点。**只往上补，不往下减**——恢复是游戏自己做的，确定发生；
    消耗则由本程序发起，当场记账，不必靠估。
    """

    def test_过了六分钟就多一点(self):
        clock = _Clock()
        tracker = StaminaTracker(clock=clock)
        tracker.observe(10)

        clock.advance(RECOVER_SECONDS_PER_POINT)

        self.assertEqual(tracker.verdict().points, 11)

    def test_不满六分钟不算(self):
        clock = _Clock()
        tracker = StaminaTracker(clock=clock)
        tracker.observe(10)

        clock.advance(RECOVER_SECONDS_PER_POINT - 1)

        self.assertEqual(tracker.verdict().points, 10)

    def test_攒够了就能打(self):
        clock = _Clock()
        tracker = StaminaTracker(clock=clock)
        tracker.observe(19)
        self.assertFalse(tracker.verdict().can_match)

        clock.advance(RECOVER_SECONDS_PER_POINT)

        self.assertTrue(tracker.verdict().can_match)

    def test_新读数把估算清掉(self):
        """真数一到就以真数为准，别再拿旧的估。"""
        clock = _Clock()
        tracker = StaminaTracker(clock=clock)
        tracker.observe(10)
        clock.advance(RECOVER_SECONDS_PER_POINT * 5)

        tracker.observe(3)

        self.assertEqual(tracker.verdict().points, 3)


class 还要等多久Tests(unittest.TestCase):
    """日志要说得出「还差多少、大概还要多久」，否则人只看到程序不动。"""

    def test_差多少点就等多少个六分钟(self):
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(14)

        got = tracker.verdict()

        self.assertEqual(got.missing, 6)
        self.assertEqual(got.wait_seconds, 6 * RECOVER_SECONDS_PER_POINT)

    def test_够了就不用等(self):
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(50)

        got = tracker.verdict()

        self.assertEqual(got.missing, 0)
        self.assertEqual(got.wait_seconds, 0)

    def test_没读到过时说不出还要等多久(self):
        got = StaminaTracker(clock=lambda: 0.0).verdict()

        self.assertEqual(got.missing, 0)
        self.assertEqual(got.wait_seconds, 0)


class 开局记一笔Tests(unittest.TestCase):
    """开局那一下的消耗当场记账，别等下一次读数。

    队员进战斗后要过好几分钟才会再经过读得到体力的页面，中间如果按旧读数
    判断，会以为还够、又去抢一局。
    """

    def test_打一局扣二十(self):
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(45)

        tracker.spend_battle(claimed_double=False)

        self.assertEqual(tracker.verdict().points, 25)

    def test_领了双倍再扣二十(self):
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(45)

        tracker.spend_battle(claimed_double=True)

        self.assertEqual(tracker.verdict().points, 5)

    def test_没读到过就不记账(self):
        """没有基数可减，凭空记账等于编一个数出来。"""
        tracker = StaminaTracker(clock=lambda: 0.0)

        tracker.spend_battle(claimed_double=False)

        self.assertIsNone(tracker.verdict().points)
        self.assertTrue(tracker.verdict().can_match)

    def test_不会扣成负数(self):
        tracker = StaminaTracker(clock=lambda: 0.0)
        tracker.observe(5)

        tracker.spend_battle(claimed_double=True)

        self.assertEqual(tracker.verdict().points, 0)


if __name__ == "__main__":
    unittest.main()
