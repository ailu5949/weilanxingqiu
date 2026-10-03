# -*- coding: utf-8 -*-
"""Ed25519 验签，以及编译进程序的那把公钥。

## 为什么不能只靠 HTTPS

客户在自己电脑上有管理员权限：改 hosts 指向自己的服务器、再装一张自签根证书，
HTTPS 就伪造得出来。而验签要绕过得改客户端二进制本身，门槛高一个量级。

## 绝不抛异常

传进来的东西是从网络上下来的，什么样都可能。抛异常会把调用它的工作线程整个
带走——那正是 `CaptureLoopStep.run_once` 里「每一句都必须被兜住」那条教训
（实机 2026-08-07 就是这么静默死掉的）。所以一律返回真假。
"""
from __future__ import annotations

import base64
import logging

from license_protocol.canonical import payload_bytes

logger = logging.getLogger(__name__)

#: 服务端签发用的私钥所对应的公钥（base64 的裸 32 字节）。
#:
#: **部署时替换成你自己那把。** 生成方法见
#: `license_server/tools/gen_keys.py`；私钥只放服务器，绝不进这个仓库。
#:
#: 这串占位符解码后恰好 32 字节（Ed25519 公钥的定长）——多一个字节
#: `from_public_bytes` 就会拒绝，`load_builtin_public_key()` 只能返回
#: `None`，`test_内置公钥是一把合法的_ed25519_公钥` 当场就红。占位符
#: 也必须是一把「构造得出来」的假公钥，不能只是随手一串字符。
PUBLIC_KEY_B64 = "ZG9uJ3Qgc2hpcCB0aGlzIHBsYWNlaG9sZGVyIGtleSE="


def load_builtin_public_key():
    """把 `PUBLIC_KEY_B64` 解成公钥对象；解不出来返回 ``None``。"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        raw = base64.b64decode(PUBLIC_KEY_B64, validate=True)
        return Ed25519PublicKey.from_public_bytes(raw)
    except Exception:  # noqa: BLE001 - 见模块说明，这里绝不抛
        logger.exception("内置公钥解不出来——这个包发不出去，必须重打")
        return None


def verify_payload(payload: dict, sig_b64: str, *, public_key=None) -> bool:
    """载荷与签名对得上吗。任何异常都当作「对不上」。

    `public_key` 只给测试注入临时密钥用；正常路径走内置那把。
    """
    key = public_key if public_key is not None else load_builtin_public_key()
    if key is None:
        return False
    try:
        key.verify(base64.b64decode(sig_b64, validate=True), payload_bytes(payload))
        return True
    except Exception:  # noqa: BLE001 - 验签失败是常态，不是异常事件
        return False
