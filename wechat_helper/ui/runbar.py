# -*- coding: utf-8 -*-
"""底栏运行控制：启动/暂停/停止 + 状态灯 + 元信息。

**界面的「启动/暂停」刻意不用 `RuntimeController.toggle()`。** 那个方法是
`RUNNING/PAUSED → stop()`，配合控制台「F8 跑/不跑、F9 退出」的两态模型。界面有独立
的停止按钮，需要的是 `RUNNING → PAUSED`（可续算）。`CaptureLoopStep.run_once` 只认
`is RUNNING`，PAUSED 与 STOPPED 对循环完全等价，所以直接调 `start()`/`pause()` 就够，
不必改 `RuntimeController`。

**界面的 F9 是「停止」而不是控制台那样的「停止并退出」。** 挂机时误按一下 F9 就把
窗口关掉太糟了；退出走窗口的关闭按钮。这处差异直接写在底栏上。
"""
from __future__ import annotations

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from wechat_helper.pause_reasons import describe_pause_reason
from wechat_helper.runtime import RuntimeState
from wechat_helper.ui.theme import DEFAULT_THEME, PALETTES


class StateLamp(QWidget):
    """状态灯。运行中=强调色，已暂停=错误色，未运行=关闭态灰。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._color = QColor("#d6d4ce")

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(0, 0, 10, 10)


class RunBar(QFrame):
    """底栏。自己不含任何业务判断，只发三个请求信号。"""

    startPauseRequested = Signal()
    stopRequested = Signal()
    trayRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("role", "foot")
        self.setFixedHeight(36)
        #: 当前主题名。显式初始化，不用 getattr 兜默认值——那种写法的
        #: AttributeError 会在 Qt 槽函数里被吞掉，表现是进程卡住而终端一声不响。
        self._theme = DEFAULT_THEME
        self._build()

    def _build(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(6)

        self._start_pause = QPushButton("▶ 启动　F8")
        self._start_pause.setProperty("role", "primary")
        self._start_pause.clicked.connect(self.startPauseRequested)
        layout.addWidget(self._start_pause)

        self._stop = QPushButton("■ 停止　F9")
        self._stop.clicked.connect(self.stopRequested)
        layout.addWidget(self._stop)

        separator = QLabel("│")
        separator.setProperty("role", "dim")
        layout.addWidget(separator)

        self._lamp = StateLamp()
        layout.addWidget(self._lamp)

        self._state_text = QLabel("未运行")
        layout.addWidget(self._state_text)

        self._meta = QLabel("")
        self._meta.setProperty("role", "mono")
        layout.addWidget(self._meta)

        self._dry_tag = QLabel("演练模式")
        # 提示色而非错误色：演练模式是安全状态（不会真的点击、不消耗票），
        # 标红会让人以为出了问题。
        self._dry_tag.setProperty("role", "tagInfo")
        self._dry_tag.setVisible(False)
        layout.addWidget(self._dry_tag)

        layout.addStretch(1)

        hint = QLabel("F8 启动／暂停 · F9 停止（不退出窗口）")
        hint.setProperty("role", "dim")
        layout.addWidget(hint)

        #: 授权摘要。挂机时底栏是唯一还看得见的地方，而「为什么按不动 F8」
        #: 恰恰是使用者唯一需要知道的事——与热键注册失败那条同一路数。
        self._license = QLabel("")
        self._license.setProperty("role", "dim")
        self._license.setVisible(False)
        layout.addWidget(self._license)

        self._hotkey_warning = QLabel("")
        self._hotkey_warning.setProperty("role", "error")
        self._hotkey_warning.setVisible(False)
        layout.addWidget(self._hotkey_warning)

        tray_button = QPushButton("最小化到托盘")
        tray_button.clicked.connect(self.trayRequested)
        layout.addWidget(tray_button)

    # ---------- 状态呈现 ----------

    def apply_state(
        self,
        state: RuntimeState,
        *,
        pause_reason: str | None = None,
        elapsed_text: str = "",
        daily_text: str = "",
        role_text: str = "",
        note: str = "",
        dry_run: bool = False,
        config_error: str | None = None,
    ) -> None:
        """把当前状态画到底栏上。

        `config_error` 非空时一切按钮禁用、状态文案变红——存在校验错误还能启动的话，
        跑起来的是磁盘上那份旧配置，而界面显示的是新的，两者不一致最难查。
        """
        self._dry_tag.setVisible(dry_run)

        if config_error:
            self._lamp.set_color(QColor(self._palette_color("err")))
            self._state_text.setText(f"配置有误，无法启动：{config_error}")
            self._state_text.setProperty("role", "error")
            self._start_pause.setEnabled(False)
            self._stop.setEnabled(False)
            self._meta.setText("")
            self._repolish()
            return

        self._state_text.setProperty("role", "")
        if state is RuntimeState.RUNNING:
            self._lamp.set_color(QColor(self._palette_color("accent")))
            self._state_text.setText("运行中")
            self._start_pause.setText("‖ 暂停　F8")
            self._start_pause.setEnabled(True)
            self._stop.setEnabled(True)
        elif state is RuntimeState.PAUSED:
            self._lamp.set_color(QColor(self._palette_color("err")))
            reason = describe_pause_reason(pause_reason)
            self._state_text.setText(f"已暂停：{reason}" if reason else "已暂停")
            self._start_pause.setText("▶ 继续　F8")
            self._start_pause.setEnabled(True)
            self._stop.setEnabled(True)
        else:
            self._lamp.set_color(QColor(self._palette_color("offSw")))
            self._state_text.setText("未运行")
            self._start_pause.setText("▶ 启动　F8")
            self._start_pause.setEnabled(True)
            self._stop.setEnabled(False)

        parts = [part for part in (elapsed_text, daily_text, role_text, note) if part]
        self._meta.setText("　·　".join(parts))
        self._repolish()

    def show_license(self, text: str, *, ok: bool = True) -> None:
        """底栏那段授权摘要。`ok=False` 用错误色（授权是「按不动 F8」的原因之一）。

        空文本就整个藏起来：源码模式下不查授权，在底栏留一段空白只会让人猜。
        """
        self._license.setText(text)
        self._license.setVisible(bool(text))
        self._license.setProperty("role", "dim" if ok else "error")
        self._license.style().unpolish(self._license)
        self._license.style().polish(self._license)

    def license_text(self) -> str:
        return self._license.text()

    def show_hotkey_problem(self, text: str) -> None:
        self._hotkey_warning.setText(text)
        self._hotkey_warning.setVisible(bool(text))

    # ---------- 杂项 ----------

    def _palette_color(self, name: str) -> str:
        """取当前主题的某个颜色。

        状态灯是自绘的，颜色拿不到 QSS，只能从调色板里查。当前主题由主窗口通过
        `set_theme` 告知。
        """
        return PALETTES[self._theme][name]

    def set_theme(self, theme: str) -> None:
        self._theme = theme

    def _repolish(self) -> None:
        for widget in (self._state_text,):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
