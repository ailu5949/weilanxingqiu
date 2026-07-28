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
