# -*- coding: utf-8 -*-
"""配置界面入口：`python -m wechat_helper.ui`。

**启动顺序是硬约束：`enable_dpi_awareness()` 必须在 `QApplication` 之前。**

DPI 感知级别一个进程只能设一次（重复调用返回 `E_ACCESSDENIED`，见
`wechat_helper.window.enable_dpi_awareness` 的说明），而 `QApplication` 构造时
自己也会设。顺序颠倒的话，`enable_dpi_awareness()` 的三级回退会全部失败并返回
``"unaware"``，于是打出「所有识别都不可信」的告警——**那是误报**，Qt 其实已经
把它设成了 Per-Monitor V2。

误报比不报更糟：不报只是少一条提示，误报会把排查引向「先去把显示缩放调成
100%」这个完全无关的方向，而真正的问题在别处。所以这里的 import 也是延后的——
`from PySide6...` 写在函数体内，就没法有人不小心把它提到文件顶部、让 Qt 在
`enable_dpi_awareness()` 之前被加载。
"""
from __future__ import annotations

import logging
import sys


def main(argv: list[str] | None = None) -> int:
    """打开配置界面。返回值即进程退出码。"""
    # **在 basicConfig 之前**：日志同样是中文，而简中 Windows 控制台默认 GBK。
    # 这里的 `encoding="utf-8"` 只管文件 handler，管不到 stderr。
    from wechat_helper.console import use_utf8_output

    use_utf8_output()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )

    from wechat_helper import log_file

    log_file.install()

    # 打包版首次启动时，exe 旁边还没有 config/。**必须在读配置之前铺**，
    # 否则界面一起来就是「配置文件不存在」。源码模式下这一句什么都不做。
    from wechat_helper.first_run import ensure_user_config

    ensure_user_config()

    # 必须在 QApplication 之前，见模块说明。**不要**把这个 import 提到顶部。
    from wechat_helper.window import enable_dpi_awareness

    dpi_level = enable_dpi_awareness()
    if dpi_level == "unaware":
        logging.warning(
            "无法声明进程 DPI 感知：若系统显示缩放不是 100%%，截图会被降采样，"
            "所有识别都不可信。请把显示缩放设为 100%% 后重试"
        )
    else:
        logging.info("已声明进程 DPI 感知：%s", dpi_level)

    from PySide6.QtWidgets import QApplication

    from wechat_helper.ui.main_window import MainWindow

    app = QApplication(list(argv) if argv is not None else sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
