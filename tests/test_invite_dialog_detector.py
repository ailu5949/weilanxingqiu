# -*- coding: utf-8 -*-
"""组队邀请窗的识别：现在在哪个页签、指定好友在哪一行、能不能点。

全部用**真实截图**验证。最要紧的一条是 `换一张截图_换一行_照样认得出`——
取材图上的分数全是自比（模板就是从那张裁的），自比 1.000 什么也证明不了。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.invite_dialog_detector import InviteDialogDetector, InviteTab
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_SHOTS = Path("用户游戏截图/组队当队长邀请公会或者指定好友")

_RECOMMEND = "02点击邀请的弹出窗.png"
_FRIENDS = "03组队邀请掏出床底部切换至好友页签.png"
#: 少艾刚被邀过，那一行的按钮变成灰底的「（51S）」。
_FRIENDS_COOLDOWN = "04名单可以上下拖动，在置顶好友后点邀请即进入60秒冷却.png"
#: 留出集：名单换了人、顺序变了，弹框整体还比 `03` 低了约 6 像素。
_FRIENDS_OTHER = "新好友名单.png"


def _frame(name: str) -> Image.Image:
    """按运行时的方式加载：不是参考尺度就等比缩放过去。"""
    with Image.open(_SHOTS / name) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class 页签判定Tests(unittest.TestCase):
    """底部左边那颗按钮是这一页的权威：发布招募＝推荐页，公会招募＝好友页。

    右边那颗两页都叫「一键邀请」，拿它当判据分不出来。
    """

    def test_推荐页签(self):
        snapshot = InviteDialogDetector().detect(_frame(_RECOMMEND))

        self.assertIs(snapshot.tab, InviteTab.RECOMMEND)

    def test_好友页签(self):
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS))

        self.assertIs(snapshot.tab, InviteTab.FRIENDS)

    def test_另一份好友名单也认得出是好友页(self):
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS_OTHER))

        self.assertIs(snapshot.tab, InviteTab.FRIENDS)

    def test_不是邀请窗时报告认不出(self):
        """在一个看不懂的页面上乱点是有代价的，所以宁可说不知道。"""
        with Image.open("用户游戏截图/Windows图9_胜利结算.png") as source:
            frame = source.convert("RGB")

        snapshot = InviteDialogDetector().detect(frame)

        self.assertIsNone(snapshot.tab)


class 指定好友定位Tests(unittest.TestCase):
    def test_找得到并给出邀请按钮的位置(self):
        detector = InviteDialogDetector(friend_name="呐喊的豌豆")

        row = detector.detect(_frame(_FRIENDS)).named_friend

        self.assertIsNotNone(row)
        self.assertEqual(row.name, "呐喊的豌豆")
        self.assertFalse(row.on_cooldown)

    def test_冷却中的那一行标成冷却(self):
        """04 里「少艾」刚被邀过，按钮变成灰底的（51S）。"""
        detector = InviteDialogDetector(friend_name="少艾")

        row = detector.detect(_frame(_FRIENDS_COOLDOWN)).named_friend

        self.assertIsNotNone(row)
        self.assertTrue(row.on_cooldown)

    def test_同一张图里别人不是冷却(self):
        detector = InviteDialogDetector(friend_name="半生缘")

        row = detector.detect(_frame(_FRIENDS_COOLDOWN)).named_friend

        self.assertIsNotNone(row)
        self.assertFalse(row.on_cooldown)

    def test_换一张截图_换一行_照样认得出(self):
        """**留出验证**：取材图上的分数全是自比，证明不了什么。

        `新好友名单.png` 里名单换了人、顺序也变了——灭霸从第 4 行挪到第 2 行，
        整个弹框还比 `03` 低了约 6 像素。实测 0.970。
        """
        detector = InviteDialogDetector(friend_name="灭霸")

        row = detector.detect(_frame(_FRIENDS_OTHER)).named_friend

        self.assertIsNotNone(row)
        self.assertEqual(row.name, "灭霸")
        self.assertFalse(row.on_cooldown)

    def test_不在新名单里的人正确判成找不到(self):
        """实测 半生缘 0.498、少艾 0.432、呐喊的豌豆 0.291，都远低于阈值。

        这一条比「找得到」更要紧：认错人的后果是邀请了另一个人，而日志上看
        一切正常。
        """
        for name in ("半生缘", "少艾", "呐喊的豌豆"):
            with self.subTest(好友=name):
                snapshot = InviteDialogDetector(friend_name=name).detect(
                    _frame(_FRIENDS_OTHER)
                )

                self.assertIsNone(snapshot.named_friend)

    def test_不在这一屏就报告找不到(self):
        detector = InviteDialogDetector(friend_name="灭霸")

        snapshot = detector.detect(_frame(_RECOMMEND))

        self.assertIsNone(snapshot.named_friend)

    def test_没配名字时不去找(self):
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS))

        self.assertIsNone(snapshot.named_friend)

    def test_名字没有图时不报错(self):
        """缺素材是配置层的警告，识别层照跑。"""
        detector = InviteDialogDetector(friend_name="根本没有这个人")

        snapshot = detector.detect(_frame(_FRIENDS))

        self.assertIsNone(snapshot.named_friend)

    def test_邀请落点在那一行的按钮上(self):
        """点偏一行就是邀请了另一个人。"""
        detector = InviteDialogDetector(friend_name="灭霸")

        row = detector.detect(_frame(_FRIENDS)).named_friend
        width, height = REFERENCE_CLIENT_SIZE

        # 灭霸在 `03` 的第 4 行：顶边 575，按钮横向 430~510。
        self.assertTrue(430 <= row.invite_point[0] <= 510)
        self.assertTrue(575 <= row.invite_point[1] <= 575 + 50)


class 拖动手势Tests(unittest.TestCase):
    """与难度弹框同一条：这一页的出路是拖动，「读不出就不给坐标」＝永久卡死。"""

    def test_手势永远给(self):
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS))

        self.assertIsNotNone(snapshot.scroll_from)
        self.assertIsNotNone(snapshot.scroll_to)

    def test_一次一行(self):
        """一次拖一屏会被惯性带过头，来回拉锯直到次数耗尽。"""
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS))

        distance = abs(snapshot.scroll_to[1] - snapshot.scroll_from[1])
        self.assertAlmostEqual(distance, 118.7, delta=8)

    def test_拖动的横坐标避开邀请按钮(self):
        """万一这一下被当成点击而不是拖动，落在按钮上就会误邀请。"""
        snapshot = InviteDialogDetector().detect(_frame(_FRIENDS))

        self.assertLess(snapshot.scroll_from[0], 430)
