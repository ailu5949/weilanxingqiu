# -*- coding: utf-8 -*-
"""主循环的装配抽取。

控制台入口与配置界面都要跑同一套主循环。装配逻辑留在 `app.py:run_resident()`
里的话，界面势必抄一份，于是就有了两份会各自漂移的装配——而漂移的表现是
「界面里能跑、命令行里不能」这类无从下手的差异，因为两边看起来都在跑同一个
程序，差异藏在装配细节里。所以装配只留一份，两个入口都调它。

`_EXECUTED_OUTCOMES` 也一并搬进来：工作循环靠它决定「点完要不要等界面稳定」，
界面那份工作线程同样需要。让界面从 `app` 导入会把控制台入口的热键与消息循环
一起拖进界面的依赖里；各写一份则又是两份会漂移的判定。

本模块是纯搬移，不改任何行为；真正的验收标准是现有全套测试零回归。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.capture_loop import CaptureLoopStep
from wechat_helper.config import RuntimeConfig
from wechat_helper.loop_assembly import (
    EXECUTED_OUTCOMES,
    AssembledLoop,
    build_capture_step,
)
from wechat_helper.runtime import RuntimeController


class BuildCaptureStepTests(unittest.TestCase):
    """装配结果的接线检查。

    这些断言全是**只读**的，所以整个类共用一次装配（`setUpClass`）。一次装配要
    读配置、建识别器与执行器，约 0.5 秒；12 个用例各建一次就是 7 秒，而慢测试
    会磨掉 TDD 循环。需要「两次装配互不影响」的那条另行装配，见下面单独一个类。
    """

    @classmethod
    def setUpClass(cls):
        cls.controller = RuntimeController()
        cls.assembled = build_capture_step(cls.controller)

    def test_returns_a_ready_capture_step(self):
        self.assertIsInstance(self.assembled, AssembledLoop)
        self.assertIsInstance(self.assembled.step, CaptureLoopStep)
        self.assertIsInstance(self.assembled.config, RuntimeConfig)

    def test_uses_the_controller_it_was_given(self):
        """装配必须用调用方那个 controller，否则界面按 F8 改的是另一个对象的状态，
        表现为「按了没反应」而日志上毫无异常。"""
        self.assertIs(self.assembled.step._controller, self.controller)

    def test_window_titles_come_from_the_config(self):
        self.assertEqual(
            self.assembled.step._window_titles, self.assembled.config.window_titles
        )

    def test_focus_flag_comes_from_the_config(self):
        self.assertEqual(
            self.assembled.step._focus_game_window,
            self.assembled.config.focus_game_window,
        )

    def test_tick_is_wired_to_the_runner(self):
        """step 必须真的调 runner.tick——接错了会表现为「一直不动作」。"""
        self.assertEqual(self.assembled.step._tick, self.assembled.runner.tick)

    def test_first_frame_check_hook_is_installed(self):
        """首帧自检不能丢：客户区尺寸不符会让所有相对坐标整体偏移。"""
        self.assertIsNotNone(self.assembled.step._on_frame)


class AssemblyIsolationTests(unittest.TestCase):
    def test_two_calls_do_not_share_state(self):
        """两个入口各自装配时不能互相影响。这条必须真的装两次，无法共用。"""
        first = build_capture_step(RuntimeController())
        second = build_capture_step(RuntimeController())

        self.assertIsNot(first.step, second.step)
        self.assertIsNot(first.runner, second.runner)


class ExecutedOutcomesTests(unittest.TestCase):
    """「点完要不要等界面稳定」的判定只能有一份。"""

    def test_covers_exactly_the_outcomes_that_sent_input_or_passed_every_gate(self):
        self.assertEqual(
            EXECUTED_OUTCOMES,
            frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN}),
        )

    def test_dry_run_counts_as_executed(self):
        """演练模式也要等：不等的话演练跑出来的节奏与真实运行不同，
        而演练的全部意义就是预演真实运行。"""
        self.assertIn(ActionOutcome.DRY_RUN, EXECUTED_OUTCOMES)

    def test_app_module_reuses_the_same_object(self):
        """控制台入口不能自己留一份——两份判定必然漂移。"""
        from wechat_helper import app

        self.assertIs(app._EXECUTED_OUTCOMES, EXECUTED_OUTCOMES)


class PreflightUsesTheSharedAssemblyTests(unittest.TestCase):
    """`--check` 必须检查**将要启动的那个装配**。

    起飞前检查原先只 `AutomationRunner.build()`，那时装配还散在 `run_resident()`
    里、没有别的办法。现在装配是一个共用函数，检查就该调它——否则 `--check` 通过
    而实机装配失败，而 `--check` 存在的全部理由就是提前拦住这种事。
    """

    def test_preflight_calls_build_capture_step(self):
        import unittest.mock

        from wechat_helper import app

        with unittest.mock.patch.object(
            app, "build_capture_step", wraps=build_capture_step
        ) as spy:
            app.preflight_check()

        spy.assert_called_once()

    def test_preflight_reports_failure_when_assembly_raises(self):
        """装配失败要如实记进报告而不是抛出——这是一份检查报告，调用方该看到
        全部结论，而不是在第一个问题上中断。"""
        import unittest.mock

        from wechat_helper import app

        with unittest.mock.patch.object(
            app, "build_capture_step", side_effect=RuntimeError("装配炸了")
        ):
            report = app.preflight_check()

        self.assertFalse(report["runner_ok"])
        self.assertIn("装配炸了", report["runner_error"])


if __name__ == "__main__":
    unittest.main()


class 新功能真的接进生产装配了Tests(unittest.TestCase):
    """接缝白盒测试。

    本项目反复在这类地方出问题：识别器写好了、引擎写好了、各自的单测全绿，但
    `runner.build` 里忘了接上——实机表现是功能安静地不存在。技能优先级读错文件、
    四个动作名没登记，都是同一种。
    """

    @classmethod
    def setUpClass(cls):
        import dataclasses

        from wechat_helper.config import load_runtime_config
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        # 「先打保卫宠物」开着时一启动用的是保卫宠物那套（没有合作券识别、不接邀请），
        # 而它是使用者随时会拨的开关：这里钉成关。
        cls.runner = AutomationRunner.build(
            RuntimeController(),
            runtime_config=dataclasses.replace(load_runtime_config(), pet_first=False),
        )

    def test_邀请识别器接上了(self):
        self.assertIsNotNone(self.runner._invite_detector)  # noqa: SLF001

    def test_准备按钮识别器接上了(self):
        self.assertIsNotNone(self.runner._member_waiting_detector)  # noqa: SLF001

    def test_邀请引擎接上了(self):
        self.assertIsNotNone(self.runner._engine.invite_engine)  # noqa: SLF001

    def test_两个开关送到了router手上(self):
        """`accept_battle_invite` 与 `play_as_captain` 决定这条支路走不走。

        漏传的表现是开关拨了没反应，而配置、界面、引擎单测三处都正常。
        """
        from wechat_helper.config import load_runtime_config

        config = load_runtime_config()
        router = self.runner._engine  # noqa: SLF001

        self.assertEqual(router._accept_battle_invite, config.accept_battle_invite)  # noqa: SLF001
        self.assertEqual(router._play_as_captain, config.play_as_captain)  # noqa: SLF001

    def test_层数识别器接到邀请识别器上了(self):
        """不接的话 `layers` 恒为空——**筛选一条都筛不出、然后关掉弹框**，
        表现是「开着接受邀请却从来不接」，而所有单测照样绿。"""
        self.assertIsNotNone(self.runner._invite_detector._layer_reader)  # noqa: SLF001

    def test_队员那份难度层送到邀请引擎手上了(self):
        """**复用队员那份名单**是使用者拍板的。漏传的表现是「筛选配了没反应」
        ——照样接任意层，而配置、界面、引擎单测三处都正常。"""
        from wechat_helper.config import load_runtime_config

        config = load_runtime_config()
        engine = self.runner._engine.invite_engine  # noqa: SLF001

        self.assertEqual(
            engine._wanted_layers,  # noqa: SLF001
            tuple(config.roles["队员"].difficulty_layers),
        )

    def test_队长票那道闸三样都接上了(self):
        """识别器、两个角色的整套设置、能不能降级——**缺一样都不报错**。

        缺识别器 = 这道闸整个不存在；缺角色设置 = 换了路线却没换打法（那正是
        `merge_rules` 写死队长的那次实机故障）；`can_demote_to_member` 漏传则
        默认 False，表现是「明明开着当队员，票不够时却停手不降级」。
        """
        from wechat_helper.config import load_runtime_config

        config = load_runtime_config()

        self.assertIsNotNone(self.runner._ticket_detector)  # noqa: SLF001
        self.assertEqual(
            sorted(self.runner._role_settings), sorted(config.roles)  # noqa: SLF001
        )
        self.assertEqual(
            self.runner._can_demote_to_member, config.play_as_member  # noqa: SLF001
        )

    def test_降级用的是队员那份方案(self):
        """从配置推导期望再比对——写死数值的话使用者一换方案就红。

        **自己建一台 runner**：`apply_role` 会改状态，用 `setUpClass` 那台共享的
        会给同类里后跑的用例埋一颗雷（而且是按方法名排序决定谁先谁后这种雷）。
        """
        from wechat_helper.config import TeamMode, load_runtime_config
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        config = load_runtime_config()
        expected = config.roles["队员"]
        runner = AutomationRunner.build(RuntimeController())

        runner.apply_role(TeamMode.MEMBER_JOIN)

        engine = runner._engine.team_engine  # noqa: SLF001
        self.assertEqual(runner._merge_rules, expected.merge_rules)  # noqa: SLF001
        self.assertEqual(engine._skill_priorities, expected.skill_priorities)  # noqa: SLF001
        self.assertEqual(engine._mount_plan, dict(expected.mount_plan or {}))  # noqa: SLF001
        self.assertIs(engine.team_mode, TeamMode.MEMBER_JOIN)
