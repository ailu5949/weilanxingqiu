# -*- coding: utf-8 -*-
"""数字框：上下叠放的加减按钮 + 自绘箭头。

**为什么不能直接用 QSpinBox。** 两层原因，缺一条都还是坏的：

一、Windows 11 样式把加减按钮**并排**放（左加、右减），不是上加下减。实测
   `subControlRect` 给出 up=(94,4,21,18)、down=(115,4,21,18)——同一行、左右分。
   而且控件上下各约 4 像素是死区。于是照着「上面那半是加」的常识去点，点到的要么
   是减、要么是空白，症状就是「上箭头点了没反应」。

二、QSS 一旦给 QSpinBox 设了 border/padding（本项目为了配深浅两套主题必须设），
   Qt 就改用 QStyleSheetStyle 画这个复合控件。它**只在 `::up-arrow` 带 `image`
   时才画箭头**——只写按钮的位置和大小，得到的是两块什么都没有的空白。几何全对、
   点了也管用，但看起来像控件坏了。

所以：位置交给 QSS（`theme.py` 里那几条 `::up-button` / `::down-button` 规则，
Qt 的命中判定跟着它们走），箭头自己画。换样式也不受影响，因为两件事都不再依赖
底层样式的行为。

箭头颜色走 `qproperty-arrowColor`，和 `switch.py` 同一套路——切主题时 QSS 一设，
Qt 自己把新值写回每个实例，没有「记得逐个同步」这回事。
"""
from __future__ import annotations

from PySide6.QtCore import Property, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QSpinBox, QStyle, QStyleOptionSpinBox

#: 箭头三角的半宽与半高（像素）。小于这个数在 12.5px 字号下会糊成一个点。
_ARROW_HALF_W = 3.5
_ARROW_HALF_H = 2.0


class Spin(QSpinBox):
    """加减按钮上下叠放、箭头自绘的数字框。取值行为与 QSpinBox 完全一致。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # 兜底色：QSS 还没套上时也画得出来（比如单独实例化做冒烟）。
        self._arrow_color = QColor("#22221f")

    # ---------- 供 QSS 注入的颜色 ----------

    def _get_arrow_color(self) -> QColor:
        return self._arrow_color

    def _set_arrow_color(self, color: QColor) -> None:
        self._arrow_color = QColor(color)
        self.update()

    arrowColor = Property(QColor, _get_arrow_color, _set_arrow_color)

    # ---------- 几何 ----------

    def button_rects(self) -> tuple[QRect, QRect]:
        """`(上按钮, 下按钮)` 的矩形。

        单独开一个方法是为了让测试能按**真实的命中区域**断言，而不是照着实现
        重算一遍——重算等于用它自己的答案考它自己。
        """
        option = QStyleOptionSpinBox()
        option.initFrom(self)
        style = self.style()
        return (
            style.subControlRect(QStyle.CC_SpinBox, option, QStyle.SC_SpinBoxUp, self),
            style.subControlRect(QStyle.CC_SpinBox, option, QStyle.SC_SpinBoxDown, self),
        )

    # ---------- 绘制 ----------

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        up, down = self.button_rects()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        # 到头的那一侧画淡一点：这是「再点也不动了」的唯一提示，原生数字框也这么做。
        self._draw_arrow(painter, up, up=True, active=self.value() < self.maximum())
        self._draw_arrow(painter, down, up=False, active=self.value() > self.minimum())

    def _draw_arrow(self, painter: QPainter, rect: QRect, *, up: bool, active: bool) -> None:
        if rect.isEmpty():
            return
        colour = QColor(self._arrow_color)
        if not (active and self.isEnabled()):
            colour.setAlpha(70)
        painter.setBrush(colour)

        cx = rect.center().x() + 0.5
        cy = rect.center().y() + 0.5
        tip = cy - _ARROW_HALF_H if up else cy + _ARROW_HALF_H
        base = cy + _ARROW_HALF_H if up else cy - _ARROW_HALF_H
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(cx, tip),
                    QPointF(cx - _ARROW_HALF_W, base),
                    QPointF(cx + _ARROW_HALF_W, base),
                ]
            )
        )
