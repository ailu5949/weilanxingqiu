# -*- coding: utf-8 -*-
"""用使用者提供的实机截图整体验收「队长四种招募方式」。

这一条不写新逻辑，只把规格里那张验收表变成测试
（`docs/superpowers/specs/2026-08-06-队长招募方式-design.md` 第 11 节）。

**它证明不了游戏会接受这些点击**，只证明认得对、点得中；真正的验收在实机。
这与 `MineEntryPointTests` 的定位完全一样。

素材：`用户游戏截图/组队当队长邀请公会或者指定好友/`

    01 队长等待窗口（还没队友）
    02 点击邀请的弹出窗（推荐页签）
    03 切到好友页签
    04 少艾在 60 秒冷却里
    05 关闭邀请窗等队友加入
    06 非彩虹·已匹配到队友
    07 彩虹·已匹配、队友还未准备
    08 彩虹·已匹配、队友已准备
    新好友名单（留出集：名单换人、顺序变了、弹框整体下移约 6 像素）
"""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.invite_dialog_detector import InviteDialogDetector, InviteTab
from wechat_helper.lobby_detector import DEFAULT_SCREENSHOT_ROOT, TeamLobbyDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_SHOTS = DEFAULT_SCREENSHOT_ROOT / "组队当队长邀请公会或者指定好友"

_WAITING = "01队长等待窗口.png"
_RECOMMEND = "02点击邀请的弹出窗.png"
_FRIENDS = "03组队邀请掏出床底部切换至好友页签.png"
_FRIENDS_COOLDOWN = "04名单可以上下拖动，在置顶好友后点邀请即进入60秒冷却.png"
_CLOSED = "05关闭邀请窗等队友加入.png"
_MATCHED = "06非彩虹关-已经匹配到队友.png"
_NOT_READY = "07彩虹关-已经匹配到队友，队友还未准备.png"
_READY = "08彩虹关-已经匹配到队友，队友已准备.png"
_FRIENDS_OTHER = "新好友名单.png"

#: 名字模板的分数线与实测的分隔带。在名单里 0.970~1.000、不在 ≤0.498。
_NAME_THRESHOLD = 0.85


def _frame(name: str) -> Image.Image:
    with Image.open(_SHOTS / name) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class 邀请窗页签验收Tests(unittest.TestCase):
    def test_三张图的页签都认得对(self):
        cases = (
            (_RECOMMEND, InviteTab.RECOMMEND),
            (_FRIENDS, InviteTab.FRIENDS),
            (_FRIENDS_OTHER, InviteTab.FRIENDS),
        )

        for name, expected in cases:
            with self.subTest(截图=name):
                self.assertIs(InviteDialogDetector().detect(_frame(name)).tab, expected)


class 指定好友验收Tests(unittest.TestCase):
    """同一屏内互不认错，跨截图仍认得出，不在名单里的判成不在。"""

    def test_每个人都在自己那一行被找到(self):
        rows = {"半生缘": 0, "少艾": 1, "呐喊的豌豆": 2, "灭霸": 3}
        frame = _frame(_FRIENDS)

        for name, index in rows.items():
            with self.subTest(好友=name):
                row = InviteDialogDetector(friend_name=name).detect(frame).named_friend

                self.assertIsNotNone(row)
                # 行距 118.7、首行顶边 219；落点应落在那一行的按钮带里。
                expected_y = 219 + index * 118.7
                self.assertAlmostEqual(row.invite_point[1], expected_y + 25, delta=30)

    def test_跨截图换行仍认得出(self):
        """灭霸在 `03` 是第 4 行、在新名单里是第 2 行，实测 0.970。"""
        row = InviteDialogDetector(friend_name="灭霸").detect(
            _frame(_FRIENDS_OTHER)
        ).named_friend

        self.assertIsNotNone(row)

    def test_不在名单里的一律判成不在(self):
        """认错人的后果是邀请了另一个人，而日志上看一切正常。"""
        for name in ("半生缘", "少艾", "呐喊的豌豆"):
            with self.subTest(好友=name):
                snapshot = InviteDialogDetector(friend_name=name).detect(
                    _frame(_FRIENDS_OTHER)
                )

                self.assertIsNone(snapshot.named_friend)

    def test_名字模板互不认错(self):
        """断言**领先量**而不是具体分数：分数会随素材微调而变，领先才是判据。"""
        import cv2

        from wechat_helper.friend_catalog import friend_template_path

        frame = _frame(_FRIENDS)
        haystack = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY)
        rows = {"半生缘": 219, "少艾": 337, "呐喊的豌豆": 456, "灭霸": 575}

        for name, top in rows.items():
            with self.subTest(好友=name):
                with Image.open(friend_template_path(name)) as image:
                    template = cv2.cvtColor(
                        np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY
                    )
                scores = {}
                for other, other_top in rows.items():
                    roi = haystack[other_top : other_top + 50, 165:430]
                    scores[other] = cv2.minMaxLoc(
                        cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
                    )[1]
                best = scores.pop(name)
                self.assertGreaterEqual(best, _NAME_THRESHOLD)
                self.assertGreaterEqual(
                    best - max(scores.values()), 0.15,
                    msg=f"「{name}」领先次高不足 0.15：{scores}")


