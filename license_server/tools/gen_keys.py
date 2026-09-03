# -*- coding: utf-8 -*-
"""生成 Ed25519 密钥对。**只跑一次**，私钥绝不进版本库。"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

priv = Ed25519PrivateKey.generate()
raw_priv = priv.private_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PrivateFormat.Raw,
    encryption_algorithm=serialization.NoEncryption(),
)
raw_pub = priv.public_key().public_bytes(
    encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
)
print("私钥（放服务器环境变量 LICENSE_PRIVATE_KEY，别进 git）：")
print(base64.b64encode(raw_priv).decode())
print()
print("公钥（贴进 wechat_helper/license/verify.py 的 PUBLIC_KEY_B64）：")
print(base64.b64encode(raw_pub).decode())
