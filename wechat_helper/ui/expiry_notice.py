# -*- coding: utf-8 -*-
"""到期提示弹框：说一句话，点确定，退出。**绝不构造 MainWindow**。

## 为什么另开一个模块而不是塞进 `ui/__main__.py`

那个入口做的是「铺配置 → 声明 DPI → 起主窗口」，而这一刻的结论恰恰是**不许继续
使用**：不该去读配置、不该注册热键、更不该起那个能按 F8 的窗口。两件事放在一个
函数里，迟早有人在改另一半时把 return 漏掉。

## 启动顺序仍然是硬约束

`enable_dpi_awareness()` 必须在 `QApplication` 之前——DPI 感知级别一个进程只能设
一次，而 `QApplication` 自己也会设，顺序颠倒会让三级回退全部失败并打出「所有识别
都不可信」那句**误报**（见 `ui/__main__.py` 的模块说明）。这条支路虽然弹完就退、
压根不截图，仍然照规矩来：例外一旦开了口子，下一个照抄的人就不知道那是例外。

所以 `from PySide6...` 写在函数体内，物理上没法有人把它提到文件顶部。

## 弹框炸了也不许放行

Qt 起不来（缺 DLL、远程会话没有桌面）的时候，**不能因此变成「继续使用」**。所以
这里先把同一句话印到控制台（打包版是带控制台的），再去弹框；弹框失败只记一条
异常，退出码照旧非 0。
"""
from __future__ import annotations

import logging
import sys

from wechat_helper.expiry import EXPIRY_MESSAGE, notify_console, update_notice


def show_plain_box(title: str, text: str) -> None:
    """弹那个只有一颗「确定」的框。异常由调用方兜。

    **「不许继续使用」的场合不止到期一种**（还有「这个包的占位值没换」），
    而它们要说的话不同、要守的规矩完全一样：绝不构造 MainWindow、
    `enable_dpi_awareness()` 必须在 `QApplication` 之前、弹不出来也不许放行。
    所以把框本身抽出来，别让第二种场合去照抄这几条——照抄的那份迟早漏一条。
    """
    # 必须在 QApplication 之前，见模块说明。**不要**把这个 import 提到顶部。
    from wechat_helper.window import enable_dpi_awareness

    enable_dpi_awareness()

    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication(sys.argv)
    box = QMessageBox()
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Information)
    box.setText(title)
    box.setInformativeText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()
    del app  # 只是让「这个 app 是本函数造的」这件事在读代码时看得见


def _show_box() -> None:
    """到期那一种。"""
    show_plain_box(EXPIRY_MESSAGE, update_notice())


def notify_gui() -> int:
    """界面支路的处置：印一句 + 弹框 + 非 0 退出码。"""
    code = notify_console()
    try:
        _show_box()
    except Exception:
        # 弹框没能显示不改变结论，见模块说明。
        logging.exception("到期提示弹框没能显示——同一句话已经印在控制台上")
    return code
