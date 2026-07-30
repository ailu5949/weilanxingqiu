# -*- coding: utf-8 -*-
"""F8/F9 全局热键。

**为什么不用 QShortcut：** 它只在窗口有焦点时生效，而挂机时前台是游戏窗口。Qt 不
提供全局热键，只能走 Win32 `RegisterHotKey` + 拦 `WM_HOTKEY`。

**为什么注册在窗口 hwnd 上而不是 None：** 控制台入口用的是 `RegisterHotKey(None, ...)`
（消息投到线程消息队列，配合它自己的 `GetMessageW` 循环）。界面这边跑的是 Qt 事件
循环，把热键绑到窗口句柄、再用原生事件过滤器拦，比指望 Qt 去分发线程队列消息可靠。

**同一个 F8 只能被一处注册。** 控制台入口还在跑时界面注册必然失败——这不是 bug，
如实报出来即可，绝不能静默降级成「按了没反应」。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

_WM_HOTKEY = 0x0312
_VK_F8 = 0x77
_VK_F9 = 0x78

#: 热键 id。同一进程内唯一即可。
_ID_START_PAUSE = 1
_ID_STOP = 2


class HotkeyFilter(QObject, QAbstractNativeEventFilter):
    """全局热键过滤器。

    做成独立的过滤器而不是往 `MainWindow.nativeEvent` 里塞：过滤器能单独装卸，也不用
    把窗口类撑得更胖。
    """

    startPausePressed = Signal()
    stopPressed = Signal()

    def __init__(self) -> None:
        QObject.__init__(self)
        QAbstractNativeEventFilter.__init__(self)
        self._hwnd: int | None = None
        self._user32 = ctypes.windll.user32

    def register(self, hwnd: int) -> tuple[bool, bool]:
        """注册 F8/F9，返回两者各自是否成功。

        **失败不抛异常**：热键没了不等于界面不能用（三个按钮照样能点），如实告知比
        中断启动好得多。
        """
        self._hwnd = hwnd
        ok_start = bool(self._user32.RegisterHotKey(hwnd, _ID_START_PAUSE, 0, _VK_F8))
        ok_stop = bool(self._user32.RegisterHotKey(hwnd, _ID_STOP, 0, _VK_F9))
        return ok_start, ok_stop

    def unregister(self) -> None:
        """注销。关窗时必须调——不注销的话下次启动会注册失败，而失败原因看起来像
        「被别的程序占用」，与事实完全不符。"""
        if self._hwnd is None:
            return
        self._user32.UnregisterHotKey(self._hwnd, _ID_START_PAUSE)
        self._user32.UnregisterHotKey(self._hwnd, _ID_STOP)
        self._hwnd = None

    def nativeEventFilter(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == _WM_HOTKEY:
            if msg.wParam == _ID_START_PAUSE:
                self.startPausePressed.emit()
                return True, 0
            if msg.wParam == _ID_STOP:
                self.stopPressed.emit()
                return True, 0
        return False, 0