class 冷却态验收Tests(unittest.TestCase):
    def test_少艾在冷却里_同屏别人不在(self):
        frame = _frame(_FRIENDS_COOLDOWN)

        cooling = InviteDialogDetector(friend_name="少艾").detect(frame).named_friend
        normal = InviteDialogDetector(friend_name="半生缘").detect(frame).named_friend

        self.assertTrue(cooling.on_cooldown)
        self.assertFalse(normal.on_cooldown)

    def test_全都可邀请的那一屏没人在冷却(self):
        frame = _frame(_FRIENDS)

        for name in ("半生缘", "少艾", "呐喊的豌豆", "灭霸"):
            with self.subTest(好友=name):
                row = InviteDialogDetector(friend_name=name).detect(frame).named_friend

                self.assertFalse(row.on_cooldown)


class 挑战按钮验收Tests(unittest.TestCase):
    """彩虹层要队员先准备。**两条缺一不可**：已准备判 True、未准备判 False。"""

    def _snapshot(self, name: str):
        return TeamLobbyDetector.build(regions=load_regions_config()).detect(_frame(name))

    def test_四种画面的挑战可用性(self):
        cases = (
            (_READY, True, "彩虹·已准备"),
            (_NOT_READY, False, "彩虹·未准备"),
            (_MATCHED, True, "非彩虹·已匹配"),
            (_WAITING, False, "还没队友"),
        )

        for name, expected, label in cases:
            with self.subTest(画面=label):
                self.assertIs(
                    self._snapshot(name).challenge_button_enabled, expected
                )

    def test_关掉邀请窗之后还没队友(self):
        snapshot = self._snapshot(_CLOSED)

        self.assertFalse(snapshot.kick_button_visible)
        self.assertFalse(snapshot.challenge_button_enabled)


class 牛牛牛牛Tests(unittest.TestCase):
    """新加的指定好友。取材见 `ScreenShot_2026-08-06_211420_658.png` 第 2 行。

    这张图同时给了**跨截图验证**：第 1 行的「少艾」早就有模板，它在这一张
    里拿到 0.947——说明行位对得上、这套裁法在别的名单上也成立。自比 1.000
    什么也证明不了，正是这一条让「根号C」那次的做法成立。
    """

    _SHOT = "ScreenShot_2026-08-06_211420_658.png"

    def test_在名单里找得到(self):
        row = InviteDialogDetector(friend_name="牛牛牛牛").detect(
            _frame(self._SHOT)
        ).named_friend

        self.assertIsNotNone(row, "「牛牛牛牛」在自己的取材图里都找不到")

    def test_同屏的少艾不会被认成牛牛牛牛(self):
        """两行都在这一屏上，认错人的后果是邀请了另一个人，而日志一切正常。"""
        import cv2
        import numpy as np

        from wechat_helper.friend_catalog import friend_template_path

        frame = _frame(self._SHOT)
        haystack = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY)
        rows = {"少艾": 235, "牛牛牛牛": 353}

        for name, top in rows.items():
            with self.subTest(好友=name):
                with Image.open(friend_template_path(name)) as image:
                    template = cv2.cvtColor(
                        np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY
                    )
                scores = {}
                for other, other_top in rows.items():
                    roi = haystack[other_top - 6 : other_top + 34, 165:430]
                    scores[other] = cv2.minMaxLoc(
                        cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
                    )[1]
                best = scores.pop(name)
                self.assertGreaterEqual(best, _NAME_THRESHOLD)
                self.assertGreaterEqual(
                    best - max(scores.values()), 0.15,
                    msg=f"「{name}」领先次高不足 0.15：{scores}")

    def test_不在别的名单里(self):
        """另外两张名单上没有这个人，不能凭空找出来。"""
        for shot in (_FRIENDS, _FRIENDS_OTHER):
            with self.subTest(截图=shot):
                row = InviteDialogDetector(friend_name="牛牛牛牛").detect(
                    _frame(shot)
                ).named_friend

                self.assertIsNone(row)

    def test_进得了公共库(self):
        from wechat_helper.friend_catalog import available_friends, has_template

        self.assertIn("牛牛牛牛", available_friends())
        self.assertTrue(has_template("牛牛牛牛"))
