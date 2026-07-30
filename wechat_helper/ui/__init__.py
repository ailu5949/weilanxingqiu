# -*- coding: utf-8 -*-
"""配置界面（PySide6）。

**本文件必须保持为空（除这段说明）。**

一旦这里 import 了任何 Qt 符号，`from wechat_helper.ui.xxx import yyy` 就会连带
拉起 Qt。而本项目的约定是：控制台入口与全套单元测试都不依赖 PySide6——没装它的
环境（比如只想跑测试的机器、CI）也必须能跑通。空的 `__init__` 是守住这条的唯一
办法，因为 Python 导入子模块时一定会先执行包的 `__init__`。

界面代码本身分散在同目录的各个模块里，装配在 `main_window.py`，入口在
`__main__.py`（`python -m wechat_helper.ui`）。
"""
