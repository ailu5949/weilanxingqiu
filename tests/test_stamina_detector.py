# -*- coding: utf-8 -*-
"""顶栏那个鸡腿数字：合作模式那四页读得出，别处一律不读。

用使用者的实机截图整体验收，与 `MineEntryPointTests` 同一定位：**它证明不了
游戏会按这个数拦住开局**，只证明这个数读得对。

## 为什么「别处读不到」这一条也要断言

区域是按像素定的，而别的页面同一位置画着别的东西。要是那儿恰好切出几个数字，
程序就会拿一个凭空的体力去做判断——**读出一个确定的错数，比读不出来危险得多**
（难度层那次已经吃过一模一样的亏：第 9 层被读成第 3 层之后，滚动方向两边都
成立，而拖动是那一页唯一的出路）。

实测：合作那四页 13/13 都读得出，其余 22 类页面 0 误读。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.stamina_detector import STAMINA_STATES, StaminaDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_ROOT = Path("用户游戏截图")


def _frame(path: Path) -> Image.Image:
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class 读得出的页面Tests(unittest.TestCase):
    """这四页是合作模式的必经之路，其中三页在「点下去要花体力」之前。"""

    def test_四个页面状态登记齐全(self):
        self.assertEqual(
            STAMINA_STATES,
            frozenset(
                {"COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING"}
            ),
        )

    def test_合作待机页读出四千八百二十(self):
        got = StaminaDetector.build().read(_frame(_ROOT / "Windows图2_合作模式待机.png"))

        self.assertEqual(got, 4820)

    def test_组队大厅读得出(self):
        got = StaminaDetector.build().read(_frame(_ROOT / "Windows图3_组队大厅.png"))

        self.assertEqual(got, 4820)

    def test_匹配成功页读得出(self):
        got = StaminaDetector.build().read(_frame(_ROOT / "Windows图5_匹配成功.png"))

        self.assertEqual(got, 4820)

    def test_队员等待页读得出三位数(self):
        """队员那边体力常常只有三位数，位数变化不能让区域切歪。"""
        got = StaminaDetector.build().read(_frame(_ROOT / "组队当队员/加入队伍后.png"))

        self.assertEqual(got, 150)


class 别处不许读出数来Tests(unittest.TestCase):
    """读出一个确定的错数，比读不出来危险得多。"""

    #: 这些页面上那块位置画的是别的东西，一个数都不该切出来。
    _OTHER = (
        "Windows图1_主城合作模式入口.png",
        "Windows图6_战斗页面.png",
        "Windows图7_强化选择.png",
        "Windows图8_宝箱奖励.png",
        "Windows图9_胜利结算.png",
        "战斗失败.png",
        "windows图10_游戏主页面.png",
        "双倍1.png",
        "双倍2.png",
        "矿鼠之家/有没有收的矿，需要一键收矿.png",
        "组队当队员/聊天窗_招募频道.png",
        "组队当队员/初始进入的难度选择.png",
    )

    def test_非合作页面一律读不出(self):
        detector = StaminaDetector.build()

        for name in self._OTHER:
            with self.subTest(截图=name):
                self.assertIsNone(detector.read(_frame(_ROOT / name)))


class 扫一遍全部截图Tests(unittest.TestCase):
    """守住「只在该读的页面上读得出」这条不变量，新截图进来自动纳入。"""

    def test_读得出的页面只有那四个(self):
        signatures = load_page_signatures()
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        detector = StaminaDetector.build()
        意外 = []

        for path in sorted(_ROOT.rglob("*.png")):
            try:
                frame = _frame(path)
            except OSError:
                continue
            state = classifier.classify(frame).state
            if state == "UNKNOWN":
                continue
            got = detector.read(frame)
            if got is not None and state not in STAMINA_STATES:
                意外.append(f"{state} 的 {path.name} 读出了 {got}")

        self.assertEqual(意外, [], f"这些页面不该读出体力：{意外}")
