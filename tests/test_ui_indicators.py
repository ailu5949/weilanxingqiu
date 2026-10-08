# -*- coding: utf-8 -*-
"""勾选框与单选钮的**指示器**必须看得见，两套主题都要。要拉起 Qt，没装就跳过。

## 使用者 2026-08-13 报的两件事

- 浅色下勾选框的边框看不清；
- 「目标判定」那对单选钮（任一满足／同时满足）**选中状态完全看不出来，深浅
  两套都看不出**，根本不知道点了没有。

## 量出来的原因：指示器压根没进 QSS

`theme.py` 的模板里关于它们只有一行 `QCheckBox {{ color: {text}; }}`——**没有
任何 `::indicator` 规则**，于是 Qt 一直用 Windows 原生样式画那两个小方块／小圆
圈，用的是系统灰，与我们这套配色完全无关：

| | 浅色 | 深色 |
| --- | --- | --- |
| 勾选框边框 | `#b7b6b4`（底色 `#e9e8e5`） | `#121211`（底色 `#171716`） |
| 单选钮选中的那个点 | `#595855`，**只有 12 像素** | `#8c8b88`，同样 12 像素 |

两套里 `accent` 一个像素都没出现过——「选中」这件事在画面上没有任何颜色语言，
只有一小撮灰点。**这与 `Spin` 那次是同一类**：QSS 一旦介入，控件的绘制就不能
再指望底层样式，该自己画的必须自己画。

## 这里守的两条性质

一、**选中要有 `accent`**：选中态的指示器里必须出现足够多的强调色像素，未选中
   态里一个都不许有——「有没有点上」靠颜色区分，不靠一小撮灰点的形状。

二、**未选中的边框要与底色拉开**：浅色下那个边框曾经与背景只差 50 个灰阶。这里
   按亮度差判，门槛比当时的差距高得多。

两条都对**两套主题**各测一遍：深色好使不代表浅色好使，这次报上来的正是浅色。
"""
from __future__ import annotations

import unittest

try:  # pragma: no cover - 装没装 PySide6 是环境的事
    from PySide6.QtWidgets import QApplication, QCheckBox, QRadioButton, QVBoxLayout, QWidget

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

from wechat_helper.ui.theme import PALETTES, build_qss


def _app():
    """整个测试进程共用一个 QApplication——Qt 不允许有第二个。"""
    return QApplication.instance() or QApplication([])


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _luma(rgb: tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 40) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 指示器像素Tests(unittest.TestCase):
    """真的画一遍再数像素。**这类问题只有画出来才看得见**——纯字符串断言（比如
    「QSS 里有没有 ::indicator 这几个字」）挡不住「写了规则但颜色仍然糊住」。
    """

    def _shot(self, theme: str):
        """在指定主题下画一屏四个控件，返回图与每个控件的指示器区域。**框要窄到只包住指示器**——包进标签文字的话，"与底色拉得开" 那条会被文字的高对比蒙混过关。"""
        app = _app()
        app.setStyleSheet(build_qss(PALETTES[theme]))
        holder = QWidget()
        layout = QVBoxLayout(holder)
        widgets = {
            "勾选框_未勾": QCheckBox("未勾"),
            "勾选框_已勾": QCheckBox("已勾"),
            "单选钮_未选": QRadioButton("任一满足"),
            "单选钮_已选": QRadioButton("同时满足"),
        }
        widgets["勾选框_已勾"].setChecked(True)
        widgets["单选钮_已选"].setChecked(True)
        for widget in widgets.values():
            layout.addWidget(widget)
        holder.resize(220, 150)
        holder.show()
        app.processEvents()
        image = holder.grab().toImage()
        boxes = {
            name: (
                widget.geometry().x() + 1,
                widget.geometry().y() + 1,
                widget.geometry().x() + 17,
                widget.geometry().y() + widget.geometry().height() - 1,
            )
            for name, widget in widgets.items()
        }
        holder.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)
        return image, boxes

    @staticmethod
    def _count(image, box, wanted: tuple[int, int, int]) -> int:
        left, top, right, bottom = box
        hits = 0
        for y in range(top, bottom):
            for x in range(left, right):
                color = image.pixelColor(x, y)
                if _close((color.red(), color.green(), color.blue()), wanted):
                    hits += 1
        return hits

    def test_选中态里必须出现强调色(self):
        for theme in ("light", "dark"):
            image, boxes = self._shot(theme)
            accent = _rgb(PALETTES[theme]["accent"])
            for name in ("勾选框_已勾", "单选钮_已选"):
                with self.subTest(主题=theme, 控件=name):
                    self.assertGreaterEqual(
                        self._count(image, boxes[name], accent),
                        30,
                        msg="选中状态看不出来：指示器里几乎没有强调色",
                    )

    def test_未选中态里不许出现强调色(self):
        """否则「选中」与「未选中」长得一样，等于没有状态。"""
        for theme in ("light", "dark"):
            image, boxes = self._shot(theme)
            accent = _rgb(PALETTES[theme]["accent"])
            for name in ("勾选框_未勾", "单选钮_未选"):
                with self.subTest(主题=theme, 控件=name):
                    self.assertEqual(0, self._count(image, boxes[name], accent))

    def test_未选中的边框与底色拉得开(self):
        """浅色下这个边框曾经与背景只差 50 个灰阶，看不清的正是它。"""
        for theme in ("light", "dark"):
            image, boxes = self._shot(theme)
            底色 = _luma(_rgb(PALETTES[theme]["bg"]))
            for name in ("勾选框_未勾", "单选钮_未选"):
                with self.subTest(主题=theme, 控件=name):
                    left, top, right, bottom = boxes[name]
                    差 = 0.0
                    for y in range(top, bottom):
                        for x in range(left, right):
                            color = image.pixelColor(x, y)
                            亮度 = _luma((color.red(), color.green(), color.blue()))
                            差 = max(差, abs(亮度 - 底色))
                    self.assertGreaterEqual(
                        差, 90.0, msg="指示器边框与底色太接近，看不清框在哪"
                    )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
