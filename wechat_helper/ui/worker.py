# -*- coding: utf-8 -*-
"""把自动化主循环跑在 QThread 里。

循环体与控制台入口 `app.run_resident()` 的 `worker()` 完全同构，因为两者用的是同一个
`loop_assembly.build_capture_step()` 与同一个 `EXECUTED_OUTCOMES`——差别只在「谁来
提供事件循环」和「停止信号从哪来」。

**装配放在 `run()` 里而不是 `__init__`**：它要读配置、建识别器与执行器，约一秒，
且可能抛 `ConfigError`。放在构造函数里会让界面在按下启动的那一刻卡住一秒，还得在
界面线程里处理异常。
"""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QThread, Signal

from wechat_helper.app import describe_misc_startup_notice
from wechat_helper.loop_assembly import EXECUTED_OUTCOMES, build_capture_step
from wechat_helper.runtime import RuntimeController

logger = logging.getLogger(__name__)


class AutomationWorker(QThread):
    """自动化工作线程。

    信号：
    - `failed(str)`：装配失败或循环里冒出未预料的异常，附中文说明；
    - `assembled()`：装配成功、开始跑循环（界面据此把状态从「启动中」切到「运行中」）。
    """

    failed = Signal(str)
    assembled = Signal()

    def __init__(self, controller: RuntimeController, parent=None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._stop = threading.Event()

    def request_stop(self) -> None:
        """请线程收工。**不强杀**——强杀会让点击发到一半的动作断在中间。

        循环每跑一帧检查一次，最坏等待一个截图间隔加一次点击后等待。
        """
        self._stop.set()

    def run(self) -> None:  # noqa: D401 - QThread 的入口
        try:
            assembled = build_capture_step(self._controller)
        except Exception as exc:  # noqa: BLE001 - 装配失败要如实告诉界面
            logger.exception("主循环装配失败")
            self.failed.emit(f"主循环装配失败：{exc}")
            return

        config = assembled.config
        step = assembled.step
        self.assembled.emit()
        logger.info("组队路线：%s", config.team_mode.value)
        logger.info("战斗节奏：%s；幻洛基复制：%s", config.describe_battle_pace(), "开启" if config.merge_rules.loki_copy_enabled else "关闭")
        # 与控制台入口 `app.run_resident()` 同一份判据（`misc_tasks.active`）：
        # 杂项任务开着时本次运行整块跳过合作模式，这是重大行为改变，两个入口
        # 都要说，否则从配置界面跑起来的人看不到这一句。
        misc_notice = describe_misc_startup_notice(
            config.misc_tasks.active,
            retired_requested=config.misc_tasks.retired_requested,
        )
        if misc_notice is not None:
            logger.warning(misc_notice)
        if config.dry_run:
            logger.info("演练模式：只记录日志，不会发送任何真实点击")
        else:
            # 这一条必须显眼，且不能说反。
            logger.warning("演练模式已关闭：将发送真实鼠标点击并消耗挑战票")

        try:
            while not self._stop.is_set():
                report = step.run_once()
                if report is not None and report.outcome in EXECUTED_OUTCOMES:
                    # 点击会让画面进入切换过程，立刻抓下一帧只会拍到中间态——既浪费
                    # 一次识别，又容易把过场误判成未知页面。等待时长在配置区间内随机：
                    # 固定间隔本身就是「非人操作」的特征。
                    # **带上动作名**，与控制台入口那句一致，见 `app.run_resident`。
                    time.sleep(
                        config.next_post_action_delay_seconds(
                            report.intent.action if report.intent is not None else None,
                            state=report.pace_state,
                        )
                    )
                time.sleep(config.next_capture_interval_seconds(report.pace_state if report is not None else None))
        except Exception as exc:  # noqa: BLE001 - 线程绝不能静默退出
            # `CaptureLoopStep.run_once` 已经兜住了 tick 内部的异常，能到这里的是它
            # 之外的意外。静默退出的表现是「界面显示运行中但什么都不发生」，比崩掉
            # 更难查——那时连一条线索都没有。
            logger.exception("工作线程异常退出")
            self.failed.emit(f"工作线程异常退出：{exc}")
