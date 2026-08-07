# -*- coding: utf-8 -*-
"""`--check` 与运行日志要把队长招募方式这一段说出来。

三件事，前两件是这个项目反复出现的**静默失效**：

1. **这一轮会用哪几种方式**——四个开关不互斥，光看日志里的动作分不出是配置
   如此还是漏了一种；
2. **配了指定好友却没有名字图**——那一项永远轮不到，程序照跑、日志安静。
   与「配了没有卡片模板的技能」「配了没有字模的难度层」「配了没有图标的坐骑
   技能」是同一类，`config.py` 刻意不把它当配置错误（报错会让程序起不来），
   代价就是它必须在这里被点名；
3. **有名字图却没开「指定好友招募」**——认得出、不会用，是选择不是错误，
   提示一句即可。
"""
from __future__ import annotations

import unittest


class 招募方式报告Tests(unittest.TestCase):
    def _report(self):
        from wechat_helper.app import preflight_check

        return preflight_check()

    def test_报告这一轮用哪几种方式(self):
        """断言**报的与配的一致**，而不是断言配了哪一种。

        原先这里写死「公开招募必须在报告里」，于是使用者把它关掉、改用工会招募
        之后这条就红了——而那既不是回归也不是配置错误。**测试挂在使用者的选择
        上，真正的回归就会淹在噪声里**（实机 2026-08-07 一次红了 6 条，全是
        这一类）。要守的是「报告不会漏掉开着的那几种」这条接线。
        """
        from wechat_helper.config import load_runtime_config

        modes = load_runtime_config().roles["队长"].recruit_modes
        expected = tuple(
            name
            for name, on in (
                ("公开招募", modes.public),
                ("工会招募", modes.guild),
                ("好友招募", modes.friends),
                ("指定好友招募", modes.named_friend),
            )
            if on
        )

        report = self._report()

        self.assertIn("队长招募方式", report)
        self.assertEqual(tuple(report["队长招募方式"]), expected)
        self.assertTrue(expected, "四个开关至少要开一个，这是 config.py 保证的")

    def test_指定好友缺图会被点名(self):
        from wechat_helper.app import named_friend_gap
        from wechat_helper.config import CaptainRecruitModes

        gap = named_friend_gap(
            CaptainRecruitModes(named_friend=True, friend_name="根本没有这个人")
        )

        self.assertEqual(gap, "根本没有这个人")

    def test_有图就没有缺口(self):
        from wechat_helper.app import named_friend_gap
        from wechat_helper.config import CaptainRecruitModes

        gap = named_friend_gap(CaptainRecruitModes(named_friend=True, friend_name="少艾"))

        self.assertIsNone(gap)

    def test_没开这一项就不算缺口(self):
        """没开就不该报——那是「没配」，不是「配了但用不了」。"""
        from wechat_helper.app import named_friend_gap
        from wechat_helper.config import CaptainRecruitModes

        gap = named_friend_gap(
            CaptainRecruitModes(named_friend=False, friend_name="根本没有这个人")
        )

        self.assertIsNone(gap)

    def test_真实配置跑得出报告(self):
        report = self._report()

        self.assertIn("指定好友缺图", report)


class 运行日志要说出这一轮用了哪几种Tests(unittest.TestCase):
    """光看动作分不出「只配了公开招募」和「配了四种但三种没生效」。"""

    def test_打开邀请窗时说一句(self):
        import logging

        from wechat_helper.actions import ActionOutcome
        from wechat_helper.config import CaptainRecruitModes
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller,
            min_confidence=0.6,
            recruit_modes=CaptainRecruitModes(public=True, guild=True),
        )

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertTrue(
            any("公开招募" in line and "工会招募" in line for line in captured.output),
            msg=f"没说出这一轮用哪几种：{captured.output}",
        )

    def test_同一轮只说一次(self):
        """每帧都说会把日志淹掉——与「等待队友」那句同一条。"""
        import logging

        from wechat_helper.config import CaptainRecruitModes
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller,
            min_confidence=0.6,
            recruit_modes=CaptainRecruitModes(public=True),
        )

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            for _ in range(3):
                engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        said = [line for line in captured.output if "这一轮的招募方式" in line]
        self.assertEqual(len(said), 1, msg=f"说了 {len(said)} 次：{captured.output}")
