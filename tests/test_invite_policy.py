# -*- coding: utf-8 -*-
"""接受战斗邀请的纯逻辑：这一帧要不要去接、接哪一条、什么时候放弃。

无图测试。视觉层只回答「挂件在不在、弹框里每条『接受』在哪」，
要不要点、点哪一个全在这里。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.invite_policy import (
    BLIND_STATES,
    InviteAction,
    InviteSnapshot,
    invites_apply,
    next_invite_action,
)


def _snapshot(**kwargs) -> InviteSnapshot:
    base = dict(widget_present=False, widget_point=None, accept_points=(), close_point=None)
    base.update(kwargs)
    return InviteSnapshot(**base)


def _有挂件() -> InviteSnapshot:
    return _snapshot(widget_present=True, widget_point=(460, 660))


def _弹框有两条() -> InviteSnapshot:
    return _snapshot(accept_points=((420, 265), (420, 428)), close_point=(520, 145))


class 什么时候完全不看邀请Tests(unittest.TestCase):
    def test_开关关着就不看(self):
        self.assertFalse(
            invites_apply(accept_enabled=False, coop_enabled=True, play_as_captain=False)
        )

    def test_合作模式整块关掉就不看(self):
        """接了就是在打合作副本，那与「关掉合作模式」矛盾。"""
        self.assertFalse(
            invites_apply(accept_enabled=True, coop_enabled=False, play_as_captain=False)
        )

    def test_当队长开着就完全不看(self):
        """队长优先，由使用者拍板。自己开着队还去接别人的邀请会把两条流程搅在一起。"""
        self.assertFalse(
            invites_apply(accept_enabled=True, coop_enabled=True, play_as_captain=True)
        )

    def test_三个条件都对才看(self):
        self.assertTrue(
            invites_apply(accept_enabled=True, coop_enabled=True, play_as_captain=False)
        )


class 哪些页面上不检测Tests(unittest.TestCase):
    """使用者说的那两类：战斗中的、已经匹配到队友的。

    这两类页面上离开等于白赔一张**已经扣掉**的挑战票。
    """

    def test_战斗中的页面全在名单里(self):
        for state in ("BATTLE", "BOSS_CHEST", "UPGRADE_SELECTION", "UPGRADE_BONUS_SELECTION"):
            with self.subTest(状态=state):
                self.assertIn(state, BLIND_STATES)

    def test_已匹配到队友的页面全在名单里(self):
        for state in ("TEAM_READY", "MEMBER_WAITING"):
            with self.subTest(状态=state):
                self.assertIn(state, BLIND_STATES)

    def test_这些页面上有挂件也不点(self):
        for state in sorted(BLIND_STATES):
            with self.subTest(状态=state):
                self.assertIsNone(
                    next_invite_action(state=state, snapshot=_有挂件(), attempts=0)
                )


class 认得出挂件就点它Tests(unittest.TestCase):
    def test_有挂件就去打开弹框(self):
        action = next_invite_action(state="HOME", snapshot=_有挂件(), attempts=0)

        self.assertIs(action, InviteAction.OPEN_DIALOG)

    def test_未知页面上也点(self):
        """一次有意的破例。

        挂件浮在任意非战斗页面上，而那些页面很多不在签名表里（活动页、商城、
        邮件……）。只在认得出的页面上检测，等于让功能在最常触发的场合完全不工作。
        破例是安全的，因为**点的依据是模板本身而不是坐标**——挂件模板在取材页
        1.000、在另外 12 张页面 ≤0.14。
        """
        action = next_invite_action(state="UNKNOWN", snapshot=_有挂件(), attempts=0)

        self.assertIs(action, InviteAction.OPEN_DIALOG)

    def test_没有挂件就什么都不做(self):
        self.assertIsNone(next_invite_action(state="HOME", snapshot=_snapshot(), attempts=0))

    def test_没有快照也不做(self):
        self.assertIsNone(next_invite_action(state="HOME", snapshot=None, attempts=0))


class 弹框里接第一条Tests(unittest.TestCase):
    """**一层都不勾 = 不限难度，接第一条**（这一组的快照都没配 `wanted_layers`）。

    与队员路线「勾了 `[]` 就是我要不限」同一条。按难度筛的那几条在
    `按难度挑一条Tests` 里。
    """

    def test_接列表里第一条(self):
        snapshot = _弹框有两条()

        action = next_invite_action(
            state="BATTLE_INVITE_DIALOG", snapshot=snapshot, attempts=0
        )

        self.assertIs(action, InviteAction.ACCEPT)

    def test_弹框里一条都没有就关掉(self):
        """空弹框停在那儿只会挡住别的流程。"""
        action = next_invite_action(
            state="BATTLE_INVITE_DIALOG",
            snapshot=_snapshot(close_point=(520, 145)),
            attempts=0,
        )

        self.assertIs(action, InviteAction.CLOSE)


class 点了没反应就放弃本轮Tests(unittest.TestCase):
    """队伍已满、邀请过期，或者挂件底下压着别的弹框。

    没有这道闸的表现是反复点同一个「接受」，或者点挂件 → 落在弹框外面把它关掉
    → 下一帧再点，永远循环。后者与 `MINE_HOME` 那一课同源：模板匹配对亮度线性
    变化免疫，被压暗的挂件照样能拿高分。
    """

    def test_接受点满次数就改成关掉(self):
        action = next_invite_action(
            state="BATTLE_INVITE_DIALOG", snapshot=_弹框有两条(), attempts=5
        )

        self.assertIs(action, InviteAction.CLOSE)

    def test_点挂件点满次数就停手(self):
        action = next_invite_action(state="HOME", snapshot=_有挂件(), attempts=5)

        self.assertIsNone(action)

    def test_上限可调(self):
        self.assertIs(
            next_invite_action(
                state="HOME", snapshot=_有挂件(), attempts=2, max_attempts=3
            ),
            InviteAction.OPEN_DIALOG,
        )
        self.assertIsNone(
            next_invite_action(
                state="HOME", snapshot=_有挂件(), attempts=3, max_attempts=3
            )
        )


class 打满局数就不接Tests(unittest.TestCase):
    """检查点在**点「接受」之前**，与队长路线（TEAM_READY 点挑战之前）对齐：
    都选在一局真正开始的那一刻。"""

    def test_打满了就不打开弹框(self):
        self.assertIsNone(
            next_invite_action(
                state="HOME", snapshot=_有挂件(), attempts=0, daily_limit_reached=True
            )
        )

    def test_打满了但弹框已经开着就关掉它(self):
        """已经点开了才发现打满——退出去，而不是把它晾在那儿挡路。"""
        action = next_invite_action(
            state="BATTLE_INVITE_DIALOG",
            snapshot=_弹框有两条(),
            attempts=0,
            daily_limit_reached=True,
        )

        self.assertIs(action, InviteAction.CLOSE)


class 按难度挑一条Tests(unittest.TestCase):
    """`pick_invite_row` 是纯函数，`next_invite_action` 与状态机都调它。

    **两处必须调同一个**：各算各的话，「判定接得了」与「点哪一条」会在筛选真
    生效的那天悄悄错位，而错位的结果正是「接了一条被筛掉的」。
    """

    @staticmethod
    def _弹框(层名):
        from wechat_helper.policy.invite_policy import InviteSnapshot

        return InviteSnapshot(
            accept_points=tuple((420, 265 + i * 163) for i in range(len(层名))),
            layers=tuple(层名),
            close_point=(520, 145),
        )

    def test_挑第一条合的(self):
        from wechat_helper.policy.invite_policy import pick_invite_row

        row = pick_invite_row(
            snapshot=self._弹框(("第7层", "第12层", "第12层")), wanted=("第12层",)
        )

        self.assertEqual(row, 1, msg="合的有两条时挑最靠上那条")

    def test_一条都不合返回空(self):
        from wechat_helper.policy.invite_policy import pick_invite_row

        self.assertIsNone(
            pick_invite_row(snapshot=self._弹框(("第7层",)), wanted=("第12层",))
        )

    def test_读不出的那一条跳过(self):
        from wechat_helper.policy.invite_policy import pick_invite_row

        row = pick_invite_row(snapshot=self._弹框((None, "第12层")), wanted=("第12层",))

        self.assertEqual(row, 1)

    def test_没配层就接第一条(self):
        from wechat_helper.policy.invite_policy import pick_invite_row

        self.assertEqual(
            pick_invite_row(snapshot=self._弹框(("第7层", "第12层")), wanted=()), 0
        )

    def test_层名比按钮多时只看前几条(self):
        """**以「接受」按钮数为准**：多出来的层名指不到任何一条，拿它去当下标
        就会点到弹框外面。对不齐本身是装配层的错，但这里不能因此点错地方。"""
        from wechat_helper.policy.invite_policy import InviteSnapshot, pick_invite_row

        snapshot = InviteSnapshot(
            accept_points=((420, 265),),
            layers=("第7层", "第12层"),
            close_point=(520, 145),
        )

        self.assertIsNone(pick_invite_row(snapshot=snapshot, wanted=("第12层",)))


if __name__ == "__main__":
    unittest.main()
