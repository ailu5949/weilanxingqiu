# -*- coding: utf-8 -*-
"""胶囊开关。

**为什么不用 QCheckBox：** 这些开关控制的是「要不要真的发送点击」「要不要领双倍
奖励」这类**有后果**的行为。胶囊的开/关姿态整体变色，扫一眼就能看出当前状态；
小方框里的勾要凑近看，而这个窗口里有七八个开关上下排布。

**颜色为什么走 `qproperty-` 而不是构造时注入调色板：**

注入调色板意味着切换主题时得去找到每一个开关、逐个调 `apply_palette()`——漏掉
一个就会有个开关颜色不跟着变，而这种漏是看两遍才发现的。`qproperty-` 让颜色成为
QSS 的一部分：`app.setStyleSheet(...)` 一设，Qt 自己把新值写回每个实例，没有
「记得同步」这回事。

QSS 里对应的写法（见 `theme.py`）：

    Switch {
        qproperty-trackOn: #2f5d8a;
        qproperty-trackOff: #d6d4ce;
        qproperty-knobColor: #ffffff;
    }
"""
from __future__ import annotations

from PySide6.QtCore import Property, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton

#: 控件尺寸与滑块几何。写成常量是因为 `paintEvent` 与 `sizeHint` 必须用同一组数，
#: 分开写就会有「画出来的和占位不一样」那种错位。
_WIDTH = 32
_HEIGHT = 18
_KNOB = 14
_MARGIN = 2


class Switch(QAbstractButton):
    """32×18 的胶囊开关。用 Qt 自带的 `toggled(bool)` 信号，不另造。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(_WIDTH, _HEIGHT)
        # 兜底色：QSS 还没套上时（比如单独实例化做冒烟）也画得出来，不至于全黑。
        self._track_on = QColor("#2f5d8a")
        self._track_off = QColor("#d6d4ce")
        self._knob_color = QColor("#ffffff")

    # ---------- 供 QSS 注入的颜色 ----------

    def _get_track_on(self) -> QColor:
        return self._track_on

    def _set_track_on(self, color: QColor) -> None:
        self._track_on = QColor(color)
        self.update()

    def _get_track_off(self) -> QColor:
        return self._track_off

    def _set_track_off(self, color: QColor) -> None:
        self._track_off = QColor(color)
        self.update()

    def _get_knob_color(self) -> QColor:
        return self._knob_color

    def _set_knob_color(self, color: QColor) -> None:
        self._knob_color = QColor(color)
        self.update()

    trackOn = Property(QColor, _get_track_on, _set_track_on)
    trackOff = Property(QColor, _get_track_off, _set_track_off)
    knobColor = Property(QColor, _get_knob_color, _set_knob_color)

    # ---------- 绘制 ----------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)

        painter.setBrush(self._track_on if self.isChecked() else self._track_off)
        radius = _HEIGHT / 2
        painter.drawRoundedRect(QRectF(0, 0, _WIDTH, _HEIGHT), radius, radius)

        painter.setBrush(self._knob_color)
        left = _WIDTH - _KNOB - _MARGIN if self.isChecked() else _MARGIN
        painter.drawEllipse(QRectF(left, _MARGIN, _KNOB, _KNOB))

        if not self.isEnabled():
            # 停用态压暗整体，而不是只灰掉滑块：整块变淡才像「这一项现在不可改」，
            # 只灰滑块看起来像「开关坏了」。
            #
            # 覆盖层的透明度要够狠。最初取 90，实测停用的「开」与可用的「开」几乎
            # 一样，而一个看起来可点的停用开关只会招人反复去点、以为界面卡了。
            painter.setBrush(QColor(128, 128, 128, 140))
            painter.drawRoundedRect(QRectF(0, 0, _WIDTH, _HEIGHT), radius, radius)
