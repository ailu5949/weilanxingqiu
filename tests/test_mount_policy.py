# -*- coding: utf-8 -*-
"""``wechat_helper.policy.mount_policy``：坐骑技能在第几波放。

游戏规则（使用者确认）决定了这一层可以非常薄：

- 四个坐骑技能的**顺序在「国王皮肤设置」里就定死了**，战斗中改不了；
- **用掉第一个，第二个的图标才会出现**，所以屏幕上任何时刻最多只有一个图标。

于是「现在该不该放」只需要看两件事：**现在露出来的是哪个技能**、**现在第几波**。
不需要记「已经放了几个」——那个数会在中途接管（程序启动或 F8 恢复时人已经在
战斗里）从 0 起算，而屏幕上那个图标从来不会骗人。这与「已解锁格数取自视觉识别
而不是按召唤次数推算」是同一条。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.mount_policy import MountSnapshot, should_release


class MountReleaseTests(unittest.TestCase):
    _PLAN = {"幽冥践踏": 3, "喜从天降": 5}

    def test_releases_when_the_planned_wave_has_arrived(self):
        snapshot = MountSnapshot(skill="幽冥践踏", wave=3)

        self.assertTrue(should_release(snapshot, self._PLAN))

    def test_holds_before_the_planned_wave(self):
        snapshot = MountSnapshot(skill="幽冥践踏", wave=2)

        self.assertFalse(should_release(snapshot, self._PLAN))

    def test_releases_late_rather_than_never(self):
        """错过了配置的那一波就立刻放，不是"这一波过了就作废"。

        中途接管很常见（程序启动时人已经在战斗里），此时配的波次可能早就过去了。
        作废的话这一局四个技能一个都不会放，而技能不放就是纯粹的浪费——它不占
        任何资源，晚放也比不放强。
        """
        snapshot = MountSnapshot(skill="幽冥践踏", wave=9)

        self.assertTrue(should_release(snapshot, self._PLAN))

    def test_a_skill_left_out_of_the_plan_is_never_released(self):
        """没配 = 不放。**不是**"没配就随便放"——留着不放是使用者的合法选择。"""
        snapshot = MountSnapshot(skill="仙人天降", wave=99)

        self.assertFalse(should_release(snapshot, self._PLAN))

    def test_nothing_to_do_when_no_icon_is_showing(self):
        """四个都放完了，或者这个账号还没有坐骑——图标区域空着。"""
        self.assertFalse(should_release(MountSnapshot(skill=None, wave=7), self._PLAN))

    def test_never_releases_when_the_wave_cannot_be_read(self):
        """读不出波次就不放。

        与「钻石读不出就一个都不买」同一条：判据失效时的默认动作必须是**不动**。
        放早了这一局就没得放了（技能一局只有一次），而不放只是少一次收益。
        """
        self.assertFalse(
            should_release(MountSnapshot(skill="幽冥践踏", wave=None), self._PLAN)
        )

    def test_an_empty_plan_disables_the_feature(self):
        """一条都没配 = 整个功能不启用，与「一层都不勾 = 不限难度」不同。

        这里没有"空配置另有含义"的余地：坐骑技能是主动放的，不放就是不放。
        """
        self.assertFalse(should_release(MountSnapshot(skill="幽冥践踏", wave=9), {}))


if __name__ == "__main__":
    unittest.main()
