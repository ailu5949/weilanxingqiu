# -*- coding: utf-8 -*-
"""队员等待页底部那颗大按钮的识别。

这一页的按钮**同一位置轮流显示三种脸**，与矿区底部那颗是同一类：

- 非彩虹层：「等待队长进入挑战」——纯提示，点不动；
- 彩虹层未准备：「准备」——**必须点**，不点双方一直干等；
- 彩虹层已准备：「取消准备」——**绝不能点**，点了就退回未准备。

## 为什么用整块按钮同尺寸互比，而不是去找「准备」二字

**「准备」是「取消准备」的子串。** 拿一个只含「准备」二字的窄模板去搜，已准备页
必然也命中——于是点掉「取消准备」→ 退回未准备 → 下一帧再点「准备」→ 再被取消，
无限 toggle，永远开不了局，而日志上看不出任何异常。这与「`MINE_HIRE_DIALOG` 写成
关掉它」导致的开→关→再开是同一类失效。

同尺寸整块按钮互比之后，实测对角 1.000、非对角最高 0.309。区域还必须**收窄到只含
文字**：放宽到含按钮外框后非对角升到 0.52~0.74——外框三张脸完全一样，占比越大越是
在比外框。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.member_detector import MemberWaitingDetector
from wechat_helper.policy.member_policy import ReadyButton

_未准备 = "用户游戏截图/组队当队员/彩虹2层，队员未准备状态.png"
_已准备 = "用户游戏截图/组队当队员/彩虹2层当队员已准备.png"
_非彩虹 = "用户游戏截图/组队当队员/加入队伍后.png"
_邀请接受后 = (
    "用户游戏截图/接受组队邀请/03邀请列表点接受则进入队员组队已匹配页面，队员在右侧.png"
)
#: 根本不是队员等待页——底部那个位置没有这颗按钮。
_战斗页 = "用户游戏截图/Windows图6_战斗页面.png"


def _load(path: str) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB")


class 三张脸都要认得出Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = MemberWaitingDetector()

    def test_未准备页认出准备(self):
        snapshot = self.detector.detect(_load(_未准备))

        self.assertIs(snapshot.button, ReadyButton.READY)

    def test_已准备页认出取消准备(self):
        snapshot = self.detector.detect(_load(_已准备))

        self.assertIs(snapshot.button, ReadyButton.CANCEL_READY)

    def test_非彩虹层认出等待队长(self):
        for path in (_非彩虹, _邀请接受后):
            with self.subTest(截图=path):
                snapshot = self.detector.detect(_load(path))

                self.assertIs(snapshot.button, ReadyButton.WAITING_CAPTAIN)

    def test_不是这一页时什么都不认(self):
        snapshot = self.detector.detect(_load(_战斗页))

        self.assertIsNone(snapshot.button)
        self.assertIsNone(snapshot.button_point)

    def test_准备按钮给出落在按钮上的点击坐标(self):
        frame = _load(_未准备)

        snapshot = self.detector.detect(frame)

        x, y = snapshot.button_point
        self.assertTrue(0.26 * frame.width < x < 0.75 * frame.width, msg=f"x={x}")
        self.assertTrue(0.86 * frame.height < y < 0.95 * frame.height, msg=f"y={y}")


class 已准备页绝不能产生点击Tests(unittest.TestCase):
    """本模块最要紧的一条：认错这一张就是无限 toggle，而且日志安静。"""

    def test_已准备页无论如何都不判成准备(self):
        detector = MemberWaitingDetector()

        snapshot = detector.detect(_load(_已准备))

        self.assertIsNot(snapshot.button, ReadyButton.READY)

    def test_取消准备过线就一律不判准备_哪怕准备分更高(self):
        """第二道闸，不依赖「谁分高」。

        领先阈值挡的是「两张脸分数接近」，挡不住「取消准备也过线、但准备恰好更高」
        这种情形。这一条单独存在，是因为两道闸挡的不是同一件事。
        """
        detector = MemberWaitingDetector()

        # 把领先阈值调到 0，只剩「取消准备过线就不点」这一道闸在起作用。
        detector._min_lead = 0.0  # noqa: SLF001

        snapshot = detector.detect(_load(_已准备))

        self.assertIsNot(snapshot.button, ReadyButton.READY)


class 分数太近就不点Tests(unittest.TestCase):
    def test_领先不够时不产生任何按钮(self):
        detector = MemberWaitingDetector(min_lead=0.99)

        snapshot = detector.detect(_load(_未准备))

        self.assertIsNone(snapshot.button)
        self.assertIsNone(snapshot.button_point)


if __name__ == "__main__":
    unittest.main()
