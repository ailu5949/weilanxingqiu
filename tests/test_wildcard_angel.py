# -*- coding: utf-8 -*-
"""幻天使：同星级的**万能牌**。

## 规则（使用者 2026-08-31 确认）

- **N 星幻天使可以和任意 N 星英雄合成**；普通 N 星天使只能配 N 星天使。
- 两个同星级的幻天使**也能互合**——那本来就走普通同英雄配对，不需要特判。
- **合成产出是随机的**：2 星合出来是随机的某个 3 星，不固定变成谁。项目里
  早就认这件事（「最少保留」那条注释写着「产出可能变成别的英雄」）。
- **只有天使或幻天使的合成会产出幻天使**，别的合成不会。这条目前只是事实
  记录，不驱动任何判定。

## 它不是天使的皮肤，是独立英雄

做成皮肤的话身份识别会把它认成「天使」，于是它只会被拿去跟天使配对——
**恰好抹掉它全部的价值**。所以模板放 `英雄/幻天使/`，在公共库里是独立一个。

## 什么时候用它（使用者拍板）

**凑不出普通对子时才用。** 它稀有、又能配任何人：早用掉等于把万能牌换成一次
「本来晚一点也做得成」的普通合成；留着则可能在**僵局那一刻**救场——坐满且
未开满 12 格时凑不出对子就再也召唤不了，那是它唯一不可替代的时刻。
代价是滚雪球慢一点，这是明说的取舍。

## 万能的是「配对资格」，不是「绕过限制」

拿幻天使去合剑仙时，**剑仙那边的逐英雄限制照常生效**（最高星级／最少保留／
总星级上限／棋盘未满不合成）。只有僵局通道才让这些让路，与既有规则一致。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import WILDCARD_HERO, decide_merge
from wechat_helper.config import HeroMergeRule, MergeRules


def _rules(**kw):
    """**输入写在测试里**，不读使用者那份配置。

    出厂默认是 `最少保留=1`，于是「两个 X 合成」在默认规则下本来就被挡
    （2−2=0 < 1）——这里要测的是幻天使的配对资格，所以把无关的闸全部放开。
    """
    kw.setdefault("default_hero", HeroMergeRule(max_star=4, min_keep=0))
    return MergeRules(min_heroes_on_board=0, **kw)


class 幻天使配对Tests(unittest.TestCase):
    def test_凑不出普通对子时拿幻天使去配(self):
        slots = [("幻天使", 2), ("剑仙", 2), ("雪姬", 1), None]
        d = decide_merge(slots, _rules())
        self.assertEqual({0, 1}, set(d.pair or ()))
        self.assertIn("幻天使", d.reason)

    def test_有普通对子时不动幻天使(self):
        """它稀有又万能，留着在僵局那一刻救场。"""
        slots = [("幻天使", 2), ("剑仙", 2), ("剑仙", 2), None]
        d = decide_merge(slots, _rules())
        self.assertEqual({1, 2}, set(d.pair or ()), "该合那对剑仙，不该动幻天使")

    def test_星级必须相同(self):
        slots = [("幻天使", 2), ("剑仙", 1), None]
        self.assertIsNone(decide_merge(slots, _rules()).pair)

    def test_两个幻天使照常按同英雄配对(self):
        slots = [("幻天使", 2), ("幻天使", 2), None]
        self.assertEqual({0, 1}, set(decide_merge(slots, _rules()).pair or ()))

    def test_四星不参与(self):
        """4 星不可合成是游戏硬规则，万能牌也绕不过。"""
        slots = [("幻天使", 4), ("剑仙", 4), None]
        self.assertIsNone(decide_merge(slots, _rules()).pair)

    def test_星级读不出的不参与(self):
        slots = [(WILDCARD_HERO, None), ("剑仙", 2), None]
        self.assertIsNone(decide_merge(slots, _rules()).pair)

    def test_搭档自己的限制照常生效(self):
        """万能的是配对资格，不是绕过限制。"""
        slots = [("幻天使", 2), ("剑仙", 2), ("剑仙", 1), None]
        rules = _rules(heroes={"剑仙": HeroMergeRule(max_star=2)})
        d = decide_merge(slots, rules)
        self.assertIsNone(d.pair, "剑仙已到最高星级，不该被幻天使拉去合")

    def test_多个搭档按合成优先级挑(self):
        slots = [("幻天使", 2), ("剑仙", 2), ("雪姬", 2), None]
        d = decide_merge(slots, _rules(merge_priority=("雪姬", "剑仙")))
        self.assertEqual({0, 2}, set(d.pair or ()), "雪姬优先级更高")

    def test_僵局里也用得上(self):
        """坐满且未开满 12——凑不出对子就再也召唤不了，正是它该出场的时刻。"""
        slots = [("幻天使", 2), ("剑仙", 2), ("雪姬", 1), ("安妮", 3)]
        d = decide_merge(slots, _rules(), heroes_on_board=4, unlocked_slots=4)
        self.assertEqual({0, 1}, set(d.pair or ()))


class 幻天使豁免最少保留Tests(unittest.TestCase):
    """**出厂默认 `最少保留=1` 会让这个功能一次都用不出去。**

    实机 2026-08-31 16:17 那一帧：格2 是幻天使1星，同屏还有天使1星、海王1星、
    剑仙1星、雪姬1星，凑不出任何普通对子——正是万能牌该出场的时刻。结果决策
    返回「棋盘僵局但凑不出任何可合的一对」，**因为幻天使自己被挡下了**：
    场上只有 1 个，用掉就剩 0 个，而默认 `最少保留=1`。

    幻天使天生稀有，场上几乎永远只有一个，所以这条默认规则等于把功能整个关掉，
    而且**日志上看不出来**（只写「凑不出一对」）——本项目反复出现的静默失效。

    使用者也改不了它：公共库只列有模板目录的英雄，而幻天使按设计**没有**自己的
    模板目录（靠颜色与天使区分），所以它永远不会出现在配置界面里。

    **所以豁免写在代码里**：留着一张万能牌没有任何价值——它的价值就是被用掉，
    而「省着用」已经由「凑不出普通对子才动它」那条策略保证了。
    **搭档那一侧照常受全部限制**，那才是使用者真正在配的东西。
    """

    def test_场上只有一个幻天使也用得出去(self):
        """形状照抄实机那一帧：天使 3 个但星级各不同，凑不成普通对子。

        搭档那边 `3 - 1 = 2 >= 1` 过得了「最少保留」，所以这一条只验幻天使
        自己那一侧——**它只有 1 个，用掉就剩 0**，正是被默认规则挡下的地方。
        """
        slots = [("幻天使", 1), ("天使", 1), ("天使", 2), ("天使", 3), None]
        d = decide_merge(slots, MergeRules(min_heroes_on_board=0))   # 出厂默认规则
        self.assertEqual({0, 1}, set(d.pair or ()), "默认的最少保留=1 不该挡住幻天使自己")

    def test_搭档的最少保留照常生效(self):
        """万能的是配对资格，不是绕过限制——使用者配的东西必须算数。"""
        slots = [("幻天使", 1), ("天使", 1), None]
        rules = MergeRules(
            min_heroes_on_board=0,
            heroes={"天使": HeroMergeRule(max_star=4, min_keep=1)},
        )
        self.assertIsNone(decide_merge(slots, rules).pair, "天使只有 1 个，用掉就剩 0")


if __name__ == "__main__":
    unittest.main()
