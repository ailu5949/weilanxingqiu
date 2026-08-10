# -*- coding: utf-8 -*-
"""把控制台输出改成 UTF-8。**每个入口的第一行都要调它。**

## 为什么需要

整个项目的输出都是中文（CLAUDE.md 明写），而简中 Windows 的控制台默认是
GBK（cp936）。报告里那个 `⚠` 在 GBK 里没有对应字节，`print` 直接抛
`UnicodeEncodeError`——`python -m wechat_helper --check` 就此以退出码 1 结束。

平时加 `-X utf8` 跑撞不上，所以这个 bug 一直没被发现；打包版没有那个开关，
**朋友双击就是这个下场**。而且它崩在最后一行——前面的检查结果全都正常打印过
了，看着像「检查完了但又报错」，几乎不可能联想到编码。

## 三条实现要求，每条都有过血的教训

- **`errors="replace"`**：万一还有别的字符装不下，输出一个问号也远比中断整个
  程序好。这是**报告**，不是数据——少一个字符不影响任何判断。
- **流可能是 `None`**：打包成 windowed（`console=False`）之后 `sys.stdout` 与
  `sys.stderr` 就是 `None`。直接 `.reconfigure` 会抛 `AttributeError`，而那时
  连报错都看不见（没有控制台），表现就是「双击没反应」。
- **绝不抛异常**：它跑在所有入口的第一行，为它崩掉整个程序毫无道理。
"""
from __future__ import annotations

import sys


def use_utf8_output() -> None:
    """把 `sys.stdout` / `sys.stderr` 切到 UTF-8；任何一步失败都安静跳过。"""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError, LookupError):
            # 流已关闭、被重定向到不支持重配的对象……都不值得为它中断启动。
            continue
