# -*- coding: utf-8 -*-
"""卡密的生成与校验位。

字符集去掉 0/O/1/I/L——卡密要靠人从旺旺消息里抄进输入框，这几个在多数字体下
分不清。校验位让客户端**发请求之前**就挡掉输错的码。
"""
from __future__ import annotations

import random

字符集 = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
前缀 = "XLZS"


def _校验位(body: str) -> str:
    """按位加权求和取模。够挡住「抄错一位」「顺手换两位」这类人为错误。

    **它不是防伪**——防伪靠服务端查库。所以不用密码学哈希，那只会让卡密变长。
    """
    total = sum((i + 1) * 字符集.index(ch) for i, ch in enumerate(body) if ch in 字符集)
    return 字符集[total % len(字符集)]


def make_code(rng: random.Random | None = None) -> str:
    """生成一个卡密：`XLZS-XXXX-XXXX-XXXY`，`Y` 是校验位。"""
    r = rng or random.SystemRandom()
    body = "".join(r.choice(字符集) for _ in range(11))
    full = body + _校验位(body)
    return f"{前缀}-{full[0:4]}-{full[4:8]}-{full[8:12]}"


def check_digit_ok(code) -> bool:
    """校验位对不对。**任何异常都当成不对**——输入框里什么都可能被粘进来。"""
    try:
        parts = str(code).strip().upper().split("-")
        if len(parts) != 4 or parts[0] != 前缀:
            return False
        full = "".join(parts[1:])
        if len(full) != 12 or any(ch not in 字符集 for ch in full):
            return False
        return _校验位(full[:11]) == full[11]
    except Exception:  # noqa: BLE001
        return False
