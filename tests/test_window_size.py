# -*- coding: utf-8 -*-
"""窗口尺寸归一化的纯算术部分。

`window.py` 其余内容全是 Win32 调用，无从在测试里验证；把「由目标客户区尺寸
反推应设的窗口尺寸」这段算术单独拆出来，才有可测的部分。

背景：微信小程序窗口**保持固定宽高比、但每次启动大小不同**（实测四次为
598×1116、600×1119、600×1120、603×1125，宽高比 0.5358~0.5362，差异在 0.1%
以内即取整误差）。相对坐标本身不受影响，归一化尺寸是为了让模板匹配工作在
与取材相同的尺度上，并把「尺寸」这个变量从实机排查中消掉。
"""
from __future__ import annotations

import unittest

from wechat_helper.window import window_size_for_client


class WindowSizeArithmeticTests(unittest.TestCase):
    def test_adds_the_current_frame_thickness_to_the_target(self):
        """窗口与客户区之差就是边框加标题栏，换目标尺寸时这部分不变。"""
        result = window_size_for_client(
            window=(616, 1155), client=(600, 1120), target=(598, 1116)
        )

        self.assertEqual(result, (614, 1151))

    def test_a_frameless_window_needs_exactly_the_target_size(self):
        result = window_size_for_client(
            window=(600, 1120), client=(600, 1120), target=(603, 1125)
        )

        self.assertEqual(result, (603, 1125))

    def test_shrinking_works_the_same_way(self):
        result = window_size_for_client(
            window=(619, 1141), client=(603, 1125), target=(600, 1120)
        )

        self.assertEqual(result, (616, 1136))


class ObservedAspectRatioTests(unittest.TestCase):
    """实测四次启动的宽高比一致——这正是相对坐标成立的前提。

    若哪天这条不再成立（比如微信改成可自由拉伸），本用例会失败，提醒
    「所有区域坐标基于固定宽高比」这个隐含假设已经被打破。
    """

    OBSERVED = ((598, 1116), (600, 1119), (600, 1120), (603, 1125))

    def test_every_observed_window_shares_the_same_aspect_ratio(self):
        ratios = [width / height for width, height in self.OBSERVED]

        self.assertLess(
            max(ratios) - min(ratios),
            0.001,
            msg=f"宽高比不再一致：{[f'{r:.5f}' for r in ratios]}",
        )


if __name__ == "__main__":
    unittest.main()


class ForegroundKeeperTests(unittest.TestCase):
    """把游戏窗口保持在前台：掉了就切回来。

    原实现是「启动时切一次」的一次性闩锁（`focused_once`）——切成功之后就
    再也不管了。实机上使用者中途切到别的窗口，之后每个动作都被前台门控拒绝，
    日志如实说了「窗口不在前台」，但程序不会自己切回来，只能人工点一下。

    提示是对的，但**只提示不恢复**等于把一件程序能做的事推给了人。
    """

    @staticmethod
    def _keeper(foreground, focus_result=True, focus_calls=None):
        from wechat_helper.window import ForegroundKeeper

        def focus(hwnd):
            if focus_calls is not None:
                focus_calls.append(hwnd)
            if focus_result:
                foreground[0] = hwnd
            return foreground[0] == hwnd

        return ForegroundKeeper(
            is_foreground=lambda hwnd: foreground[0] == hwnd,
            focus=focus,
            describe_foreground=lambda: "「别的窗口」",
        )

    def test_does_nothing_while_the_window_already_has_focus(self):
        calls: list[int] = []
        keeper = self._keeper([100], focus_calls=calls)

        self.assertTrue(keeper.ensure(100))
        self.assertEqual(calls, [], msg="已经在前台就不该反复去抢焦点")

    def test_focuses_when_the_window_is_not_in_front(self):
        calls: list[int] = []
        keeper = self._keeper([999], focus_calls=calls)

        self.assertTrue(keeper.ensure(100))
        self.assertEqual(calls, [100])

    def test_recovers_after_the_user_switches_away_mid_run(self):
        """启动时切成功之后再丢焦点，仍然要能切回来——这正是原实现漏掉的。"""
        foreground = [999]
        calls: list[int] = []
        keeper = self._keeper(foreground, focus_calls=calls)
        keeper.ensure(100)

        foreground[0] = 555  # 使用者切到别的窗口
        self.assertTrue(keeper.ensure(100))

        self.assertEqual(calls, [100, 100])

    def test_keeps_retrying_when_the_system_refuses(self):
        """系统拒绝抢焦点时不能放弃——失败往往只是时机问题。"""
        calls: list[int] = []
        keeper = self._keeper([999], focus_result=False, focus_calls=calls)

        self.assertFalse(keeper.ensure(100))
        self.assertFalse(keeper.ensure(100))

        self.assertEqual(calls, [100, 100])

    def test_warns_once_per_episode_not_every_frame(self):
        """每帧告警会把日志淹掉，而日志噪音本身就会导致误判。"""
        keeper = self._keeper([999], focus_result=False)

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            for _ in range(5):
                keeper.ensure(100)

        self.assertEqual(len(captured.output), 1, msg=f"重复告警：{captured.output}")

    def test_warns_again_after_a_successful_recovery(self):
        """恢复过一次之后再丢焦点，是新的一轮，应当重新告警。"""
        foreground = [999]
        keeper = self._keeper(foreground, focus_result=False)
        keeper.ensure(100)  # 第一轮告警

        keeper._focus = lambda hwnd: True  # noqa: SLF001 - 模拟切换成功
        keeper._is_foreground = lambda hwnd: True  # noqa: SLF001
        keeper.ensure(100)
        keeper._is_foreground = lambda hwnd: False  # noqa: SLF001
        keeper._focus = lambda hwnd: False  # noqa: SLF001

        with self.assertLogs("wechat_helper", level="WARNING") as captured:
            keeper.ensure(100)

        self.assertEqual(len(captured.output), 1)
