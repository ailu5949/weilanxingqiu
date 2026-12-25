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

from PIL import Image, ImageChops

from wechat_helper.vision import REFERENCE_CLIENT_SIZE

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
    """按**运行时的方式**加载画面：不是参考尺度就等比缩放过去。

    这一步曾经没有，于是本模块测的是一条 runner 从不走的路径——`AutomationRunner.tick`
    每帧都会先缩放到 `REFERENCE_CLIENT_SIZE` 再识别，而全部字模取材截图都是
    561×1040。两者差 6.6%，对整块文字锚点无所谓，对一位数的字模却是致命的：
    实测「彩虹5层」在自己的取材截图上被判成「彩虹7层」（0.880 vs 0.856）。
    表现就是实机上难度层认不出、一直拖到底也匹配不上，而单测全绿。
    """
    with Image.open(SHOTS + name) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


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
        from wechat_helper.recruit_detector import _RAINBOW_DIGIT_BOX, _sub_box

        detector = RecruitDetector.build()
        # 把第一行的数字区涂掉，制造一个"认不出"的行。
        #
        # 涂哪儿**从识别器自己的行几何算**，不写死像素：原先写的是 561x1040 上
        # 量出来的 (330,610,360,645)，画面归一化到参考尺度之后就涂空了，这条
        # 用例于是悄悄失去意义（涂了个寂寞，五行照样全认得出）。
        frame = _frame("初始进入的难度选择.png")
        box = _sub_box(detector._row_region(0), _RAINBOW_DIGIT_BOX)  # noqa: SLF001
        frame.paste((90, 80, 60), box.to_pixels(frame.width, frame.height))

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

    def test_一次只拖一行(self):
        """实机故障：原先一次拖过**四行**（整屏），配合游戏自带的惯性滚动直接飞过头。

        日志里的样子是来回荡、永远停不到目标层：需要第8~12层，这一屏是彩虹2~7层，
        往上拖一次就到了第2~6层（整段跨过去了），再往下拖又回到彩虹段，如此反复，
        最后拖动次数用光。使用者的原话是「一拖下去松开鼠标就会滚动很远，根本找不到
        我设定的层级」。

        一次一行之后，越过目标层最多也就一行，下一帧就能纠正回来。慢一点没关系——
        拖动次数本来就有上限，而**拖过头是不可恢复的浪费**（回头又得再拖一次，且同样
        可能过头）。
        """
        detector = RecruitDetector.build()
        frame = _frame("初始进入的难度选择.png")

        snapshot = detector.detect(frame)
        rows = snapshot.visible_layers

        pitch = rows[1].point[1] - rows[0].point[1]
        moved = snapshot.scroll_to[1] - snapshot.scroll_from[1]

        self.assertAlmostEqual(moved, pitch, delta=2)

    def test_the_gesture_stays_clear_of_the_checkbox_column(self):
        """拖动要是被当成点击，落在复选框上就会误勾/误撤一层。"""
        detector = RecruitDetector.build()
        frame = _frame("初始进入的难度选择.png")

        snapshot = detector.detect(frame)
        rows = snapshot.visible_layers

        checkbox_x = rows[0].point[0] / frame.width
        for point in (snapshot.scroll_from, snapshot.scroll_to):
            self.assertLess(point[0] / frame.width, checkbox_x - 0.05)

    def test_读不出行也照样给出拖动坐标(self):
        """**行读不出来，正是最需要拖的那一刻。**

        起止点是纯几何算出来的，从来不依赖读到了什么行；扣下来只是拿「行读得出」
        当「弹框开着」的信号——而那个信号恰恰会在列表停在半行位置时失效（行距
        55 像素，行内搜索余量 19，实测偏移 22 像素起五行全部读不出）。于是最需要
        拖的那一帧反而不给坐标，不拖列表就永远停在那儿，下一帧还是读不出来。

        实机上就这么停住了：日志里一句「还差 …，但没量出拖动坐标，这一帧不拖」，
        之后 `_log_wait_once` 连这句都不再打，20 秒空白到人按暂停。

        「弹框开着没有」改由页面状态回答（`_decide_difficulty_picker` 只在
        `RECRUIT_DIFFICULTY_PICKER` 上跑），比这个副作用式的信号可靠。
        """
        detector = RecruitDetector.build()
        frame = ImageChops.offset(_frame("初始进入的难度选择.png"), 0, 25)

        snapshot = detector.detect(frame)

        # 2026-12-20 起形态搜索放宽到半行，偏 25 像素现在读得出行；手势照样不依赖读到什么。
        self.assertIsNotNone(snapshot.scroll_from)
        self.assertIsNotNone(snapshot.scroll_to)

    def test_招募频道上也给坐标_但那一页没人会去拖(self):
        """手势是纯几何，哪一页都算得出来。不在这一层拦，是因为拦不准。

        真正管住「别在招募频道上拖」的是状态机：只有 `RECRUIT_DIFFICULTY_PICKER`
        那一支会产生拖动意图，见
        `tests/test_member_workflow.py::招募频道上永远不拖列表Tests`。
        """
        detector = RecruitDetector.build()

        snapshot = detector.detect(_frame("聊天窗_招募频道.png"))

        self.assertIsNotNone(snapshot.scroll_from)


