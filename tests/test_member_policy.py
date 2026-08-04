# -*- coding: utf-8 -*-
"""队员路线的纯逻辑决策。

抢队伍与队长路线的取舍正好相反：队长那边是「宁可暂停不盲点」，这边却必须**快**
——招募列表动态刷新、最新的在最下面、很多人抢，慢一步队伍就满了。因此这里的
用例主要在守两件事：节奏对不对，以及「满员」被当成常态而不是异常。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.member_policy import (
    JoinPacing,
    all_layers_ticked,
    layers_still_to_tick,
    next_join_delay,
)


class JoinPacingTests(unittest.TestCase):
    """点【加入】的节奏：先快后慢，总时长有上限。

    使用者最初的说法是「每 500ms 点一次，点 50 次后停，保持一定频率点击」。
    这里换成**时间预算**而不是次数——次数在不同刷新速度、不同机器上含义会漂
    （识别慢的机器点 50 次可能已经过去两分钟），而「抢了多久」才是真正关心的量。
    50 次 × 500ms ≈ 25 秒，所以快节奏阶段就定 25 秒，原意不变。
    """

    def test_starts_fast(self):
        self.assertEqual(next_join_delay(0.0), 0.5)

    def test_still_fast_just_before_the_phase_ends(self):
        self.assertEqual(next_join_delay(24.9), 0.5)

    def test_slows_down_after_the_fast_phase(self):
        """抢不到还继续高频点，既没用又是「非人操作」的特征。"""
        self.assertEqual(next_join_delay(25.0), 2.0)

    def test_gives_up_the_round_when_the_budget_runs_out(self):
        """返回 None 是「这一轮到点了」，**不替调用方决定**是重来还是停手。"""
        self.assertIsNone(next_join_delay(180.0))

    def test_the_budget_boundary_is_inclusive(self):
        self.assertIsNotNone(next_join_delay(179.9))
        self.assertIsNone(next_join_delay(180.1))

    def test_pacing_is_configurable(self):
        pacing = JoinPacing(
            fast_interval_seconds=0.3,
            fast_phase_seconds=10.0,
            slow_interval_seconds=1.0,
            total_budget_seconds=30.0,
        )

        self.assertEqual(next_join_delay(5.0, pacing), 0.3)
        self.assertEqual(next_join_delay(15.0, pacing), 1.0)
        self.assertIsNone(next_join_delay(30.0, pacing))

    def test_nonsense_pacing_is_refused_at_construction(self):
        """预算比快节奏阶段还短的话，慢节奏永远轮不到——配置写错了要当场知道。"""
        with self.assertRaises(ValueError):
            JoinPacing(fast_phase_seconds=60.0, total_budget_seconds=30.0)

        with self.assertRaises(ValueError):
            JoinPacing(fast_interval_seconds=0.0)

    def test_negative_elapsed_is_refused(self):
        with self.assertRaises(ValueError):
            next_join_delay(-1.0)


class DifficultyTickTests(unittest.TestCase):
    """按配置勾选难度层。

    只管「该勾还没勾」的，不管多勾的：少勾一个会让本该能进的队伍被筛掉，而且
    **完全没有痕迹可查**；多勾一个的后果是可能进到别的层，那还能在进队后另行
    拦截。两害相权，先保证该勾的都勾上。
    """

    def test_lists_what_is_still_missing_in_configured_order(self):
        todo = layers_still_to_tick(("第10层", "第11层", "第12层"), frozenset({"第11层"}))

        self.assertEqual(todo, ("第10层", "第12层"))

    def test_nothing_to_do_when_everything_is_ticked(self):
        configured = ("第10层", "彩虹1层")

        self.assertEqual(layers_still_to_tick(configured, frozenset(configured)), ())
        self.assertTrue(all_layers_ticked(configured, frozenset(configured)))

    def test_extra_ticks_are_not_reported_as_work(self):
        """画面上多勾了别的层不归这里管——它不会让该勾的漏掉。"""
        todo = layers_still_to_tick(("第10层",), frozenset({"第10层", "彩虹2层"}))

        self.assertEqual(todo, ())

    def test_rainbow_layers_are_just_names(self):
        todo = layers_still_to_tick(("彩虹1层", "彩虹2层"), frozenset({"彩虹1层"}))

        self.assertEqual(todo, ("彩虹2层",))

    def test_not_done_while_anything_is_missing(self):
        self.assertFalse(all_layers_ticked(("第10层", "第11层"), frozenset({"第10层"})))



class OptionalDifficultyPickerTests(unittest.TestCase):
    """没有「选择难度」控件的账号要**整段跳过**，不能卡住。

    关卡打得少的账号，招募频道里根本不显示难度筛选（实机截图
    `无难度选择的账号招募频道截图.png`）。使用者的原话：「这个时候选择的难度就
    可以不用管了，不然还要匹配对话框中的难度层数太麻烦，有队就进就行了」。

    这与队长路线「拿不准就暂停」的取舍**刻意不同**：这里拿不准的只是一个筛选
    条件，跳过它最坏是进到别的层的队伍；而暂停的代价是整条队员路线在这类账号上
    完全不可用。
    """

    def test_skips_when_the_picker_is_absent(self):
        from wechat_helper.policy.member_policy import difficulty_filter_applies

        self.assertFalse(difficulty_filter_applies(False, ("第10层", "第11层")))

    def test_applies_when_the_picker_is_there_and_layers_are_configured(self):
        from wechat_helper.policy.member_policy import difficulty_filter_applies

        self.assertTrue(difficulty_filter_applies(True, ("第10层",)))

    def test_nothing_configured_means_nothing_to_do(self):
        from wechat_helper.policy.member_policy import difficulty_filter_applies

        self.assertFalse(difficulty_filter_applies(True, ()))

    def test_the_first_visible_row_on_open_is_recorded(self):
        """首次点开停在彩虹1层，普通层在它**上方**——滚动方向全靠这条。"""
        from wechat_helper.policy.member_policy import FIRST_VISIBLE_LAYER_ON_OPEN

        self.assertEqual(FIRST_VISIBLE_LAYER_ON_OPEN, "彩虹1层")


if __name__ == "__main__":
    unittest.main()


class 拖动方向要看目标在哪一边Tests(unittest.TestCase):
    """难度列表**两个方向都得能拖**。

    实机撞上的：拖动方向写死成「往上翻」（普通层在彩虹段上方）。配第10~12层时
    碰巧是对的，配彩虹6层及以下就永远找不到——它们在初始视野（彩虹1~5层）**下面**，
    程序却一路往上翻到第1层，然后把剩下的拖动次数全烧在顶端。使用者看到的正是
    「滑到第一层，然后还一直往上拖」。
    """

    def test_层名能算出先后(self):
        from wechat_helper.policy.member_policy import layer_sort_key

        self.assertLess(layer_sort_key("第1层"), layer_sort_key("第12层"))
        self.assertLess(layer_sort_key("第12层"), layer_sort_key("彩虹1层"))
        self.assertLess(layer_sort_key("彩虹9层"), layer_sort_key("彩虹13层"))

    def test_认不出的层名给None(self):
        from wechat_helper.policy.member_policy import layer_sort_key

        self.assertIsNone(layer_sort_key("地狱3层"))
        self.assertIsNone(layer_sort_key(None))

    def test_目标在上面就往上翻(self):
        from wechat_helper.policy.member_policy import scroll_direction

        direction = scroll_direction(
            remaining=("第10层",), visible=("彩虹1层", "彩虹2层", "彩虹3层")
        )

        self.assertEqual(direction, "up")

    def test_目标在下面就往下翻(self):
        """这一支原先根本不存在——写死单向的后果就在这里。"""
        from wechat_helper.policy.member_policy import scroll_direction

        direction = scroll_direction(
            remaining=("彩虹8层",), visible=("彩虹1层", "彩虹2层", "彩虹3层")
        )

        self.assertEqual(direction, "down")

    def test_上下都有时先往上(self):
        """先把一个方向走完再回头，比来回横跳强。"""
        from wechat_helper.policy.member_policy import scroll_direction

        direction = scroll_direction(
            remaining=("第10层", "彩虹8层"), visible=("彩虹1层", "彩虹2层")
        )

        self.assertEqual(direction, "up")

    def test_一行都认不出时不猜方向(self):
        from wechat_helper.policy.member_policy import scroll_direction

        self.assertIsNone(scroll_direction(remaining=("第10层",), visible=()))
        self.assertIsNone(
            scroll_direction(remaining=("第10层",), visible=(None, None))
        )

    def test_目标就在视野里时不用拖(self):
        from wechat_helper.policy.member_policy import scroll_direction

        direction = scroll_direction(
            remaining=("彩虹2层",), visible=("彩虹1层", "彩虹2层", "彩虹3层")
        )

        self.assertIsNone(direction)
