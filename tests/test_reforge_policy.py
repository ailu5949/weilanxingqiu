# -*- coding: utf-8 -*-
"""图腾洗炼的纯逻辑决策。不含任何图像识别代码。

三件事：目标达成没有、下一个洗哪个部位、点完洗炼等了 15 秒之后到底在不在洗。

**「两条属性」是 ≥ 2 而不是 == 2**（使用者拍板）：3 条本来就比 2 条好，
判成没达成会白白继续烧材料。

**等待判定用材料行当心跳**（使用者要求「如果没有弹窗，1 可能是没启动，
2 可能是材料不够了，需要判断一下」）：拥有量还在掉 = 确实在洗，没变 = 没启动。
两条路各有正面证据，不靠猜。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.reforge_policy import (
    EffectPanel,
    WaitVerdict,
    goal_met,
    judge_wait,
    material_enough,
    next_slot,
)


def _面板(*names: str, count: int | None = None) -> EffectPanel:
    return EffectPanel(
        present=True,
        count=len(names) if count is None else count,
        names=frozenset(names),
    )


class 目标判定Tests(unittest.TestCase):
    def test_两条属性是至少两条(self):
        self.assertFalse(goal_met(_面板("甲"), ["两条属性"], match_all=False))
        self.assertTrue(goal_met(_面板("甲", "乙"), ["两条属性"], match_all=False))
        self.assertTrue(goal_met(_面板("甲", "乙", "丙"), ["两条属性"], match_all=False))

    def test_三条属性是至少三条(self):
        self.assertFalse(goal_met(_面板("甲", "乙"), ["三条属性"], match_all=False))
        self.assertTrue(goal_met(_面板("甲", "乙", "丙"), ["三条属性"], match_all=False))

    def test_按名字比(self):
        self.assertTrue(goal_met(_面板("银币装"), ["银币装"], match_all=False))
        self.assertFalse(goal_met(_面板("图腾装"), ["银币装"], match_all=False))

    def test_任一满足(self):
        面板 = _面板("最强控制", "迅捷流星")
        self.assertTrue(goal_met(面板, ["银币装", "两条属性"], match_all=False))

    def test_同时满足(self):
        面板 = _面板("最强控制", "迅捷流星")
        self.assertFalse(goal_met(面板, ["银币装", "两条属性"], match_all=True))
        self.assertTrue(goal_met(面板, ["两条属性"], match_all=True))

    def test_同时满足时三条吸收两条(self):
        # 自洽的结果，不另做特判：同时勾了两条与三条 = 至少三条。
        面板 = _面板("甲", "乙", "丙")
        self.assertTrue(goal_met(面板, ["两条属性", "三条属性"], match_all=True))
        self.assertFalse(goal_met(_面板("甲", "乙"), ["两条属性", "三条属性"], match_all=True))

    def test_面板是空的一律不算达成(self):
        # 「还没洗过」与「洗出来一条特效都没有」在画面上一样，处置也一样。
        空 = EffectPanel(present=False, count=0, names=frozenset())
        self.assertFalse(goal_met(空, ["两条属性"], match_all=False))
        self.assertFalse(goal_met(空, ["银币装"], match_all=False))

    def test_没有目标时不算达成(self):
        # 校验层已经拦住空目标，这里是纵深防御：空目标下 all() 恒真，
        # 直接照搬会让「同时满足 + 空目标」变成「什么都算达成」。
        self.assertFalse(goal_met(_面板("甲"), [], match_all=True))
        self.assertFalse(goal_met(_面板("甲"), [], match_all=False))


class 下一个部位Tests(unittest.TestCase):
    def test_按给的顺序取第一个没做完的(self):
        self.assertEqual(next_slot(("项链", "戒指", "皇冠"), {"项链"}), "戒指")

    def test_全做完返回None(self):
        self.assertIsNone(next_slot(("项链", "戒指"), {"项链", "戒指"}))

    def test_没勾任何部位也返回None(self):
        self.assertIsNone(next_slot((), set()))


class 材料够不够Tests(unittest.TestCase):
    def test_够(self):
        self.assertTrue(material_enough(19885, 430))

    def test_刚好够(self):
        self.assertTrue(material_enough(430, 430))

    def test_不够(self):
        self.assertFalse(material_enough(429, 430))

    def test_读不出按不够处理(self):
        # 与「钻石读不出就一个都不买」同一条：读不出等于刹车失效，
        # 此时开洗是无限制花材料。
        self.assertFalse(material_enough(None, 430))
        self.assertFalse(material_enough(19885, None))
        self.assertFalse(material_enough(None, None))


class 等待判定Tests(unittest.TestCase):
    """点完「洗炼」等 15 秒之后，拿材料行当心跳。"""

    def test_拥有量在掉说明确实在洗(self):
        self.assertIs(judge_wait(19885, 19455, 430), WaitVerdict.STILL_RUNNING)

    def test_拥有量没变说明没启动(self):
        self.assertIs(judge_wait(19885, 19885, 430), WaitVerdict.NOT_STARTED)

    def test_掉到不够单次花费就是材料耗尽(self):
        # 顺序要紧：它同时满足「在掉」，但「不够了」是更强的结论。
        self.assertIs(judge_wait(19885, 200, 430), WaitVerdict.OUT_OF_MATERIAL)

    def test_读不出就是读不出(self):
        self.assertIs(judge_wait(19885, None, 430), WaitVerdict.UNREADABLE)
        self.assertIs(judge_wait(None, 19455, 430), WaitVerdict.UNREADABLE)
        self.assertIs(judge_wait(19885, 19455, None), WaitVerdict.UNREADABLE)

    def test_拥有量变多也算没启动(self):
        # 洗炼只会花材料。变多说明中间领了什么东西，总之这一轮没在洗。
        self.assertIs(judge_wait(19885, 20000, 430), WaitVerdict.NOT_STARTED)
