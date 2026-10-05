# -*- coding: utf-8 -*-
"""整盘偏移估不出来时的退路（实机 2026-10-06）。

使用者报「我是右侧棋盘，两个 2 星死亡骑士为什么不自动合成」。查下来是一条链：

    右侧整盘偏移估不出 → 所有格子星级读不出 → `mergeable` 按设计跳过星级未知的格子
    → 凑不出任何一对 → 僵局也无解（它在同一份候选里挑）→ 一局停住

而**偏移本来是估得出来的**：那一帧右侧 12 格里，格 3/4/5/6/7/8/11 七个格子各自给出
dy = -2~-5、dx = 0~1，彼此印证得很好；只是单格分数 0.40~0.90 够不着 `_min_anchor_score`
（0.9），于是全被扔掉，只剩 1 格、低于 `MIN_ANCHOR_SLOTS`。

**判据错在「数高分格」而不是「看几个格子互相印证」。** 被英雄和特效挡住的格子会把锚点
锁到别处（这一帧实测 dy = -21~-40），它们**不会碰巧聚到同一个值上**；而真正对齐的格子
天然聚在一起。所以高分那条路走不通时，退一步看最大的一致簇。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.star_detector import MIN_ANCHOR_SLOTS, StarDetector, _to_gray

#: 实机那一帧（右侧棋盘坐满、满屏特效与伤害数字）。
实机 = Path("cache/排查/死亡骑士不合成.png")


@unittest.skipUnless(实机.exists(), "缺实机留档")
class 右侧棋盘偏移Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = StarDetector.build()
        cls.gray = _to_gray(Image.open(实机).convert("RGB"))

    def test_右侧棋盘估得出整盘偏移(self):
        """**这是那个 bug 本身。** 估不出就是整盘星级全失明。"""
        self.assertIsNotNone(
            self.detector.estimate_offset(self.gray, mirrored=True),
            "右侧估不出偏移 → 星级全读不出 → 合成彻底停摆",
        )

    def test_两侧估出来的纵向偏移一致(self):
        """同一帧里两块棋盘共用同一个画面，纵向偏移必然相同——**这是交叉验证**：
        退路给出的答案要与另一侧（走的是原来那条高分路）对得上，才说明没估歪。"""
        右 = self.detector.estimate_offset(self.gray, mirrored=True)
        左 = self.detector.estimate_offset(self.gray, mirrored=False)

        self.assertIsNotNone(左, "左侧本来就估得出来，这条前提变了就得重看")
        self.assertLessEqual(abs(右[1] - 左[1]), 2, f"两侧纵向偏移对不上：右{右} 左{左}")

    def test_估出来的偏移落在那七个格子印证的范围里(self):
        """别只断言「不是 None」——估歪了同样是确信的错答，而且更难查。"""
        dx, dy = self.detector.estimate_offset(self.gray, mirrored=True)

        self.assertTrue(-6 <= dy <= -2, f"纵向偏移 {dy} 不在那七个格子给出的 -2~-5 附近")
        self.assertTrue(-2 <= dx <= 3, f"横向偏移 {dx} 不在那七个格子给出的 0~1 附近")

    def test_一致簇要比高分那条路更严(self):
        """单格证据更弱，所以要求更多格子互相印证。"""
        from wechat_helper.star_detector import MIN_CONSISTENT_SLOTS

        self.assertGreater(MIN_CONSISTENT_SLOTS, MIN_ANCHOR_SLOTS)


class 退路不许放水Tests(unittest.TestCase):
    """**一致簇不是「把门槛调低」**：它要求几个格子给出同一个答案。"""

    def setUp(self):
        self.detector = StarDetector.build()

    def test_一盘散沙估不出来(self):
        """每格各说各话时必须返回 None——那正是「画面根本不像棋盘」。"""
        from wechat_helper.star_detector import _largest_consistent

        散 = [(0, -40, 0.3), (7, -33, 0.3), (-6, -21, 0.3), (2, -25, 0.3), (-9, 11, 0.3)]

        self.assertLess(len(_largest_consistent(散)), 4)

    def test_聚在一起的才算数(self):
        from wechat_helper.star_detector import _largest_consistent

        聚 = [(1, -3, 0.4), (1, -5, 0.5), (0, -4, 0.7), (1, -4, 0.8), (-9, -23, 0.4)]
        簇 = _largest_consistent(聚)

        self.assertEqual(4, len(簇))
        self.assertNotIn((-9, -23, 0.4), 簇)


if __name__ == "__main__":
    unittest.main()
