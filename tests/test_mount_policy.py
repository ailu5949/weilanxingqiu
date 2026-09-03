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


class 疏通队列Tests(unittest.TestCase):
    """**挡着别人就提前放掉**（使用者拍板 2026-08-28：「按波数从小到大释放」）。

    ## 为什么原样实现不了「按波数从小到大」

    游戏一次只给一个图标，用掉前一个后一个才出现，而顺序在「国王皮肤设置」里定死
    ——第 7 波那一刻，仙人天降的图标**根本不在屏幕上**，没有任何东西可点。所以
    「按波数排序释放」只能近似成：**当前这个挡着一个已经到点的技能时，就放掉它**，
    让队列往前走。

    实机 2026-08-26 与 08-28 连报两次：`仙人天降` 配第 7 波从没放出来，因为排在它
    前面的 `幽冥践踏` 配的是第 10 波。

    ## 代价说在明处

    挡路的那个会比它自己配的波次**更早**放掉。这个模块的既定取舍是「技能不占任何
    资源，晚放也比不放强」——那么早放同理，比「整局一个都放不出去」强。

    ## 为什么不需要知道队列顺序

    程序读不到「国王皮肤设置」里的顺序。但它不需要：**一个已经到点、却还没轮到
    露面的技能，只可能排在当前这个后面**（排在前面的话，轮到它时就已经放掉了）。
    所以判据只用「有没有别的技能已经到点」，与顺序无关。
    """

    def test_挡着到点的技能就提前放(self) -> None:
        放 = should_release(
            MountSnapshot(skill="幽冥践踏", wave=7),
            {"幽冥践踏": 10, "仙人天降": 7},
        )

        self.assertTrue(放, "仙人天降第 7 波已经到点，幽冥践踏挡着它")

    def test_别人也没到点就照旧等着(self) -> None:
        """这一条守住「不是见谁都提前放」。"""
        放 = should_release(
            MountSnapshot(skill="幽冥践踏", wave=6),
            {"幽冥践踏": 10, "仙人天降": 7},
        )

        self.assertFalse(放)

    def test_只配了自己时行为不变(self) -> None:
        """没有「别人」可挡，就该与这条规则上线之前逐字相同。"""
        self.assertFalse(should_release(MountSnapshot(skill="幽冥践踏", wave=7), {"幽冥践踏": 10}))
        self.assertTrue(should_release(MountSnapshot(skill="幽冥践踏", wave=10), {"幽冥践踏": 10}))

    def test_没配波次的技能仍然不放(self) -> None:
        """**它不在计划里就不该被点**——哪怕别人到点了。

        没配 = 使用者不想要它；为了给别人让路而点掉一个不想要的技能，是拿一次
        不可逆的释放去换，方向不对。这种情况该由日志点名（`_log_mount_hold`）。
        """
        放 = should_release(
            MountSnapshot(skill="雄鹦出击", wave=9),
            {"幽冥践踏": 10, "仙人天降": 7},
        )

        self.assertFalse(放)

    def test_读不出时仍然不放(self) -> None:
        self.assertFalse(should_release(MountSnapshot(skill=None, wave=9), {"仙人天降": 7}))
        self.assertFalse(should_release(MountSnapshot(skill="幽冥践踏", wave=None), {"仙人天降": 7}))


class 已经放过的不算数Tests(unittest.TestCase):
    """疏通只为**还没放过**的技能让路（使用者 2026-08-28 指出的副作用）。

    使用者本来就是按游戏顺序把波次从小到大配的（雄鹦4 → 喜从4 → 仙人7 → 幽冥10）。
    第一版的疏通规则只看「有没有别的技能到点」，不看它放没放过——于是第 4 波时
    雄鹦、喜从刚放完，规则却仍然认为「有到点的技能被挡着」，把**配第 7 波的仙人
    天降也一起提前放掉**。

    **递增配置下不该有任何提前放**：每个技能轮到自己时它的波次刚好到点。所以判据
    要加一条：那个到点的技能**这一局还没放过**。

    中途接管（程序启动时人已经在战斗里）没有这份记忆，最坏就是多疏通一次——
    与本模块「不记已经放了几个」的理由不冲突：这里记的是**发生过的事实**
    （我放过谁），不是**推算**出来的位置。
    """

    def test_到点的那个已经放过就不再提前放(self) -> None:
        放 = should_release(
            MountSnapshot(skill="仙人天降", wave=4),
            {"雄鹦出击": 4, "喜从天降": 4, "仙人天降": 7, "幽冥践踏": 10},
            released=("雄鹦出击", "喜从天降"),
        )

        self.assertFalse(放, "递增配置下不该有提前放")

    def test_还没放过的仍然要让路(self) -> None:
        放 = should_release(
            MountSnapshot(skill="幽冥践踏", wave=7),
            {"幽冥践踏": 10, "仙人天降": 7},
            released=("喜从天降",),
        )

        self.assertTrue(放, "仙人天降还没放过，幽冥践踏挡着它")

    def test_不传这份记忆时行为与上一版一致(self) -> None:
        """老调用方（没传 released 的）不该因为多了个参数就改行为。"""
        放 = should_release(
            MountSnapshot(skill="幽冥践踏", wave=7),
            {"幽冥践踏": 10, "仙人天降": 7},
        )

        self.assertTrue(放)


if __name__ == "__main__":
    unittest.main()
