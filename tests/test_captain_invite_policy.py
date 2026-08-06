# -*- coding: utf-8 -*-
"""队长这一帧发哪一种邀请。纯逻辑，不含任何图像识别。

顺序由使用者拍板：**先推荐页签后好友页签，一轮全做完**。一次把勾上的都发出去，
覆盖面最大，而页签只切一次。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import CaptainRecruitModes
from wechat_helper.invite_dialog_detector import FriendRow, InviteTab
from wechat_helper.policy.captain_invite_policy import (
    CaptainInviteAction,
    InviteProgress,
    next_captain_invite_action,
)


def _modes(**overrides) -> CaptainRecruitModes:
    base = dict(public=True, guild=False, friends=False, named_friend=False, friend_name="")
    base.update(overrides)
    return CaptainRecruitModes(**base)


def _row(*, on_cooldown: bool = False) -> FriendRow:
    return FriendRow(name="少艾", invite_point=(470, 356), on_cooldown=on_cooldown)


class 只开公开招募Tests(unittest.TestCase):
    """默认配置，也是这个功能上线之前的行为——一个字都不能变。"""

    def test_先发布招募(self):
        action = next_captain_invite_action(
            modes=_modes(), tab=InviteTab.RECOMMEND,
            progress=InviteProgress(), named_friend=None)

        self.assertIs(action, CaptainInviteAction.PUBLISH_RECRUIT)

    def test_再一键邀请(self):
        action = next_captain_invite_action(
            modes=_modes(), tab=InviteTab.RECOMMEND,
            progress=InviteProgress(published=True), named_friend=None)

        self.assertIs(action, CaptainInviteAction.BULK_INVITE)

    def test_两下都做完就关窗_不去好友页(self):
        action = next_captain_invite_action(
            modes=_modes(), tab=InviteTab.RECOMMEND,
            progress=InviteProgress(published=True, bulk_invited=True), named_friend=None)

        self.assertIs(action, CaptainInviteAction.CLOSE)


class 组合顺序Tests(unittest.TestCase):
    def test_公开做完之后切到好友页(self):
        action = next_captain_invite_action(
            modes=_modes(guild=True), tab=InviteTab.RECOMMEND,
            progress=InviteProgress(published=True, bulk_invited=True), named_friend=None)

        self.assertIs(action, CaptainInviteAction.OPEN_FRIENDS_TAB)

    def test_没开公开招募时直接切好友页(self):
        action = next_captain_invite_action(
            modes=_modes(public=False, guild=True), tab=InviteTab.RECOMMEND,
            progress=InviteProgress(), named_friend=None)

        self.assertIs(action, CaptainInviteAction.OPEN_FRIENDS_TAB)

    def test_好友页按工会_好友_指定的顺序(self):
        modes = _modes(public=False, guild=True, friends=True,
                       named_friend=True, friend_name="少艾")

        first = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=_row())
        second = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(guild_recruited=True), named_friend=_row())
        third = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(guild_recruited=True, friends_invited=True),
            named_friend=_row())

        self.assertIs(first, CaptainInviteAction.GUILD_RECRUIT)
        self.assertIs(second, CaptainInviteAction.INVITE_FRIENDS)
        self.assertIs(third, CaptainInviteAction.INVITE_NAMED_FRIEND)

    def test_好友页全做完就关窗(self):
        modes = _modes(public=False, guild=True, friends=True)

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(guild_recruited=True, friends_invited=True),
            named_friend=None)

        self.assertIs(action, CaptainInviteAction.CLOSE)

    def test_没勾的方式一概不做(self):
        """只勾好友一键邀请：不点公会招募、也不找指定好友。"""
        modes = _modes(public=False, friends=True)

        first = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=None)
        after = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(friends_invited=True), named_friend=None)

        self.assertIs(first, CaptainInviteAction.INVITE_FRIENDS)
        self.assertIs(after, CaptainInviteAction.CLOSE)


class 指定好友Tests(unittest.TestCase):
    def test_看得见且能点就邀请(self):
        modes = _modes(public=False, named_friend=True, friend_name="少艾")

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=_row())

        self.assertIs(action, CaptainInviteAction.INVITE_NAMED_FRIEND)

    def test_冷却中就跳过(self):
        """冷却说明刚邀过、对方已经收到了，再等也发不出去。"""
        modes = _modes(public=False, named_friend=True, friend_name="少艾")

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=_row(on_cooldown=True))

        self.assertIs(action, CaptainInviteAction.CLOSE)

    def test_不在这一屏就拖(self):
        modes = _modes(public=False, named_friend=True, friend_name="少艾")

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=None)

        self.assertIs(action, CaptainInviteAction.SCROLL_FRIEND_LIST)

    def test_拖到底就收手(self):
        """他可能离线或不在列表里，下一轮再试——别把预算烧在这一页。"""
        modes = _modes(public=False, named_friend=True, friend_name="少艾")

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(friend_list_exhausted=True), named_friend=None)

        self.assertIs(action, CaptainInviteAction.CLOSE)

    def test_跳过他不影响同一轮里别的方式(self):
        """冷却中只跳过这一项，工会招募照做。"""
        modes = _modes(public=False, guild=True, named_friend=True, friend_name="少艾")

        action = next_captain_invite_action(
            modes=modes, tab=InviteTab.FRIENDS,
            progress=InviteProgress(), named_friend=_row(on_cooldown=True))

        self.assertIs(action, CaptainInviteAction.GUILD_RECRUIT)


class 认不出页签Tests(unittest.TestCase):
    def test_认不出就等下一帧(self):
        """在一个看不懂的弹框上，点「公会招募」和点「发布招募」是两件不同的事。"""
        action = next_captain_invite_action(
            modes=_modes(), tab=None, progress=InviteProgress(), named_friend=None)

        self.assertIsNone(action)


class 没有招募方式配置时Tests(unittest.TestCase):
    def test_当成只开公开招募(self):
        """直接构造引擎的调用方（老测试）没有这一节，行为要与从前一致。"""
        action = next_captain_invite_action(
            modes=None, tab=InviteTab.RECOMMEND,
            progress=InviteProgress(), named_friend=None)

        self.assertIs(action, CaptainInviteAction.PUBLISH_RECRUIT)
