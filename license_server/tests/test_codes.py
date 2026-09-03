# -*- coding: utf-8 -*-
"""卡密格式与校验位。

校验位的用处是让**客户端在发请求之前**就挡掉输错的码。没有它，服务器会被
一堆无效请求打，客服也要处理一堆「我输了没反应」——而那些其实是少打了一位。

字符集去掉了 0/O、1/I/L：卡密要靠人从旺旺消息里抄进输入框，这几个字符在
多数字体下分不清。
"""
from __future__ import annotations

import random

from app import codes


def test_格式是四段():
    code = codes.make_code(random.Random(0))
    assert code.startswith("XLZS-")
    assert len(code.split("-")) == 4


def test_不含易混字符():
    """只查随机生成的那一段——固定前缀「XLZS」本身含 L，它是品牌字面量、
    不是抄错风险（使用者已经知道它写的是「XLZS」，不存在认错这个字的问题）。
    """
    for seed in range(200):
        code = codes.make_code(random.Random(seed))
        body = code.split("-", 1)[1]
        for ch in body:
            assert ch not in "0O1IL"


def test_自己生成的码校验位过得了():
    for seed in range(200):
        assert codes.check_digit_ok(codes.make_code(random.Random(seed)))


def test_改一个字符校验位就过不了():
    """这才是校验位存在的意义——不是「能算出来」，是「错了能发现」。"""
    code = codes.make_code(random.Random(1))
    坏的 = code[:-2] + ("A" if code[-2] != "A" else "B") + code[-1]
    assert not codes.check_digit_ok(坏的)


def test_乱七八糟的输入不抛异常():
    """输入框里什么都可能被粘进来。"""
    for 垃圾 in ("", "XLZS", "中文", "XLZS-----", None):
        assert codes.check_digit_ok(垃圾) is False


def test_一万个码不重复():
    rng = random.Random(7)
    assert len({codes.make_code(rng) for _ in range(10000)}) == 10000
