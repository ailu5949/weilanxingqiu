# -*- coding: utf-8 -*-
"""棋盘真的锁死了，而「坐满」判据说没满——僵局通道必须还有一条路能救。

## 实机 2026-09-02

使用者报「当时棋盘满了，而且很多一星剑仙，理论上应该合成，它没合成而且一直卡在
那里」。查下来那一帧：占用 10、**本帧已解锁读成 10**（空格 0）、而
`BoardUnlockFloor` 的下界是 11。`board_full = 10 >= 11` = 假，于是：

- `merge_only_when_full` 挡下剑仙（那份方案配了这条）；
- **`_board_is_stuck(10, 11)` 也是假，僵局通道跟着一起没了。**

而僵局通道正是这种局面的唯一出路——坐满了召唤不进去，不合成格子就永远开不到
12，下一帧读到的还是同一盘。日志每帧重复「没有可合的一对」，一局就此报废。

## 为什么这是设计缺陷而不是识别抖动

`runner._merge_decision_from_slots` 里那段注释写着：

> 判成「没坐满」最多是这个英雄暂时不合，真锁死了还有僵局通道破例（**它用的就是
> 这个数**）

括号里那半句就是 bug。2026-08-10 把 `merge_only_when_full` 从「本帧读数」改成
「下界」，依据正是「还有僵局通道兜着」——**而僵局通道用的是同一个数，一起失效
了**。安全网和它保护的规则挂在同一根绳上。

## 为什么不能简单地让僵局改回本帧读数

下界恒 ≥ 本帧读数，所以「按下界算僵局」是「按本帧算僵局」的真子集，「任一成立」
等价于「只看本帧」。而两次实机故障的输入**从数字上完全分不开**：

    今天    占用 10、本帧已解锁 10、下界 11 —— 真的坐满了
    08-10   占用  7、本帧已解锁  7、下界 10 —— 其实没坐满（3 格被遮挡误判成锁）

改回本帧读数就是把 2026-08-10 那次误合（`merge_only_when_full` 的暴风被合掉）
换条路再犯一遍——僵局的最后一档 `_pick_pair(mergeable, …)` 无视**全部**规则。

## 唯一分得开的维度是时间

遮挡是**瞬时**的（下一帧特效就过去了），真僵局是**永久**的（坐满 → 召唤不进去
→ 不合成 → 下一帧还是同一盘）。所以旁路要求**连着 N 帧**都读到坐满。这与布景
兜底连 10 帧、「拖不动」连 3 帧、降级当队员连 2 帧是同一条。

**下界那条判据一个字都不动**，`merge_only_when_full` 的行为也一个字不动——旁路
只在「下界说没满、本帧说满、而且连着这么多帧都这样」时才补上僵局这一条出路。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules
from wechat_helper.runner import PERSISTENT_STUCK_FRAMES, AutomationRunner

#: 实机那一帧的棋盘：剑仙 5 个（4 个 1 星 + 1 个 2 星）、雪姬 2 个、安妮 1 个。
#: 唯一凑得成的一对是剑仙 1 星，而剑仙同时被「最少保留」与「棋盘未满不合成」挡着。
实机格子 = [
    None, None, ("剑仙", 1), None, ("剑仙", 1), ("雪姬", 1),
    ("安妮", 2), ("雪姬", 3), ("剑仙", 1), ("剑仙", 2), ("剑仙", 1), None,
]
实机规则 = MergeRules(
    heroes={
        "剑仙": HeroMergeRule(max_star=3, min_keep=4, merge_only_when_full=True),
        "雪姬": HeroMergeRule(min_keep=0),
        "安妮": HeroMergeRule(min_keep=0),
    },
    merge_priority=("雪姬", "安妮", "剑仙"),
)


def _runner() -> AutomationRunner:
    from wechat_helper.runtime import RuntimeController

    runner = AutomationRunner.__new__(AutomationRunner)
    from wechat_helper.policy.battle_policy import BoardUnlockFloor

    runner._unlock_floor = BoardUnlockFloor()
    runner._merge_rules = 实机规则
    runner._controller = RuntimeController()
    runner._stuck_streak = 0

    class _直接放行:
        def confirm(self, decision):
            return decision

    runner._forced_confirmer = _直接放行()
    return runner


def _喂一帧(runner, *, 占用: int, 本帧已解锁: int):
    return runner._merge_decision_from_slots(
        实机格子, heroes_on_board=占用, unlocked_slots=本帧已解锁
    )[0]


class 持久僵局Tests(unittest.TestCase):
    def test_下界偏高时_连着若干帧就该救回来(self):
        runner = _runner()
        # 先有一帧把下界推到 11（布景被算成已解锁就是这么来的）。
        _喂一帧(runner, 占用=11, 本帧已解锁=11)

        # 此后每一帧本帧都读成 10/10（坐满），而下界是 11。
        for 第几帧 in range(1, PERSISTENT_STUCK_FRAMES):
            决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)
            self.assertIsNone(
                决策.pair, msg=f"第 {第几帧} 帧就破例了——遮挡是瞬时的，不该这么快"
            )

        决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)
        self.assertIsNotNone(决策.pair, msg="连着这么多帧都坐满，还不救就是整局报废")
        self.assertTrue(决策.forced)

    def test_理由要说清楚它是靠哪个数判的(self):
        """印「坐满 10/11」是自相矛盾的——看日志的人复现不出这个结论。"""
        runner = _runner()
        _喂一帧(runner, 占用=11, 本帧已解锁=11)
        for _ in range(PERSISTENT_STUCK_FRAMES):
            决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)

        self.assertIn("11", 决策.reason)          # 下界
        self.assertIn("10", 决策.reason)          # 本帧读数
        self.assertIn(str(PERSISTENT_STUCK_FRAMES), 决策.reason)

    def test_一帧遮挡不触发_这正是_2026_08_10_那次(self):
        """占用 7、本帧已解锁 7、下界 10——数字上与今天这次完全一样，但它是假的。"""
        runner = _runner()
        _喂一帧(runner, 占用=10, 本帧已解锁=10)

        决策 = _喂一帧(runner, 占用=7, 本帧已解锁=7)

        self.assertIsNone(决策.pair)
        self.assertFalse(决策.forced)

    def test_中途缓过来一帧就重新计数(self):
        """遮挡过去之后画面恢复，连续性就断了——这正是它与真僵局的区别。"""
        runner = _runner()
        _喂一帧(runner, 占用=11, 本帧已解锁=11)
        for _ in range(PERSISTENT_STUCK_FRAMES - 1):
            _喂一帧(runner, 占用=10, 本帧已解锁=10)

        _喂一帧(runner, 占用=9, 本帧已解锁=11)      # 有空格，不是坐满

        决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)
        self.assertIsNone(决策.pair, msg="计数没被打断——那样任何抖动攒够帧数都会破例")

    def test_下界本来就说坐满时走原路_不等这些帧(self):
        """下界与本帧一致时僵局照旧当场成立，一帧都不该等。"""
        runner = _runner()

        决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)

        self.assertIsNotNone(决策.pair)
        self.assertTrue(决策.forced)
        self.assertNotIn("连着", 决策.reason)

    def test_十二格全开时不算僵局(self):
        """12 格全开之后坐满没有出路可言，破例也开不出新格子。"""
        runner = _runner()
        _喂一帧(runner, 占用=12, 本帧已解锁=12)
        for _ in range(PERSISTENT_STUCK_FRAMES + 2):
            决策 = _喂一帧(runner, 占用=12, 本帧已解锁=12)

        self.assertFalse(决策.forced)


class 每局重新起算Tests(unittest.TestCase):
    def test_新的一局要清掉连击(self):
        """上一局攒下的帧数带进新一局，会让新一局一开头就破例。

        **重置之后要重新把下界抬起来才测得到这件事**：下界跟着清掉的话，
        `占用 >= 下界` 当场成立，僵局本来就该走原路触发——那验的是别的事。
        """
        runner = _runner()
        _喂一帧(runner, 占用=11, 本帧已解锁=11)
        for _ in range(PERSISTENT_STUCK_FRAMES - 1):
            _喂一帧(runner, 占用=10, 本帧已解锁=10)

        runner._unlock_floor.reset()
        runner._stuck_streak = 0
        _喂一帧(runner, 占用=11, 本帧已解锁=11)     # 新一局，下界重新长到 11

        决策 = _喂一帧(runner, 占用=10, 本帧已解锁=10)
        self.assertIsNone(决策.pair, msg="上一局的连击带过来了")

    def test_清下界的地方必须同时清连击(self):
        """靠各调用点自己记着是不行的——`_unlock_floor.reset()` 有两处。

        漏掉一处的后果是**新一局一开头就破例合成**，而日志上它长得跟一次正常的
        僵局破例一模一样。所以用扫源码的方式钉住「两者成对出现」。
        """
        import inspect
        import re

        源码 = inspect.getsource(AutomationRunner)
        重置数 = 源码.count("self._unlock_floor.reset()")
        self.assertGreaterEqual(重置数, 2, msg="重置入口少了？")
        成对 = len(
            re.findall(
                r"self\._unlock_floor\.reset\(\)\s*\n\s*self\._stuck_streak = 0",
                源码,
            )
        )
        self.assertEqual(成对, 重置数, msg="有 _unlock_floor.reset() 没跟着清连击")



if __name__ == "__main__":
    unittest.main()
