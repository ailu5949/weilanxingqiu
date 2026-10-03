# -*- coding: utf-8 -*-
"""签名载荷的规范化字节表示。

签名签的是**字节**，不是字典。客户端与服务端各自序列化，只要差一个字节
（键序、空格、`ensure_ascii`、浮点格式）签名就验不过，而两边打印出来的东西
看着一模一样。所以序列化只有这一份实现，两边 import 同一个函数。

三条规则，每条都对应一种会差字节的写法：

- `sort_keys=True`——两边构造字典的顺序不可能永远一致；
- `ensure_ascii=False` + UTF-8 编码——`tier` 是中文（「月卡」）；
- `separators=(",", ":")`——默认的 `", "` 带空格。

**不许用 `str(dict)` 或 pickle**：前者依赖插入顺序，后者依赖 Python 版本，
两者都会在「某天换了个 Python 版本」时静默失效。
"""
from __future__ import annotations

import json


def payload_bytes(payload: dict) -> bytes:
    """把签名载荷变成两边逐字节相同的表示。"""
    return json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
