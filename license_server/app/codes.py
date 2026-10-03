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
    """按位加权求和取模。

    **实测结论比「够挡住抄错一位、顺手换两位」更强**：穷举验过 11 个身位上
    任意单字符替换（10230 种组合）与任意两位互换（51150 种组合），**100% 检出，
    一种漏检都没有**。这不是巧合，全靠 `len(字符集)` 恰好是质数 31——权重
    1~11 因此全部与模数互质，单字符替换查的是「差值 × 权重 ≡ 0 (mod 31)」，
    质数模下只有差值为 0（也就是没真的改）才会成立；两位互换等价于两个位置
    的权重差乘以两字符的差值，权重互不相同、模数又是质数，同理只有两字符
    本来就相同（没真的换）才会漏检。**哪一位错了都一样**，因为这个结论对
    全部权重成立，不是只验了某一个位置。

    **别往字符集里加字符**——凑成 32 就跌进 2 的幂，权重为偶数的那些位置立刻
    开始漏检（偶数权重与偶数模数不再互质，最大公约数变成 2）。实测过：
    31 个字符时单字符替换漏检 0/10230（0.00%）；只加一个字符凑到 32 个，
    同样的测试漏检 416/10912（3.81%）。`tests/test_codes.py::
    test_字符集长度与全部权重互质` 守着这件事，加字符会让它当场变红。

    **它仍然不是防伪**——防伪靠服务端查库。所以不用密码学哈希，那只会让卡密变长。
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
