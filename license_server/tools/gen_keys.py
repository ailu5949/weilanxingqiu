# -*- coding: utf-8 -*-
"""生成 Ed25519 密钥对。**只跑一次，私钥绝不进版本库。**

## 为什么开头要切 UTF-8

简中 Windows 控制台默认 GBK，而这两行的**标签是中文**。标签变成乱码时，屏幕上
就只剩两行长得一模一样的 base64——而这两行的去向完全相反：一行进服务器环境
变量，另一行进客户端源码。**贴反了就是把私钥提交进版本库**，那等于整套授权
当场失效，而且是不可撤销的（提交历史里删不干净）。

所以除了切 UTF-8，每行还带一个纯 ASCII 的记号（PRIVATE / PUBLIC）——万一编码
那一步还是失败了，靠这个记号也分得清。
"""
import base64
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def _切utf8() -> None:
    """把控制台切成 UTF-8，绝不抛——切不动就靠上面那个 ASCII 记号兜底。"""
    for 流 in (sys.stdout, sys.stderr):
        try:
            流.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_切utf8()

priv = Ed25519PrivateKey.generate()
raw_priv = priv.private_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PrivateFormat.Raw,
    encryption_algorithm=serialization.NoEncryption(),
)
raw_pub = priv.public_key().public_bytes(
    encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
)

print("[PRIVATE] 私钥 —— 放服务器环境变量 LICENSE_PRIVATE_KEY，**绝不进 git**：")
print(base64.b64encode(raw_priv).decode())
print()
print("[PUBLIC]  公钥 —— 贴进 wechat_helper/license/verify.py 的 PUBLIC_KEY_B64：")
print(base64.b64encode(raw_pub).decode())
print()
print("两行长得一样，别贴反了：带 [PRIVATE] 的那一行**永远不要**出现在源码里。")
