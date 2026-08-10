# -*- coding: utf-8 -*-
"""合作券不够就别再当队长了——纯逻辑，不含任何图像识别。

三条规则都是使用者拍板的（2026-08-10）：

- **少于 1 张就算不够**。一局扣 1 张（「挑战」按钮上印着 `🎫 1`），这是游戏
  规则不是个人打法，所以写死成常量、不进配置（与「4 星不可合成」同类）。
- **读不出来算不够**，与体力那条方向**相反**。体力读不出按「够用」处理是因为
  最多白点一次匹配；这边判错的代价是白招一场队友、耗掉别人的时间，而退路
  （改当队员）本身没有损失。
- **本次运行内不再当队长**，重启才恢复。

## 为什么要连续两帧确认

「读不出＝不够」乘上「本次运行不再当队长」，等于**一次误读就把整晚锁死在队员
模式**。连续帧确认是这个项目反复用的手法（僵局破例 3 帧、页面识别、难度列表
拖不动 3 帧），代价只是多等一帧，而那一帧什么都不会发生。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.ticket_policy import (
    CAPTAIN_TICKET_COST,
    DEMOTE_CONFIRM_FRAMES,
    CaptainTicketGate,
)


class 游戏规则Tests(unittest.TestCase):
    def test_一局扣一张(self):
        """写死成常量而不是配置：这是游戏规则，多一项配置就多一处能配错。"""
        self.assertEqual(CAPTAIN_TICKET_COST, 1)


class 判够不够Tests(unittest.TestCase):
    def _gate(self):
        return CaptainTicketGate()

    def test_票足时不拦(self):
        gate = self._gate()

        for _ in range(10):
            gate.observe(29)

        self.assertFalse(gate.barred)

    def test_只剩一张仍然够打一局(self):
        gate = self._gate()

        for _ in range(DEMOTE_CONFIRM_FRAMES):
            gate.observe(1)

        self.assertFalse(gate.barred)

    def test_零张连着两帧就不当队长了(self):
        gate = self._gate()

        for _ in range(DEMOTE_CONFIRM_FRAMES):
            gate.observe(0)

        self.assertTrue(gate.barred)

    def test_一帧不够还不算(self):
        """一次误读不该把整晚锁死。"""
        gate = self._gate()

        gate.observe(0)

        self.assertFalse(gate.barred)

    def test_读不出算不够(self):
        gate = self._gate()

        for _ in range(DEMOTE_CONFIRM_FRAMES):
            gate.observe(None)

        self.assertTrue(gate.barred)

    def test_中间夹一帧够的就重新数(self):
        """连续才算数——不连续说明那一帧多半是读错了。"""
        gate = self._gate()

        gate.observe(0)
        gate.observe(29)
        gate.observe(0)

        self.assertFalse(gate.barred)


class 降级不可逆Tests(unittest.TestCase):
    """使用者要的是「本次运行不再执行队长邀请」。

    票券会随时间恢复，若判据来回翻，程序会在两条路线之间反复横跳，而换路线
    要整套换角色设置（合成规则、技能顺序、坐骑波次），横跳的代价远大于少打
    几局队长。重启即恢复，那是明确的人工动作。
    """

    def test_降级之后票券恢复了也不回去(self):
        gate = CaptainTicketGate()
        for _ in range(DEMOTE_CONFIRM_FRAMES):
            gate.observe(0)

        for _ in range(10):
            gate.observe(30)

        self.assertTrue(gate.barred)


if __name__ == "__main__":
    unittest.main()
