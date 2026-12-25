# -*- coding: utf-8 -*-
"""配置界面那条主循环入口（`AutomationWorker.run()`）的启动提示。

要拉起 Qt（`AutomationWorker` 继承 `QThread`），因此**没装 PySide6 就整体跳过**，
与 `tests/test_ui_widgets.py` 同一个道理：控制台入口与全套测试都不该依赖 PySide6，
跳过而不是失败才守得住这条。

只测这一件事：`app.run_resident()` 与配置界面这条独立的主循环路径，必须用同一份
判据（`misc_tasks.active`）打出同一句「跳过合作模式」——上一轮只接了控制台入口，
从 `python -m wechat_helper.ui` 跑起来的人看不到这句提示。不重复测
`describe_misc_startup_notice` 本身的布尔逻辑，那已经在 `tests/test_app.py` 里
测过了。
"""
from __future__ import annotations

import logging
import unittest
from types import SimpleNamespace

try:  # pragma: no cover - 装没装 Qt 是环境差异，不是分支
    from wechat_helper.ui.worker import AutomationWorker

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False


def _fake_assembled(misc_active: bool, worker: "AutomationWorker"):
    """造一份假的装配结果：一次 `run_once()` 之后立刻请求停机。

    不走真的 `build_capture_step`——那要建识别器、读磁盘配置，与这里要测的东西
    无关；只测「界面这条路径拿到 `misc_tasks.active` 之后有没有打印那句提示」。
    """
    from wechat_helper.loop_assembly import AssembledLoop

    config = SimpleNamespace(
        team_mode=SimpleNamespace(value="队长"),
        dry_run=True,
        misc_tasks=SimpleNamespace(active=misc_active, retired_requested=False),
        capture_interval_ms=0,
        next_post_action_delay_seconds=lambda: 0.0,
        next_capture_interval_seconds=lambda state=None: 0.0,
        describe_battle_pace=lambda: "全部沿用原有等待",
        merge_rules=SimpleNamespace(loki_copy_enabled=True),
    )

    class _FakeStep:
        def run_once(self):
            # 只跑一帧就叫停，不然测试会在 while 循环里空转。
            worker.request_stop()
            return None

    return AssembledLoop(step=_FakeStep(), runner=None, config=config)


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 界面入口启动提示Tests(unittest.TestCase):
    """`ui/worker.py::AutomationWorker.run()` 是一份独立的主循环，不能只有
    `app.run_resident()` 那边接了 `describe_misc_startup_notice`。
    """

    def test_杂项任务开着时界面入口也打印跳过合作模式(self):
        import wechat_helper.ui.worker as worker_module

        worker = AutomationWorker(controller=None)
        worker_module.build_capture_step = lambda controller: _fake_assembled(
            True, worker
        )

        with self.assertLogs("wechat_helper.ui.worker", level="WARNING") as cm:
            worker.run()

        self.assertTrue(
            any("跳过合作模式" in message for message in cm.output),
            msg=cm.output,
        )

    def test_杂项任务关着时界面入口不打印(self):
        import wechat_helper.ui.worker as worker_module

        worker = AutomationWorker(controller=None)
        worker_module.build_capture_step = lambda controller: _fake_assembled(
            False, worker
        )

        # 关着时唯一会打的 WARNING 是这条固定的「演练模式已关闭」不会出现
        # （config.dry_run=True，只会打 INFO），所以直接盯 logger 的记录列表，
        # 而不是要求「至少有一条 WARNING」。
        logger = logging.getLogger("wechat_helper.ui.worker")
        records = []
        handler = logging.Handler()
        handler.emit = lambda record: records.append(record)
        logger.addHandler(handler)
        try:
            worker.run()
        finally:
            logger.removeHandler(handler)

        self.assertFalse(
            any("跳过合作模式" in record.getMessage() for record in records),
            msg=[r.getMessage() for r in records],
        )


if __name__ == "__main__":
    unittest.main()
