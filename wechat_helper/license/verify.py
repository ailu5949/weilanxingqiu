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
#: **2026-10-04 部署 license.schome.vip 时生成的正式公钥**（有测试钉着）。生成方法见
#: `license_server/tools/gen_keys.py`；对应的私钥只在服务器 `.env` 里，绝不进这个仓库。
#: 换服务器、重新生成密钥时，这里与所有已经发出去的客户端**一起**作废，要重新打包。
#:
#: 原先的占位值（`shipcheck.占位公钥`）解码后恰好 32 字节，是一把「构造得出来」的假
#: 公钥；shipcheck 靠它认出「忘了换」。
PUBLIC_KEY_B64 = "5gFF+AEFqGjk05JOZEQxKcfSp2N0b3Ti6VGl9wqpVK4="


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
