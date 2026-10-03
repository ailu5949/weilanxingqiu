# -*- coding: utf-8 -*-
"""签名载荷的规范化，以及客户端验签。

## 为什么要「规范化」这一步

签名签的是**字节**，不是字典。客户端与服务端各自把同一个载荷序列化成字节，
只要有一个字节不同——键的顺序、空格、`ensure_ascii`、浮点数格式——签名就验不过。
而那时的表现极难查：服务端说「我签得没错」，客户端说「签名不对」，两边看到的
数据肉眼一模一样。

所以序列化只有一份实现（`license_protocol.canonical`），客户端与服务端**import
同一个函数**，这是 spec 2.7「同一个仓库」那条的真正原因。

## 为什么不用 `str(dict)` 或 pickle

字典的 `str()` 依赖插入顺序、pickle 依赖 Python 版本。两者都会在「某天换了个
Python 版本」时静默失效。
"""
from __future__ import annotations

import unittest

from license_protocol import canonical


class 规范化Tests(unittest.TestCase):
    def test_键序不影响结果(self):
        """两边构造字典的顺序不可能永远一致，而它绝不能影响签名。"""
        甲 = canonical.payload_bytes({"b": 2, "a": 1})
        乙 = canonical.payload_bytes({"a": 1, "b": 2})

        self.assertEqual(甲, 乙)

    def test_中文不转义(self):
        """`tier` 是中文（「月卡」）。`ensure_ascii` 两边不一致就会字节不同。"""
        原文 = canonical.payload_bytes({"tier": "月卡"})

        self.assertIn("月卡".encode("utf-8"), 原文)

    def test_不留多余空格(self):
        self.assertNotIn(b" ", canonical.payload_bytes({"a": 1, "b": 2}))

    def test_嵌套字典也按键序(self):
        """`policy` 是嵌套的一层，漏了它就只有那一支会验不过——最难查的形态。"""
        甲 = canonical.payload_bytes({"p": {"y": 2, "x": 1}})
        乙 = canonical.payload_bytes({"p": {"x": 1, "y": 2}})

        self.assertEqual(甲, 乙)

    def test_结果是_bytes_不是_str(self):
        self.assertIsInstance(canonical.payload_bytes({"a": 1}), bytes)


class 错误码Tests(unittest.TestCase):
    def test_每个错误码都有中文说明(self):
        """光给使用者一个 `KICKED` 等于让他去读代码——与 `pause_reasons` 同一条。"""
        from license_protocol import errors

        码 = [v for k, v in vars(errors).items() if k.isupper() and isinstance(v, str)]
        self.assertTrue(码)
        for 一个 in 码:
            with self.subTest(码=一个):
                说明 = errors.describe(一个)
                self.assertTrue(说明.strip())
                self.assertNotEqual(说明, 一个, msg="说明不能就是码本身")


class 验签Tests(unittest.TestCase):
    """**只测「验」，不测「签」**——私钥在服务端，客户端只有公钥。

    这里用一对**临时生成**的密钥自签自验，验证的是「验签这条路走得通」，
    而不是「内置的那把公钥对不对」。后者由 Task 6 的端到端测试覆盖。
    """

    def test_签得对就验得过(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import base64

        from wechat_helper.license import verify

        私钥 = Ed25519PrivateKey.generate()
        公钥 = 私钥.public_key()
        载荷 = {"code": "X", "expires_at": "2026-10-01T00:00:00Z"}
        签名 = base64.b64encode(私钥.sign(canonical.payload_bytes(载荷))).decode()

        self.assertTrue(verify.verify_payload(载荷, 签名, public_key=公钥))

    def test_载荷被改一个字就验不过(self):
        """这正是它存在的意义：改 hosts 伪造响应也过不了这一关。"""
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import base64

        from wechat_helper.license import verify

        私钥 = Ed25519PrivateKey.generate()
        载荷 = {"code": "X", "expires_at": "2026-10-01T00:00:00Z"}
        签名 = base64.b64encode(私钥.sign(canonical.payload_bytes(载荷))).decode()

        改过 = dict(载荷, expires_at="2099-01-01T00:00:00Z")
        self.assertFalse(
            verify.verify_payload(改过, 签名, public_key=私钥.public_key())
        )

    def test_签名是垃圾时返回假而不是抛异常(self):
        """网络上来的东西什么样都可能，抛异常会把工作线程整个带走。"""
        from wechat_helper.license import verify

        self.assertFalse(verify.verify_payload({"a": 1}, "这不是 base64"))

    def test_内置公钥是一把合法的_ed25519_公钥(self):
        """占位符或者手抖少一个字符时，要在这里就红，而不是等实机激活失败。"""
        from wechat_helper.license import verify

        self.assertIsNotNone(verify.load_builtin_public_key())
