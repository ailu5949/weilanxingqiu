# -*- coding: utf-8 -*-
"""打包版的入口脚本。

**只做一件事：转交给配置界面。** 界面本身就是运行入口（F8 启动／暂停、
F9 停止），所以打包版不需要命令行——这正是要打包的原因。

单独一个文件而不是直接指向 `wechat_helper/ui/__main__.py`，是因为 PyInstaller
的入口脚本会以 `__main__` 的身份执行：直接指过去的话，那个模块里
`if __name__ == "__main__"` 的分支与包导入会绕在一起，出问题时症状很怪。
留一层薄壳最省事。
"""
from __future__ import annotations

import sys


def main() -> int:
    # **带参数时转交命令行入口**，最要紧的是 `--check`：
    #
    #     蔚蓝助手.exe --check
    #
    # 它会把全部素材、模板、主循环装配跑一遍并逐条报告。这是打包版**唯一**
    # 能端到端自检的办法——界面起来只说明 Qt 没问题，而素材是不是齐、模板建不
    # 建得起来，要到按下 F8 那一刻才知道，那时出错就晚了。
    # 朋友那边出问题时，让他跑一次这个命令也比截图问答快得多。
    if len(sys.argv) > 1:
        from wechat_helper.app import main as cli_main

        return cli_main(sys.argv[1:])

    from wechat_helper.ui.__main__ import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
