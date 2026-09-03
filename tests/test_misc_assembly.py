# -*- coding: utf-8 -*-
"""装配层：杂项任务真的接上了吗。

这类接缝正是本项目反复出问题的地方——`merge_rules` 写死队长那次，队员整局用的
是队长的合成规则，而 `--check` 与运行日志都照着队长那份印。漏接一项时校验照过、
日志照样安静，只有白盒测试拦得住。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings, load_runtime_config
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController


def _配置(**改):
    config = load_runtime_config()
    from dataclasses import replace
    return replace(config, **改)


#: `AutomationRunner.build` 的 `controller` 是必填的第一个位置参数——brief 里
#: 那份示例代码省了它，与既有白盒测试的调用方式
#: （`grep -rn "AutomationRunner.build(" tests/`）不一致，这里照现有代码为准补上。
#: 同理，装配层的 router 是 `runner._engine`（私有属性），不是 `runner.engine`
#: ——`tests/test_engine_router.py`、`tests/test_loop_assembly.py` 一律这么访问。
def _runner(**改) -> AutomationRunner:
    return AutomationRunner.build(RuntimeController(), runtime_config=_配置(**改))


class 接线Tests(unittest.TestCase):
    def test_杂项开着时引擎接上了而且拿到了配置(self):
        设置 = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指", "靴子"), targets=("银币装",), match_all=False
            ),
        )
        runner = _runner(misc_tasks=设置)
        misc = runner._engine.misc_engine  # noqa: SLF001
        self.assertIsNotNone(misc)
        # **期望值从配置推导，不写死字面量**——写死的话，使用者改一下配置就红。
        self.assertEqual(misc._settings.reforge.slots, 设置.reforge.slots)
        self.assertEqual(misc._settings.reforge.targets, 设置.reforge.targets)
        self.assertEqual(misc._settings.reforge.match_all, 设置.reforge.match_all)

    def test_杂项开着时router知道要跳过合作模式(self):
        设置 = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指",), targets=("银币装",), match_all=False
            ),
        )
        runner = _runner(misc_tasks=设置)
        self.assertFalse(runner._engine._coop_running)  # noqa: SLF001

    def test_杂项关着时router照旧(self):
        runner = _runner(misc_tasks=MiscTaskSettings())
        # noqa: SLF001
        self.assertEqual(runner._engine._coop_running, runner._engine._coop_enabled)

    def test_识别器恒接上而不是按开关条件装配(self):
        # 条件性装配会长出「两种装配方式」，而那正是最容易漂移的东西——
        # 邀请引擎那条注释里已经写过一次。
        runner = _runner(misc_tasks=MiscTaskSettings())
        self.assertIsNotNone(runner._reforge_detector)  # noqa: SLF001


class Tick接线Tests(unittest.TestCase):
    """识别器只能在洗炼页调用——别处调用会给出确信的错答（见模块 docstring）。"""

    def test_只在洗炼页调用识别器(self):
        from unittest.mock import MagicMock
        from PIL import Image

        from wechat_helper.policy.reforge_policy import ReforgeSnapshot

        controller = RuntimeController()
        controller.start()
        设置 = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指",), targets=("银币装",), match_all=False
            ),
        )
        runner = AutomationRunner.build(controller, runtime_config=_配置(misc_tasks=设置))
        fake_detector = MagicMock()
        fake_detector.detect.return_value = ReforgeSnapshot()
        runner._reforge_detector = fake_detector  # noqa: SLF001

        frame = Image.new("RGB", (598, 1116))
        # 一帧纯黑画面认不出是洗炼页（大概率是 UNKNOWN）——不该调用识别器。
        runner.tick(frame, 0.0)
        fake_detector.detect.assert_not_called()

    def test_洗炼页上识别器被调用且坐标换算回实际客户区(self):
        """白盒核对两件事：确实在洗炼页调用了识别器，而且传给引擎的坐标
        不是参考尺度的原始读数——`ReforgeDetector.detect` 内部那套「按入参
        尺寸回算」在 `tick` 这条调用路径上是个恒等式（入参本来就已经被
        `tick` 缩到参考尺度），换算必须由 `tick` 自己补上，见 `_misc_kwargs`
        旁边那段注释。
        """
        from unittest.mock import MagicMock

        from PIL import Image

        from wechat_helper.page_signatures import PageDetectionResult
        from wechat_helper.policy.reforge_policy import ReforgeSnapshot

        controller = RuntimeController()
        controller.start()
        设置 = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指",), targets=("银币装",), match_all=False
            ),
        )
        runner = AutomationRunner.build(controller, runtime_config=_配置(misc_tasks=设置))

        raw_snapshot = ReforgeSnapshot(
            auto_point=(100, 200),
            reforge_point=(150, 250),
            replace_point=(160, 260),
            slot_points={"戒指": (10, 20)},
        )
        fake_detector = MagicMock()
        fake_detector.detect.return_value = raw_snapshot
        runner._reforge_detector = fake_detector  # noqa: SLF001

        fake_misc = MagicMock()
        fake_misc.step.return_value = None
        fake_misc.interruptible = True
        runner._engine._misc = fake_misc  # noqa: SLF001

        class _固定状态:
            def __init__(self, state: str) -> None:
                self.state = state
                self.last_detection = PageDetectionResult(
                    state=state, confidence=0.99, anchor_hits={}
                )

            def observe(self, frame, timestamp_ms: float) -> str:
                return self.state

        runner._tracker = _固定状态("EQUIP_REFORGE")  # noqa: SLF001

        # 实际客户区尺寸是参考尺度的一半——不这样做的话换算前后数字碰巧相等，
        # 测不出「有没有真的换算」。
        actual_size = (299, 558)
        frame = Image.new("RGB", actual_size)
        runner.tick(frame, 0.0)

        fake_detector.detect.assert_called_once()
        kwargs = fake_misc.step.call_args.kwargs
        reforge = kwargs["reforge"]
        self.assertEqual(reforge.auto_point, (50, 100))
        self.assertEqual(reforge.reforge_point, (75, 125))
        self.assertEqual(reforge.replace_point, (80, 130))
        self.assertEqual(reforge.slot_points["戒指"], (5, 10))


class 弹框接线Tests(unittest.TestCase):
    """出特效弹框的按钮坐标要现量再交给引擎，坐标同样要换算回实际客户区。

    实机 2026-08-18 15:55 连点 9 下取消而弹框纹丝不动：三条特效那一版的按钮
    比登记坐标低了半颗按钮高。识别层在
    `tests/test_reforge_detector.出特效弹框按钮Tests`，引擎那一半在
    `tests/test_misc_workflow.弹框按钮落点Tests`，这里管中间这一段。
    """

    def _跑一帧(self, state: str, actual_size=(299, 558)):
        from unittest.mock import MagicMock

        from PIL import Image

        from wechat_helper.page_signatures import PageDetectionResult
        from wechat_helper.policy.reforge_policy import ReforgeSnapshot
        from wechat_helper.reforge_detector import HitDialogSnapshot

        controller = RuntimeController()
        controller.start()
        设置 = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指",), targets=("银币装",), match_all=False
            ),
        )
        runner = AutomationRunner.build(controller, runtime_config=_配置(misc_tasks=设置))

        fake_detector = MagicMock()
        fake_detector.detect.return_value = ReforgeSnapshot()
        fake_detector.detect_hit_dialog = None
        runner._reforge_detector = fake_detector  # noqa: SLF001

        fake_misc = MagicMock()
        fake_misc.step.return_value = None
        fake_misc.interruptible = True
        runner._engine._misc = fake_misc  # noqa: SLF001

        class _固定状态:
            def __init__(self, state: str) -> None:
                self.state = state
                self.last_detection = PageDetectionResult(
                    state=state, confidence=0.99, anchor_hits={}
                )

            def observe(self, frame, timestamp_ms: float) -> str:
                return self.state

        runner._tracker = _固定状态(state)  # noqa: SLF001

        import wechat_helper.runner as runner_module

        原 = runner_module.detect_hit_dialog
        调用 = []

        def 假识别(frame):
            调用.append(frame)
            return HitDialogSnapshot(cancel_point=(160, 640), confirm_point=(400, 640))

        runner_module.detect_hit_dialog = 假识别
        try:
            runner.tick(Image.new("RGB", actual_size), 0.0)
        finally:
            runner_module.detect_hit_dialog = 原
        return fake_misc, 调用

    def test_弹框页上量按钮并把坐标换算回实际客户区(self):
        fake_misc, 调用 = self._跑一帧("REFORGE_HIT_DIALOG")
        self.assertEqual(len(调用), 1, "弹框页上该量一次")
        快照 = fake_misc.step.call_args.kwargs["hit_dialog"]
        # 实际客户区是参考尺度的一半。
        self.assertEqual(快照.cancel_point, (80, 320))
        self.assertEqual(快照.confirm_point, (200, 320))

    def test_别的页面上不量(self):
        """与 `ReforgeDetector.detect` 同一条纪律：纯颜色判据只在该在的页面上跑。"""
        _fake_misc, 调用 = self._跑一帧("EQUIP_REFORGE")
        self.assertEqual(调用, [])


if __name__ == "__main__":
    unittest.main()
