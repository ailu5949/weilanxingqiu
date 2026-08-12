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

    def test_三个新区域都登记了(self):
        # `ACTION_OPEN_EQUIP_ENHANCE`（"强化按钮"）故意不在这里断言存在——
        # 它确实「存在」（与战斗页的 `ACTION_OPEN_UPGRADE` 撞了同一个字符串，
        # 见 `runner.py` 里那段注释），但那份坐标是战斗强化选卡面板的，不是
        # 国王视图这颗按钮的。断言它「存在」会验证一个错误的事实。
        for 动作 in (ACTION_ENTER_KING, ACTION_OPEN_REFORGE_TAB, ACTION_CANCEL_HIT):
            with self.subTest(动作=动作):
                self.assertIn(动作, self.regions)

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


class 动作登记Tests(unittest.TestCase):
    def test_三个新动作都在runner的可点击清单里(self):
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        runner = AutomationRunner.build(controller)
        点表 = runner._executor._click_points  # noqa: SLF001 —— 与既有测试同一条路数
        for 动作 in (
            ACTION_ENTER_KING,
            ACTION_OPEN_REFORGE_TAB,
            ACTION_CANCEL_HIT,
            ACTION_BACK_ARROW,
        ):
            with self.subTest(动作=动作):
                self.assertIn(动作, 点表)

    def test_强化按钮撞车但不会被拒绝(self):
        # `ACTION_OPEN_EQUIP_ENHANCE` 与战斗页的 `ACTION_OPEN_UPGRADE` 是
        # 同一个字符串"强化按钮"，所以它确实已经在点表里——只是坐标是错的
        # （指向战斗强化选卡面板，不是国王视图那颗大按钮）。这条测试记录
        # 这个已知事实：它不会触发 `rejected_unregistered_action`，但这不
        # 代表它被正确注册了，见 `runner.py` 里那段注释与本文件模块开头
        # 的说明。
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        runner = AutomationRunner.build(controller)
        点表 = runner._executor._click_points  # noqa: SLF001
        self.assertIn(ACTION_OPEN_EQUIP_ENHANCE, 点表)


if __name__ == "__main__":
    unittest.main()
