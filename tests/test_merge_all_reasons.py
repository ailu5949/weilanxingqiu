# -*- coding: utf-8 -*-
"""被挡下的候选要说出**全部**理由，不是碰上的第一条。

## 实机 2026-09-02 09:53:52

使用者问「右侧那几个剑仙都是 1 星，为什么不合」。日志给的是：

    被挡下：剑仙1星被挡（最少保留=4，在场只有 3 个）

**这句话是真的，但不完整。** 那份方案里剑仙同时配着 `棋盘未满不合成`，而那一帧
占用 7 < 已解锁下界 11——第二条一样挡着。照日志把「最少保留」调下去，剑仙**照样
不合**，而第二条理由在此之前的任何一帧日志里都没出现过。

## 为什么这是缺陷而不是取舍

判定本身用 `elif` 短路是对的（挡下就是挡下，不必再算）。错在**报告**跟着短路了。
这个项目已经在同一件事上栽过：

- 「星级读不出所以配不成对」只写在代码注释里，日志不说 → 使用者以为自己配的
  优先级没生效（2026-08-09 21:05）；
- 「气泡没认出来」与「点了入口没进去」共用一句话 → 排查被引向完全相反的方向。

**日志缺的那一句，恰恰是使用者唯一需要的那一句。**

## 两条以上时先报个数

`runner` 拼接多个候选用的也是 `；`。同一层级的分隔符撞在一起时，读日志的人正是
会**在第一条就停下**的那种人——而这整条改动要修的就是这件事。所以两条以上时先写
「2 条都挡着：」，把「还有下文」这件事直接说出来。**只有一条时逐字不变**：这段
日志会被反复读，格式无谓地变一次就要重新适应一次。

## 顺序也有讲究

按判定顺序列（最高星级 → 最少保留 → 总星级 → 棋盘未满），不按「哪条更重要」排：
使用者要照着配置一条条去核对，而配置界面上就是这个顺序。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import (
    HeroMergeRule,
    MergeRules,
    decide_merge,
)


def _被挡(decision) -> str:
    return "；".join(decision.rejected)


class 两条同时挡着Tests(unittest.TestCase):
    def test_最少保留与棋盘未满要一起说(self):
        """实机那一帧：剑仙 3 个、保留 4、且棋盘没满。两条都要出现。"""
        slots = [
            ("天使", 1), ("剑仙", 1), ("安妮", 1), ("安妮", 1),
            ("雪姬", 3), ("剑仙", 1), ("剑仙", 1),
        ]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={
                    "剑仙": HeroMergeRule(
                        max_star=3, min_keep=4, merge_only_when_full=True
                    ),
                    "安妮": HeroMergeRule(min_keep=0),
                    "天使": HeroMergeRule(min_keep=1),
                }
            ),
            heroes_on_board=7,
            unlocked_slots=11,
        )

        文本 = _被挡(decision)
        self.assertIn("最少保留=4", 文本)
        self.assertIn("棋盘未满不合成", 文本)
        # 先报个数，读的人才不会在第一条就停下——这正是实机那次的失败形态。
        self.assertIn("2 条都挡着", 文本)

    def test_同一个候选只出现一行_不是拆成两行(self):
        """拆成两行的话，人会以为场上有两组剑仙分别被不同的规则挡着。"""
        slots = [("剑仙", 1), ("剑仙", 1), ("剑仙", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={"剑仙": HeroMergeRule(min_keep=4, merge_only_when_full=True)}
            ),
            heroes_on_board=3,
            unlocked_slots=11,
        )

        剑仙行 = [r for r in decision.rejected if r.startswith("剑仙1星")]
        self.assertEqual(len(剑仙行), 1, msg=f"实得 {decision.rejected}")

    def test_四条全中时四条都说(self):
        slots = [("剑仙", 3), ("剑仙", 3), ("剑仙", 3)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={
                    "剑仙": HeroMergeRule(
                        max_star=3,
                        min_keep=4,
                        max_total_star=6,
                        merge_only_when_full=True,
                    )
                }
            ),
            heroes_on_board=3,
            unlocked_slots=11,
        )

        文本 = _被挡(decision)
        self.assertIn("4 条都挡着", 文本)
        for 片段 in ("最高星级=3", "最少保留=4", "总星级", "棋盘未满不合成"):
            with self.subTest(片段=片段):
                self.assertIn(片段, 文本)

    def test_按判定顺序列_不按重要性(self):
        """使用者要照着配置界面一条条核对，而界面上就是这个顺序。"""
        slots = [("剑仙", 3), ("剑仙", 3), ("剑仙", 3)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={
                    "剑仙": HeroMergeRule(
                        max_star=3,
                        min_keep=4,
                        max_total_star=6,
                        merge_only_when_full=True,
                    )
                }
            ),
            heroes_on_board=3,
            unlocked_slots=11,
        )

        行 = _被挡(decision)
        位置 = [
            行.index("最高星级"),
            行.index("最少保留"),
            行.index("总星级"),
            行.index("棋盘未满"),
        ]
        self.assertEqual(位置, sorted(位置), msg=行)


class 只挡一条时不变Tests(unittest.TestCase):
    """只有一条理由时，输出必须与从前**逐字相同**。

    这一段日志会被人反复读，格式无谓地变一次就要重新适应一次；而真正需要改变
    的只有「同时挡着好几条」那种情况。
    """

    def test_只被最少保留挡下(self):
        slots = [("剑仙", 1), ("剑仙", 1), ("剑仙", 1)]

        decision = decide_merge(
            slots,
            MergeRules(heroes={"剑仙": HeroMergeRule(min_keep=4)}),
            heroes_on_board=3,
            unlocked_slots=3,
        )

        self.assertEqual(
            decision.rejected, ("剑仙1星被挡（最少保留=4，在场只有 3 个）",)
        )

    def test_只被棋盘未满挡下(self):
        slots = [("剑仙", 1), ("剑仙", 1), ("剑仙", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={"剑仙": HeroMergeRule(min_keep=0, merge_only_when_full=True)}
            ),
            heroes_on_board=3,
            unlocked_slots=11,
        )

        self.assertEqual(decision.rejected, ("剑仙1星被挡（棋盘未满不合成）",))


if __name__ == "__main__":
    unittest.main()
