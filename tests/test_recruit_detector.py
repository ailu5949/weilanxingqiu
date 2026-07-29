# -*- coding: utf-8 -*-
"""招募频道视觉检测：把一帧画面变成 `RecruitSnapshot`。

全部用**真实截图**验证，且每个判据都拿「另一次采集」而不是取材图自己打分。

难度层的识别绕了一圈才找对做法，过程值得留下：**整条标签当模板是行不通的**。
「合作模式-彩虹1层」和「合作模式-彩虹3层」九个字有八个一样，归一化互相关被共通
部分主导——实测两者 1.000 vs 0.997，区分度 0.003，等于抛硬币。收窄到「合作模式-」
之后那一截也只到 0.05。真正管用的是把变化的部分单独拆出来：先判形态（「彩虹」
还是「第」，两组字形完全不同，余量 0.41 以上），再按形态去对应位置读数字（余量
0.33 以上）。

这与宝箱页「幸运文案」、失败页「双倍奖励按钮」是同一类教训：锚点框住了会变的
内容，或者框住的内容在两个状态里根本一样，靠调阈值救不回来。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.recruit_detector import RecruitDetector

SHOTS = "用户游戏截图/组队当队员/"

#: 有「选择难度」控件的招募频道（同一账号的四次采集，列表内容各不相同）。
WITH_PICKER = (
    "聊天窗_招募频道.png",
    "招募频道_过滤后的其他人员发起的组队.png",
    "招募频道_点击加入提示错误【该队伍已经满员】.png",
    "招募频道_点击弹框外空白处，关闭选择难度.png",
)

#: 关卡打得少的账号：招募频道里**根本没有**难度筛选控件，客户区尺寸也不同。
WITHOUT_PICKER = (
    "无难度选择的账号招募频道截图.png",
    "无难度选择的账号招募频道截图_2.png",
)


def _frame(name: str) -> Image.Image:
    with Image.open(SHOTS + name) as source:
        return source.convert("RGB")


class PickerPresenceTests(unittest.TestCase):
    """有没有「选择难度」这个控件。

    这不是「识别失败」的同义词——页面上本来就没有它。两者混为一谈的话，
    整条队员路线在低关卡账号上会一直等一个永远不会出现的控件。
    """

    def test_detects_the_control_when_it_is_there(self):
        detector = RecruitDetector.build()

        for name in WITH_PICKER:
            with self.subTest(截图=name):
                self.assertTrue(detector.detect(_frame(name)).picker_present)

    def test_reports_its_absence_on_low_progress_accounts(self):
        detector = RecruitDetector.build()

        for name in WITHOUT_PICKER:
            with self.subTest(截图=name):
                self.assertFalse(detector.detect(_frame(name)).picker_present)


class JoinButtonTests(unittest.TestCase):
    """最底部那个「加入」按钮。

    x 方向确实是固定的（六张采集全在 0.611），但 y 不是：列表可以停在任意
    滚动位置，实测最底部的完整按钮出现在 0.584~0.793 之间。差别有两个来源——
    列表本身的滚动偏移（一个卡片间距 0.207），以及**没有难度筛选控件的账号
    列表区更高**，卡片整体下移。因此在一段比一个卡片间距更高的区间里搜，
    保证里面一定有一个完整按钮，再取最靠下的那个。
    """

    def test_finds_a_button_on_every_capture_that_has_teams(self):
        detector = RecruitDetector.build()
        names = WITH_PICKER + ("无难度选择的账号招募频道截图_2.png",)

        for name in names:
            with self.subTest(截图=name):
                point = detector.detect(_frame(name)).join_point

                self.assertIsNotNone(point, msg="列表里明明有队伍却没找到「加入」")

    def test_an_empty_list_yields_no_button_rather_than_a_guess(self):
        """空列表不是异常，但**绝不能**因此点一个猜出来的位置。"""
        detector = RecruitDetector.build()

        snapshot = detector.detect(_frame("无难度选择的账号招募频道截图.png"))

        self.assertIsNone(snapshot.join_point)

    def test_no_button_is_reported_on_pages_that_are_not_the_recruit_channel(self):
        detector = RecruitDetector.build()

        for name in ("聊天窗_公会频道.png", "加入队伍后.png", "待开始挑战页面.png"):
            with self.subTest(截图=name):
                self.assertIsNone(detector.detect(_frame(name)).join_point)

    def test_the_button_is_the_bottom_most_one(self):
        """要抢的是最新的队伍，而最新的在最下面。"""
        detector = RecruitDetector.build()
        frame = _frame("招募频道_过滤后的其他人员发起的组队.png")

        point = detector.detect(frame).join_point

        self.assertGreater(point[1] / frame.height, 0.70)
        self.assertAlmostEqual(point[0] / frame.width, 0.611, delta=0.02)


class DifficultyRowTests(unittest.TestCase):
    """难度弹框里当前可见的 5 行。"""

    def test_reads_the_rainbow_rows_on_first_open(self):
        """刚点开时第一可见行是彩虹1层，往下依次是彩虹2~5层。"""
        detector = RecruitDetector.build()

        rows = detector.detect(_frame("初始进入的难度选择.png")).visible_layers

        self.assertEqual(
            [row.name for row in rows],
            ["彩虹1层", "彩虹2层", "彩虹3层", "彩虹4层", "彩虹5层"],
        )
        self.assertEqual([row.ticked for row in rows], [False] * 5)

    def test_reads_a_scrolled_and_partly_ticked_view(self):
        detector = RecruitDetector.build()

        rows = detector.detect(
            _frame("招募频道_选择难度_勾选上已经配置的难度层数.png")
        ).visible_layers

        self.assertEqual(
            [(row.name, row.ticked) for row in rows],
            [
                ("第10层", True),
                ("第11层", True),
                ("第12层", True),
                ("彩虹1层", False),
                ("彩虹2层", False),
            ],
        )

    def test_the_same_rows_read_as_unticked_before_they_are_ticked(self):
        """`拖动后` 是**拖到位、还没勾**的状态，与 `已勾选` 是同样的三行。

        两张摆在一起才真正验证了勾选判据：同样的第10~12层，一张全勾、一张
        全没勾（实测绿色像素占比 0.181~0.187 对 0.000）。只看其中一张的话，
        判据完全可能是在认那三个层名而不是在认勾。
        """
        detector = RecruitDetector.build()

        rows = detector.detect(
            _frame("招募频道_根据配置的层数，往下拖动到对应层数位置.png")
        ).visible_layers

        self.assertEqual(
            [(row.name, row.ticked) for row in rows[:3]],
            [("第10层", False), ("第11层", False), ("第12层", False)],
        )

    def test_every_row_carries_a_click_point_inside_its_own_row(self):
        """点错行就是勾错层，而且看日志完全正常。"""
        detector = RecruitDetector.build()
        frame = _frame("初始进入的难度选择.png")

        rows = detector.detect(frame).visible_layers

        ys = [row.point[1] for row in rows]
        self.assertEqual(ys, sorted(ys))
        for earlier, later in zip(ys, ys[1:]):
            self.assertGreater(later - earlier, 40)

    def test_no_rows_when_the_picker_is_closed(self):
        """弹框没开时那块地方是别人的队伍卡片，读出行来就会去点卡片。"""
        detector = RecruitDetector.build()

        for name in WITH_PICKER + WITHOUT_PICKER:
            with self.subTest(截图=name):
                self.assertEqual(detector.detect(_frame(name)).visible_layers, ())

    def test_an_unknown_layer_is_reported_as_unnamed_rather_than_guessed(self):
        """没有字模的层（例如第 6 层）必须留空，绝不能凑一个最接近的。

        凑出来的后果是勾上一个**没配置过的**难度，而日志里看起来一切正常。
        """
        detector = RecruitDetector.build()
        # 把第一行的数字区涂掉，制造一个"认不出"的行。
        frame = _frame("初始进入的难度选择.png")
        frame.paste((90, 80, 60), (330, 610, 360, 645))

        rows = detector.detect(frame).visible_layers

        self.assertIsNone(rows[0].name)
        self.assertEqual([row.name for row in rows[1:]], ["彩虹2层", "彩虹3层", "彩虹4层", "彩虹5层"])


class ScrollGestureTests(unittest.TestCase):
    def test_the_gesture_is_offered_while_the_picker_is_open(self):
        detector = RecruitDetector.build()

        snapshot = detector.detect(_frame("初始进入的难度选择.png"))

        self.assertIsNotNone(snapshot.scroll_from)
        self.assertIsNotNone(snapshot.scroll_to)

    def test_the_gesture_moves_the_content_down_to_reveal_the_rows_above(self):
        """普通层在彩虹段**上方**，方向记反了的表现是「一直勾不到」。"""
        detector = RecruitDetector.build()

        snapshot = detector.detect(_frame("初始进入的难度选择.png"))

        self.assertGreater(snapshot.scroll_to[1], snapshot.scroll_from[1])

    def test_the_gesture_stays_clear_of_the_checkbox_column(self):
        """拖动要是被当成点击，落在复选框上就会误勾/误撤一层。"""
        detector = RecruitDetector.build()
        frame = _frame("初始进入的难度选择.png")

        snapshot = detector.detect(frame)
        rows = snapshot.visible_layers

        checkbox_x = rows[0].point[0] / frame.width
        for point in (snapshot.scroll_from, snapshot.scroll_to):
            self.assertLess(point[0] / frame.width, checkbox_x - 0.05)

    def test_no_gesture_when_the_picker_is_closed(self):
        detector = RecruitDetector.build()

        snapshot = detector.detect(_frame("聊天窗_招募频道.png"))

        self.assertIsNone(snapshot.scroll_from)


if __name__ == "__main__":
    unittest.main()
