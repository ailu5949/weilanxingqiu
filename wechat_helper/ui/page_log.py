# -*- coding: utf-8 -*-
"""运行日志页。

**这一页是本期最有价值的一项。** 现在每帧都在打「识别到 X 页面」「动作被拒因为
Y」「未识别到英雄：格 7」，这些是唯一的排障手段；界面化之后终端就没了，底栏那一行
状态远远不够。

上限用 `setMaximumBlockCount` 而不是自己数行：省事，且不会漏。超出的旧行由 Qt
自己丢，内存不会无限涨。
"""
from __future__ import annotations

from PySide6.QtCore import Property, Qt, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

#: 面板里最多留多少行。多了没意义：真要翻更早的记录该去看落盘的日志文件。
MAX_LINES = 2000

#: 「仅警告与错误」模式下放行的级别。
_LOUD_LEVELS = frozenset({"WARNING", "ERROR", "CRITICAL"})

_FILTER_ALL = "全部"
_FILTER_LOUD = "仅警告与错误"


class LogPage(QWidget):
    """运行日志。由 `LogBridge.recordArrived` 喂数据。"""

    #: 收到 WARNING 及以上时发出，供主窗口在导航项上点红点。
    unreadWarning = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._error_color = QColor("#a8231d")
        #: 已追加的行数。用它判断「要不要先插一个换行」，比看 blockCount 可靠——
        #: 超出上限后 Qt 会丢掉旧行，blockCount 不再等于「一共追加过几行」。
        self._lines = 0
        self._build()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(8)

        self._filter = QComboBox()
        self._filter.addItems([_FILTER_ALL, _FILTER_LOUD])
        bar.addWidget(self._filter)

        # 过滤只影响之后收到的记录。重放历史需要另存一份完整记录，那与「只留 2000
        # 行」的初衷冲突。把这件事写在旁边，免得使用者以为过滤器坏了。
        filter_note = QLabel("（只影响之后的日志，不重放已有的）")
        filter_note.setProperty("role", "dim")
        bar.addWidget(filter_note)

        self._autoscroll = QCheckBox("自动滚动")
        self._autoscroll.setChecked(True)
        bar.addWidget(self._autoscroll)

        bar.addStretch(1)

        self._count_label = QLabel("0 行")
        self._count_label.setProperty("role", "dim")
        bar.addWidget(self._count_label)

        copy_button = QPushButton("复制全部")
        copy_button.clicked.connect(self._copy_all)
        bar.addWidget(copy_button)

        clear_button = QPushButton("清空")
        clear_button.clicked.connect(self.clear)
        bar.addWidget(clear_button)
        outer.addLayout(bar)

        self._view = QPlainTextEdit()
        self._view.setReadOnly(True)
        self._view.setMaximumBlockCount(MAX_LINES)
        self._view.setLineWrapMode(QPlainTextEdit.NoWrap)
        outer.addWidget(self._view, stretch=1)

        hint = QLabel(
            f"最多保留最近 {MAX_LINES} 行；更早的记录请看落盘的日志。"
            "「动作被拒」「未识别到英雄」「已暂停」这几类是排查时最该先看的。"
        )
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        outer.addWidget(hint)

    # ---------- 颜色（由 QSS 注入，见 theme.py） ----------

    def _get_error_color(self) -> QColor:
        return self._error_color

    def _set_error_color(self, color: QColor) -> None:
        self._error_color = QColor(color)

    #: WARNING 及以上那些行的文字色。走 qproperty- 由 QSS 注入，深浅色各有一个值。
    errorColor = Property(QColor, _get_error_color, _set_error_color)

    # ---------- 收日志 ----------

    def append(self, level: str, text: str) -> None:
        """追加一行。**必须在主线程调用**（由 `LogBridge` 的信号保证）。"""
        if self._filter.currentText() == _FILTER_LOUD and level not in _LOUD_LEVELS:
            return

        loud = level in _LOUD_LEVELS
        fmt = QTextCharFormat()
        if loud:
            fmt.setForeground(self._error_color)

        cursor = self._view.textCursor()
        cursor.movePosition(QTextCursor.End)
        if self._lines:
            # 换行本身不带格式，否则上一行的颜色会顺着行尾漏到下一行。
            cursor.insertText("\n", QTextCharFormat())
        cursor.insertText(f"{level[:4]:<5}{text}", fmt)
        self._lines += 1

        if self._autoscroll.isChecked():
            bar = self._view.verticalScrollBar()
            bar.setValue(bar.maximum())
        self._count_label.setText(f"{self._view.blockCount()} 行")
        if loud:
            self.unreadWarning.emit()

    def clear(self) -> None:
        self._view.clear()
        self._lines = 0
        self._count_label.setText("0 行")

    def _copy_all(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(self._view.toPlainText())
