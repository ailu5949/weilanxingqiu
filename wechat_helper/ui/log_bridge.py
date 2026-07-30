# -*- coding: utf-8 -*-
"""把 logging 的记录搬到 Qt 主线程。

自动化跑在工作线程里，而 Qt 控件只能在主线程碰。`logging.Handler.emit()` 是在
**产生日志的那个线程**里被调用的，所以这里**只发信号、不碰控件**——信号用
`QueuedConnection` 连到主线程的槽，跨线程搬运交给 Qt。

直接在 `emit()` 里往控件里 append 是能跑通的，但那属于「大部分时候不出事」的错误
用法：偶发的崩溃或界面错乱查不出原因，而症状与自动化本身毫无关系，排查会从棋盘
识别一路找到点击门控，就是不会想到日志通道。
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal


class LogBridge(QObject, logging.Handler):
    """既是 QObject 又是 logging.Handler 的转发器。

    时间戳只到秒、不带日期：这个面板看的是「刚刚发生了什么」，日期在挂机场景里
    每一行都一样，纯占宽度。
    """

    recordArrived = Signal(str, str)

    def __init__(self) -> None:
        QObject.__init__(self)
        logging.Handler.__init__(self)
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        """只发信号。**绝不在这里碰控件**——本方法在产生日志的线程里执行。"""
        try:
            self.recordArrived.emit(record.levelname, self.format(record))
        except Exception:  # noqa: BLE001 - 日志通道自己绝不能把程序搞崩
            self.handleError(record)

    def install(self, logger: logging.Logger | None = None) -> None:
        """挂到 root logger（或指定 logger）上，并保证 INFO 能通过。

        **为什么要动 logger 的级别：** root logger 默认级别是 WARNING，INFO 在到达
        handler 之前就被拦掉了。只 `addHandler` 的话，面板会**静默空白**——而「日志
        面板什么都不显示」这个症状既不报错，也完全看不出是级别拦的，只会让人以为
        日志通道坏了。这个面板是本程序主要的日志出口，让它默认能收到 INFO 才对。

        只在当前级别比 INFO 更严时才放宽，不覆盖使用者调低到 DEBUG 的设置。
        """
        target = logger or logging.getLogger()
        target.addHandler(self)
        if target.level == logging.NOTSET or target.level > logging.INFO:
            target.setLevel(logging.INFO)

    def uninstall(self, logger: logging.Logger | None = None) -> None:
        """摘下来。窗口关闭时要调——handler 留在 root 上而目标控件已销毁会崩。"""
        (logger or logging.getLogger()).removeHandler(self)
