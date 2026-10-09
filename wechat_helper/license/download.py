# -*- coding: utf-8 -*-
"""下载更新包用的那一层网络调用。

`wechat_helper/` 下**只有 `license/` 子包能 import 网络栈**（有扫源码的测试守着），所以
更新模块（`wechat_helper.updater`）下载时通过这里拿连接，自己不碰 urllib。
"""
from __future__ import annotations

import urllib.request


def open_url(url: str, timeout: float):
    """打开一个 https 连接，返回可 `read()` 的响应（用 with 管理）。"""
    return urllib.request.urlopen(quote_url(url), timeout=timeout)


def quote_url(url: str) -> str:
    """把链接里的中文等非 ASCII 字符编码成 %XX（已经编码过的 %XX 原样保留）。

    `urllib` 遇到链接里的汉字会直接抛 `UnicodeEncodeError`，下载就失败了；浏览器会自动
    编码所以手点没事，**程序里必须自己编**。"""
    import urllib.parse

    return urllib.parse.quote(url, safe=":/?&=%#+@~!$'()*,;-._")
