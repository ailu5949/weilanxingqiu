# -*- coding: utf-8 -*-
"""Ed25519 签发。

**私钥只从环境变量读，绝不进版本库、绝不写死在代码里。** 私钥泄露等于整套
授权失效，而写进代码的密钥迟早会被复制到某个截图或某次粘贴里。

**读不到就抛，不降级。** 临时造一把钥匙签出来的东西客户端一律验不过，表现是
「所有人都激活不了」而服务端日志一切正常——起不来反而是最容易查的失败方式。
"""
from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from license_protocol.canonical import payload_bytes


def load_private_key(b64: str | None = None) -> Ed25519PrivateKey:
    raw = b64 or os.environ.get("LICENSE_PRIVATE_KEY")
    if not raw:
        raise RuntimeError("没有 LICENSE_PRIVATE_KEY——服务起不来，这是对的")
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw))


def sign(payload: dict, key: Ed25519PrivateKey) -> str:
    """签的是 `payload_bytes(payload)`，不是 `json.dumps(payload)`。

    两边**必须**走同一份规范化：差一个空格、差一次键排序，签名就永远验不过，
    而两边打印出来的数据肉眼一模一样。所以客户端与服务端共用
    `license_protocol.canonical`，`test_客户端验得过服务端签的名` 钉着这件事。
    """
    return base64.b64encode(key.sign(payload_bytes(payload))).decode()
