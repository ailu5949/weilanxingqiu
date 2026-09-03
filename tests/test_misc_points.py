# -*- coding: utf-8 -*-
"""洗炼那几个入口点在不在正确的东西上。

**这类错误没有任何自动手段能发现**：点击发得出去、门控放行、日志写着 executed，
只是游戏那边什么都没发生。矿鼠之家入口点在牌子上而不是建筑上，就这么跑到实机
上去了——而矿里正躺着 1891 个待收的晶体。

所以拿截图互相验证，断言点落在该落的东西上。
**这条测试证明不了游戏会接受这一下，只证明它落在那个东西上；真正的验收在实机。**

## 区域键名为什么不是「国王图标入口」这类友好名字

`point_source()`（`runner.py`）按**动作字符串本身**去查 `regions[action]`——
不是查一个另起的展示名。`ACTION_ENTER_KING` 的值就是 `"国王图标"`
（见 `daily_workflow.ACTION_ENTER_MINE = "矿鼠之家入口"` 那种先例：区域键名
=动作值，逐字一致）。这里统一从 `misc_workflow` 直接导入常量再用作键名，
不手写字符串字面量——手写的话，常量哪天改了名字，这份测试也不会跟着红。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import load_regions_config
from wechat_helper.misc_workflow import (
    ACTION_CANCEL_HIT,
    ACTION_ENTER_KING,
    ACTION_OPEN_EQUIP_ENHANCE,
    ACTION_OPEN_REFORGE_TAB,
)
from wechat_helper.daily_workflow import ACTION_BACK_ARROW


class 入口坐标Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.regions = load_regions_config()

    def test_四个新区域都登记了(self):
        # `ACTION_OPEN_EQUIP_ENHANCE` 原先叫「强化按钮」，与战斗页的
        # `ACTION_OPEN_UPGRADE` 撞了同一个字符串——那时它虽然「存在」于点表
        # 里，指向的却是战斗强化选卡面板的坐标，不是国王视图这颗按钮的。
        # 撞车已修（改名为「国王视图强化按钮」），现在四个都断言登记。
        for 动作 in (
            ACTION_ENTER_KING,
            ACTION_OPEN_EQUIP_ENHANCE,
            ACTION_OPEN_REFORGE_TAB,
            ACTION_CANCEL_HIT,
        ):
            with self.subTest(动作=动作):
                self.assertIn(动作, self.regions)

    def test_国王视图强化按钮不与战斗页强化按钮共用坐标(self):
        # 撞车修复前，这两者是同一个字符串「强化按钮」，共用同一组坐标——
        # 从 KING_VIEW 点强化会静默套用战斗页强化选卡面板的位置。改名之后
        # 各自登记各自的区域，这里断言两者数值确实不同，而不仅仅是字符串
        # 键不同（防止将来有人手滑把同一份坐标抄了两遍）。
        国王视图强化 = self.regions[ACTION_OPEN_EQUIP_ENHANCE]
        战斗页强化 = self.regions["强化按钮"]
        self.assertNotEqual(
            (国王视图强化.x, 国王视图强化.y, 国王视图强化.width, 国王视图强化.height),
            (战斗页强化.x, 战斗页强化.y, 战斗页强化.width, 战斗页强化.height),
        )

    def test_国王图标在底栏第三格(self):
        # 首页底栏五格：商城 / 英雄 / 国王 / 领地 / 公会。国王在正中间，
        # 而「领地按钮」是第四格——两者只差一格，改坐标时最容易滑过去。
        国王 = self.regions[ACTION_ENTER_KING]
        领地 = self.regions["领地按钮"]
        国王中心 = 国王.x + 国王.width / 2
        领地中心 = 领地.x + 领地.width / 2
        self.assertLess(国王中心, 领地中心)
        self.assertAlmostEqual(国王中心, 0.5, delta=0.06)

    def test_洗炼页签在底栏靠右的位置(self):
        # 量自 `03强化页.png`（561x1040，客户区从 y≈43 起）底栏右侧的「洗炼」
        # 图标+文字，并在另一张独立截图
        # （`05对应位置装备洗炼前先勾选自动洗炼.png`）上核对过：算出来的区域
        # 中心恰好落在该图「洗炼」图标的高亮星形上。
        洗炼 = self.regions[ACTION_OPEN_REFORGE_TAB]
        self.assertGreater(洗炼.x, 0.7, "应该在屏幕右半侧")
        self.assertGreater(洗炼.y, 0.85, "应该在底栏那一行")

    def test_出特效弹框取消不会碰到旁边的确认按钮(self):
        # 量自 `06勾选自动洗脸后点击洗炼会自动执行直到洗炼出特殊属性.png`：
        # 「取消」按钮右边界实测像素 250（561 宽图，相对 0.446），「确认」
        # 按钮左边界实测像素 316（相对 0.563）——中间隔着 66px 的空白。
        # 这里只断言「取消」区域的右边界留在空白区以内，不会啃到确认那颗。
        取消 = self.regions[ACTION_CANCEL_HIT]
        self.assertLess(
            取消.x + 取消.width, 0.5, "不能越过按钮之间的空白，碰到「确认」"
        )

    def test_国王视图强化按钮落在画面中部偏右(self):
        # 量自 `02国王试图右上角的强化按钮点击进入强化页.png`：按钮像素范围
        # x 368~542, y 458~519（561x1040 图，客户区 y 43~1040），中心点采样
        # 颜色 (232,201,104) 与按钮金黄色底 (232,200,101) 几乎一致——不是
        # 文件名说的「右上角」（那是按矿鼠之家入口的教训特意复核过的，见
        # Task 9 报告），实测在 y 42%~48%，屏幕中部偏右。
        强化 = self.regions[ACTION_OPEN_EQUIP_ENHANCE]
        self.assertGreater(强化.x, 0.5, "应该在屏幕右半侧")
        self.assertGreater(强化.y, 0.3, "不在顶部")
        self.assertLess(强化.y, 0.6, "不在底部")


class 动作登记Tests(unittest.TestCase):
    def test_四个新动作都在runner的可点击清单里(self):
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        runner = AutomationRunner.build(controller)
        点表 = runner._executor._click_points  # noqa: SLF001 —— 与既有测试同一条路数
        for 动作 in (
            ACTION_ENTER_KING,
            ACTION_OPEN_EQUIP_ENHANCE,
            ACTION_OPEN_REFORGE_TAB,
            ACTION_CANCEL_HIT,
            ACTION_BACK_ARROW,
        ):
            with self.subTest(动作=动作):
                self.assertIn(动作, 点表)


if __name__ == "__main__":
    unittest.main()


class 出特效弹框确认按钮Tests(unittest.TestCase):
    """「确认」＝洗掉当前特效接着洗，它紧挨着那个**绝对不能点**的勾选框。

    坐标量法与已登记的「出特效弹框取消」互相印证：同一套颜色分割在
    `ScreenShot_2026-08-18_152851_309.png` 上量出取消（绿）
    `x 0.137~0.444 / y 0.564~0.620`，与登记值 `[0.135, 0.561, 0.31, 0.063]`
    逐位吻合——说明这套量法本身可信，再拿它去量确认（黄）才有意义。

    **这条测试证明不了游戏会接受这一下点击**（真正的验收只能在实机），它只
    证明落点落在黄色按钮里、而且离那个勾选框足够远——与「矿鼠之家入口点在
    牌子上而不是建筑上」那次留下的测试同一路数。
    """

    #: 那个不可逆勾选框在这张实机截图上的位置（561x1040，颜色分割量出来的）。
    _危险框 = (197, 220, 548, 571)
    #: 「确认」按钮本体（同一张图，黄色连通块）。
    _按钮 = (311, 487, 585, 648)

    def _落点(self) -> tuple[float, float]:
        from wechat_helper.misc_workflow import ACTION_CONFIRM_HIT

        region = load_regions_config()[ACTION_CONFIRM_HIT]
        return region.x + region.width / 2, region.y + region.height / 2

    def test_落点在按钮框里(self) -> None:
        x, y = self._落点()
        左, 右, 上, 下 = self._按钮

        self.assertTrue(左 / 561 < x < 右 / 561, f"横向落在按钮外：{x:.3f}")
        self.assertTrue(上 / 1040 < y < 下 / 1040, f"纵向落在按钮外：{y:.3f}")

    def test_离那个不可逆的勾选框足够远(self) -> None:
        """勾上它之后弹框再也不出现，自动洗炼会一路烧到材料见底。"""
        x, y = self._落点()
        左, 右, 上, 下 = self._危险框

        横向余量 = x * 561 - 右
        纵向余量 = y * 1040 - 下
        self.assertGreater(横向余量, 60, "离那个框太近了")
        self.assertGreater(纵向余量, 30, "离那个框太近了")
