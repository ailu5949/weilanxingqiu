# -*- coding: utf-8 -*-
"""打包版的入口脚本。

**做两件事：查有效期，然后转交给配置界面。** 界面本身就是运行入口（F8 启动／
暂停、F9 停止），所以打包版不需要命令行——这正是要打包的原因。

有效期那道闸**只能接在这里**：这个文件是打包版专属入口，源码模式物理上不经过
它，于是「仅打包版生效」不靠任何判断成立。判定与文案在 `wechat_helper.expiry`，
弹框在 `wechat_helper.ui.expiry_notice`，两者都能脱开 Qt 单测。

单独一个文件而不是直接指向 `wechat_helper/ui/__main__.py`，是因为 PyInstaller
的入口脚本会以 `__main__` 的身份执行：直接指过去的话，那个模块里
`if __name__ == "__main__"` 的分支与包导入会绕在一起，出问题时症状很怪。
留一层薄壳最省事。
"""
from __future__ import annotations

import sys


def main() -> int:
    # **有效期先查，两条支路分叉之前。**
    #
    # 接在这里而不是 `app.main()` / `ui.main()` 里，是因为这个文件是**打包版专属
    # 入口**：源码模式（`python -m wechat_helper`、`python -m wechat_helper.ui`、
    # 全套单元测试）物理上不经过它，「仅打包版生效」这件事不靠任何判断成立。
    # `expiry.is_expired()` 自己也查 `is_frozen()`，两道闸——哪天有人把这一段挪
    # 进包内，源码模式照样不受影响。
    #
    # 两条支路的处置不同：命令行印字（弹框在脚本里调时压根没人看得见），
    # 界面弹框（双击 exe 的人不看控制台）。
    from wechat_helper import expiry

    if expiry.is_expired():
        if len(sys.argv) > 1:
            return expiry.notify_console()

        from wechat_helper.ui import expiry_notice

        return expiry_notice.notify_gui()

    # **然后查「这个包配好了没有」。** 授权公钥与服务器地址忘了换的话，包照样
    # 打得出来、界面照样打得开，出错要到客户输入卡密那一刻才发生，而两种提示都
    # 会把排查引向使用者的网络。宁可自己这边打不开，也不要发出去之后每个客户都
    # 装不上。它与有效期那道闸接在同一处、理由也一样：这是打包版专属入口，源码
    # 模式物理上不经过，`not_configured()` 自己再查一次 `is_frozen()`。
    from wechat_helper.license import shipcheck

    if shipcheck.not_configured():
        if len(sys.argv) > 1:
            return shipcheck.notify_console()
        return shipcheck.notify_gui()

    # **有已经下载好的新版本就先换上**（使用者 2026-10-10：下载完提示重启生效，重启时替换）。
    # 只在不带参数时做——`--version`／`--check` 是自检，不该顺手把软件换掉。替换要等本进程
    # 退出之后才进得了文件，所以这里只是备份配置、解压暂存、启动脚本，然后立刻退出。
    if len(sys.argv) == 1:
        from wechat_helper import updater
        from wechat_helper.paths import runtime_root
        from wechat_helper.version import __version__

        if updater.apply_pending_on_start(
            runtime_root(), __version__,
            confirm=lambda pending: updater.ask_apply_native(pending, __version__),
        ):
            return 0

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
