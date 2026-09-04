# -*- coding: utf-8 -*-
"""协议里那些时刻字段的解析。**一份权威，客户端与服务端共用。**

`expires_at`、`issued_at`、`high_water` 都是 ISO 字符串，而它们会从三个地方
进来：服务端的响应、本地缓存文件、有人手改过的本地缓存文件。最后一种不是
罕见情况——回拨检测唯一会遇到的场合就是有人想绕过它。

`dt.datetime.fromisoformat` 有三种翻车方式，表现各不相同：

- 字符串不合法 → `ValueError`；
- **根本不是字符串**（数字、`null`、列表）→ `TypeError`；
- 合法但**裸**（没有时区）→ **这一步不抛**，等到后面跟带时区的时刻一比才抛
  `TypeError: can't compare offset-naive and offset-aware datetimes`。

第三种最容易漏，因为它 parse 得出来。三种一律返回 `None`，让调用方按
「这个字段读不出来」处理——每处的处置不同，但都比在比较那一句崩掉强。

**别写成 `fromisoformat(str(值))`**：那会把 `None` 变成字符串 `"None"`、把
数字变成 `"1756900000"`，看着像接住了 `TypeError`，其实只是把它推迟成
`ValueError`；真正的问题是**裸时刻**，而 `str()` 一点忙都帮不上。
"""
from __future__ import annotations

import datetime as dt


def parse_aware(值) -> dt.datetime | None:
    """解析成带时区的时刻；解析不出、或者裸的，一律 ``None``。"""
    if not isinstance(值, str):
        return None
    try:
        时刻 = dt.datetime.fromisoformat(值)
    except ValueError:
        return None
    if 时刻.tzinfo is None or 时刻.utcoffset() is None:
        return None
    return 时刻
