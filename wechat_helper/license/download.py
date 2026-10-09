# -*- coding: utf-8 -*-
"""下载更新包用的那一层网络调用。

`wechat_helper/` 下**只有 `license/` 子包能 import 网络栈**（有扫源码的测试守着），所以
更新模块（`wechat_helper.updater`）下载时通过这里拿连接，自己不碰 urllib。
"""
from __future__ import annotations

import urllib.request


def open_url(url: str, timeout: float):
    """打开一个 https 连接，返回可 `read()` 的响应（用 with 管理）。"""
    return urllib.request.urlopen(url, timeout=timeout)