if __name__ == "__main__":
    unittest.main()


class 全部难度层都认得出Tests(unittest.TestCase):
    """招募频道的难度弹框：**每一层都要有字模**。

    没有字模的层配了也永远勾不上，而且不报错——程序照跑、日志安静、那一层永远
    匹配不上。此前只有 8 层有取材（彩虹1~5层、第10~12层），实机滚一遍弹框才发现
    游戏里其实有 **25 层**：第1~12层 + 彩虹1~13层。

    `彩虹10~13层` 还暴露了一个几何缺陷：数字框只有一位数宽，四个两位数全被裁成
    「1」，互相分不开、还与彩虹1层撞车。加宽之后单位数裁到「1层」、两位数裁到
    「10」，才真正区分得开。
    """

    #: 每张实机截图那一屏的五行分别是哪几层。相邻两张刻意重叠一行——
    #: 重叠行是**跨截图的独立验证**：字模取自 A 图，却要在 B 图上也认得出。
    _SHOTS = {
        "ScreenShot_2026-08-04_181705_464.png": (
            "第1层", "第2层", "第3层", "第4层", "第5层"),
        "ScreenShot_2026-08-04_181725_863.png": (
            "第5层", "第6层", "第7层", "第8层", "第9层"),
        "ScreenShot_2026-08-04_181739_274.png": (
            "第9层", "第10层", "第11层", "第12层", "彩虹1层"),
        "ScreenShot_2026-08-04_181749_444.png": (
            "彩虹1层", "彩虹2层", "彩虹3层", "彩虹4层", "彩虹5层"),
        "ScreenShot_2026-08-04_181805_899.png": (
            "彩虹5层", "彩虹6层", "彩虹7层", "彩虹8层", "彩虹9层"),
        "ScreenShot_2026-08-04_181818_826.png": (
            "彩虹9层", "彩虹10层", "彩虹11层", "彩虹12层", "彩虹13层"),
        # 2026-10-09 手机截图（按弹框自己的几何缩到参考尺度）。第 0 行彩虹13层用的是
        # 客户端截图的老字模——**跨来源**的独立验证；14~17 只有这一张，没有留出集。
        "手机截图_彩虹13~17层_已按弹框缩放.png": (
            "彩虹13层", "彩虹14层", "彩虹15层", "彩虹16层", "彩虹17层"),
        # 2026-10-09 真正的 9:16 应用窗口截图（裁壳补边，无需缩放）。15、16、17 三行的字模来自
        # 上面那张手机截图——在这里读得对，是手机缩放取材的**跨来源留出验证**；18、19 取自这张。
        "应用窗口_彩虹15~19层.png": (
            "彩虹15层", "彩虹16层", "彩虹17层", "彩虹18层", "彩虹19层"),
        # 2026-12-12 小程序截图：18、19 两行是跨来源留出，20~22 取自这张。
        "小程序_彩虹18~22层.png": (
            "彩虹18层", "彩虹19层", "彩虹20层", "彩虹21层", "彩虹22层"),
    }

    @classmethod
    def setUpClass(cls):
        from wechat_helper.recruit_detector import RecruitDetector

        cls.detector = RecruitDetector.build()

    def _frame(self, name: str):
        from PIL import Image

        with Image.open("用户游戏截图/难度关卡选择/" + name) as image:
            frame = image.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        return frame

    def test_三十四层全部有字模(self):
        """第1~12层 + 彩虹1~22层，与 `config/难度层清单.json` 一一对应。"""
        from wechat_helper.recruit_detector import RECOGNIZABLE_LAYERS

        期望 = tuple(f"第{i}层" for i in range(1, 13)) + tuple(
            f"彩虹{i}层" for i in range(1, 23)
        )

        self.assertEqual(sorted(RECOGNIZABLE_LAYERS), sorted(期望))

    def test_每一屏的五行都认得出(self):
        for name, 期望 in self._SHOTS.items():
            with self.subTest(截图=name):
                rows = self.detector.detect(self._frame(name)).visible_layers

                self.assertEqual(tuple(row.name for row in rows), 期望)

    def test_行整体偏移时一位数的层也要认得出(self):
        """实机 2026-08-06 12:30 卡死的那一屏，作为**留出集**（不做字模）。

        真值是 第7层、第8层☑、第9层、第10层☑、第11层☑，程序读成
        `第1层、第3层、第3层、第10层、第11层`，勾选还一个都没认出来。
        随后「还差 第9层，但看不出它们在哪一边」——第9层被读成了第3层，于是
        目标同时出现在视野两侧，方向算不出来，这一页再也出不去。

        两个原因叠在一起：

        1. **整行位置偏移了 16~20 像素**（列表停在半行位置），而只有「形态」
           那一步跟着偏移走（它靠 `match_tolerant` 的余量滑过去）；层名、
           勾选、点击点三处仍按登记位置算。勾选因此全判成未勾——实测绿色
           占比 0.009/0.015/0.019，门槛 0.05；对齐之后是 0.160~0.176。
        2. **一位数的数字框里带着「层」字的一部分**，而所有行的「层」都一样，
           归一化互相关被它主导：第7层被判成第1层 0.811、真值第7层排不进前三，
           五个候选全挤在 0.73~0.84。两位数框里是两个数字、没有「层」，所以
           第10/11层照样认得出（领先 0.34）。收窄到只裁数字之后，这三行是
           0.967~0.984、领先 0.23~0.30。

        既有的跨截图验证漏掉这一类，是因为那六张取材截图的行位都是对齐的
        （实测 −3~−6 像素），余量 0.02 够用；偏移一大就全翻。
        """
        from PIL import Image

        with Image.open(
            "用户游戏截图/测试/ScreenShot_2026-08-06_123124_455.png"
        ) as image:
            frame = image.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)

        rows = self.detector.detect(frame).visible_layers

        self.assertEqual(
            tuple(row.name for row in rows),
            ("第7层", "第8层", "第9层", "第10层", "第11层"),
        )
        self.assertEqual(
            tuple(row.ticked for row in rows),
            (False, True, False, True, True),
        )

    def test_手机截图里的勾选状态也读得对(self):
        """那一屏彩虹13、14 打着勾，15~17 没勾——缩放之后复选框的绿色占比判据照样成立。"""
        rows = self.detector.detect(
            self._frame("手机截图_彩虹13~17层_已按弹框缩放.png")
        ).visible_layers

        self.assertEqual(tuple(row.ticked for row in rows), (True, True, False, False, False))

    def test_还没有字模的两位数层读不出_不会被读成别的层(self):
        """**游戏再加层、清单补了而字模没补时的表现**：拿掉 16、17 的字模，那两行原先被读成
        彩虹10层（0.830）与彩虹12层（0.808），越过 0.80 的门槛——读出一个确定的错层名
        比读不出来危险得多。两位数现在要 0.90，真正的正例是 0.967~1.000。"""
        from wechat_helper import recruit_detector as rd

        原 = rd._LAYER_SAMPLES
        rd._LAYER_SAMPLES = tuple(
            s for s in 原 if not s[2] in ("彩虹16层", "彩虹17层")
        )
        try:
            探测 = rd.RecruitDetector.build()
            rows = 探测.detect(
                self._frame("手机截图_彩虹13~17层_已按弹框缩放.png")
            ).visible_layers
        finally:
            rd._LAYER_SAMPLES = 原
        名字 = [row.name for row in rows]

        self.assertEqual(名字[0], "彩虹13层")  # 有字模的照样读得出
        self.assertEqual(名字[3:], [None, None], f"被读成了别的层：{名字}")

    def test_两位数的彩虹层互不混淆(self):
        """加宽数字框之前这四层全被裁成「1」，会互相认错、还会认成彩虹1层。
        认错难度层的后果是勾上一个没配置过的层，而日志里一切正常。"""
        rows = self.detector.detect(
            self._frame("ScreenShot_2026-08-04_181818_826.png")
        ).visible_layers
        名字 = [row.name for row in rows]

        self.assertEqual(len(set(名字)), 5, f"五行认出了重复的层名：{名字}")
        self.assertNotIn("彩虹1层", 名字)
