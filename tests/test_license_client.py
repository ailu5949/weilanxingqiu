# -*- coding: utf-8 -*-
"""HTTP 客户端：**绝不抛异常，联不上就返回 `None`**。

## 为什么这条是硬的

`CaptureLoopStep.run_once` 那条教训：从里面漏出来的任何异常都会让工作线程
静默消失，表现是「界面还显示运行中，但什么都不再发生」——比崩掉更难查
（实机 2026-08-07 12:19:58 就是这么死的）。心跳线程同理。

而「联不上」与「服务器说你不行」必须分得开：前者返回 `None`（状态机走断网
宽限），后者返回 `{"ok": false, "error": ...}`（状态机报明确原因）。混在一起
会让断网被当成「授权失效」，挂机整晚白挂。

## 为什么用标准库 urllib

请求就是 POST 一个 JSON。引入 `requests` 只是多一个打包坑、多一个杀软因素。
"""
from __future__ import annotations

import io
import json
import unittest
import urllib.error

from wechat_helper.license.client import DEFAULT_TIMEOUT, LicenseClient


class _假响应(io.BytesIO):
    def __init__(self, body):
        super().__init__(json.dumps(body).encode("utf-8"))


def _会返回(body):
    def opener(req, timeout=None):
        return _假响应(body)
    return opener


def _会抛(exc):
    def opener(req, timeout=None):
        raise exc
    return opener


class _记下请求:
    """把 `urlopen` 收到的东西留下来——这是唯一能看见「实际发出去什么」的地方。"""

    def __init__(self, body=None):
        self.req = None
        self.timeout = None
        self._body = body if body is not None else {"ok": True}

    def __call__(self, req, timeout=None):
        self.req = req
        self.timeout = timeout
        return _假响应(self._body)

    @property
    def 正文(self) -> dict:
        return json.loads(self.req.data.decode("utf-8"))


class 正常路径Tests(unittest.TestCase):
    def test_成功时把_json_原样交回(self):
        c = LicenseClient("https://x", opener=_会返回({"ok": True, "payload": {"a": 1}}))

        self.assertEqual(c.activate("C", {}, [], "1.0")["payload"], {"a": 1})

    def test_业务错误照常交回_不是_None(self):
        """`{"ok": false}` 是服务器的明确答复，与联不上是两回事。"""
        c = LicenseClient("https://x", opener=_会返回({"ok": False, "error": "expired"}))

        self.assertEqual(c.check("C", "M", {}, [], "1.0", "open")["error"], "expired")

    def test_请求里带协议版本(self):
        """服务端要能认出老客户端，而不是让新增字段被静默忽略。"""
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).activate("C", {}, [], "1.0")

        self.assertIn("protocol", 抓.正文)


class 发到哪去了Tests(unittest.TestCase):
    """**两个方法必须各发各的地址、各带各的字段。**

    弄反的后果不是报错：`activate` 打到 `/api/check` 上会因为没带
    `machine_id` 而被判成 kicked，使用者看到的是「这张卡已经在别的电脑上激活
    了」——一句与事实完全无关、而且会让人去找卖家的话。上面那三条测试对着
    一个假 opener，**两个地址弄反了它们照样全绿**。
    """

    def test_激活打到_activate(self):
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).activate("C", {}, [], "1.0")

        self.assertEqual(抓.req.full_url, "https://x/api/activate")

    def test_校验打到_check(self):
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).check("C", "M", {}, [], "1.0", "open")

        self.assertEqual(抓.req.full_url, "https://x/api/check")

    def test_校验必须带上_machine_id(self):
        """不带的话服务端一律判 kicked——而那句话会把使用者引去找卖家。"""
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).check("C", "M1", {}, [], "1.0", "heartbeat")

        self.assertEqual(抓.正文["machine_id"], "M1")
        self.assertEqual(抓.正文["purpose"], "heartbeat")

    def test_地址末尾多一条斜杠也不会拼成两条(self):
        """配置里手写地址时最容易多一个 `/`，而 `//api/activate` 是 404
        ——表现与「服务器挂了」一模一样（都返回 None，都走断网宽限）。"""
        抓 = _记下请求()

        LicenseClient("https://x/", opener=抓).activate("C", {}, [], "1.0")

        self.assertEqual(抓.req.full_url, "https://x/api/activate")

    def test_必须是_POST(self):
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).activate("C", {}, [], "1.0")

        self.assertEqual(抓.req.get_method(), "POST")


class 超时Tests(unittest.TestCase):
    """**超时是这个模块唯一挡得住「服务器不回话」的东西。**

    `urlopen` 不传 `timeout` 就是无限等；心跳线程卡在那儿的表现与
    `run_once` 那条教训一模一样——什么都不再发生，而且看不出来。
    """

    def test_默认超时被传下去(self):
        抓 = _记下请求()

        LicenseClient("https://x", opener=抓).activate("C", {}, [], "1.0")

        self.assertEqual(抓.timeout, DEFAULT_TIMEOUT)

    def test_传进来的超时也被用上(self):
        抓 = _记下请求()

        LicenseClient("https://x", timeout=1.5, opener=抓).check("C", "M", {}, [], "1.0", "open")

        self.assertEqual(抓.timeout, 1.5)


class 绝不抛Tests(unittest.TestCase):
    """每一种失败都要返回 `None`，一种都不能漏——漏掉的那种会让线程静默消失。"""

    def test_连不上返回_None(self):
        c = LicenseClient("https://x", opener=_会抛(urllib.error.URLError("no route")))

        self.assertIsNone(c.activate("C", {}, [], "1.0"))

    def test_超时返回_None(self):
        c = LicenseClient("https://x", opener=_会抛(TimeoutError()))

        self.assertIsNone(c.activate("C", {}, [], "1.0"))

    def test_服务端_500_返回_None(self):
        """5xx 是服务器出故障，与「服务器说你不行」不同，应当走断网宽限。"""
        c = LicenseClient("https://x", opener=_会抛(
            urllib.error.HTTPError("u", 500, "boom", {}, None)
        ))

        self.assertIsNone(c.activate("C", {}, [], "1.0"))

    def test_返回的不是_json_返回_None(self):
        def opener(req, timeout=None):
            return io.BytesIO("<html>运营商劫持页面</html>".encode("utf-8"))

        self.assertIsNone(LicenseClient("https://x", opener=opener).activate("C", {}, [], "1.0"))

    def test_返回的_json_不是对象_返回_None(self):
        c = LicenseClient("https://x", opener=_会返回([1, 2, 3]))

        self.assertIsNone(c.activate("C", {}, [], "1.0"))

    def test_响应不是合法_utf8_也返回_None(self):
        """劫持页面、网关的 GBK 错误页——`decode` 会抛 `UnicodeDecodeError`，
        它既不是 `URLError` 也不是 `JSONDecodeError`。"""
        def opener(req, timeout=None):
            return io.BytesIO(b"\xff\xfe\x00\x01")

        self.assertIsNone(LicenseClient("https://x", opener=opener).activate("C", {}, [], "1.0"))

    def test_读到一半断了也返回_None(self):
        """`urlopen` 回来了不等于读得完——半路断线抛在 `read()` 上。"""
        class _读一半就断(io.BytesIO):
            def read(self, *a):
                raise ConnectionResetError("对方重置了连接")

        self.assertIsNone(
            LicenseClient("https://x", opener=lambda req, timeout=None: _读一半就断())
            .activate("C", {}, [], "1.0")
        )

    def test_任何未预料的异常也返回_None(self):
        c = LicenseClient("https://x", opener=_会抛(RuntimeError("谁知道呢")))

        self.assertIsNone(c.activate("C", {}, [], "1.0"))

    def test_check_也一样绝不抛(self):
        """两个方法各写各的话，只加固一个是很自然的疏漏——而心跳走的是
        `check`，正是最需要它的那一条。"""
        c = LicenseClient("https://x", opener=_会抛(RuntimeError("谁知道呢")))

        self.assertIsNone(c.check("C", "M", {}, [], "1.0", "heartbeat"))


class 联网禁令Tests(unittest.TestCase):
    """**`wechat_helper/` 下只有 `license/` 能 import 网络栈。**

    防的是日后有人图省事把联网调用塞进业务模块——那会让「没网就跑不了测试」
    悄悄成立，而那一天没有任何代码改动能解释它。这与项目里「`ui/` 不许自己扫
    素材目录」是同一类扫源码的禁令。
    """

    def test_只有_license_子包_import_了网络栈(self):
        import re
        from pathlib import Path

        根 = Path(__file__).resolve().parents[1] / "wechat_helper"
        犯规 = []
        for p in 根.rglob("*.py"):
            if "license" in p.relative_to(根).parts or "__pycache__" in p.parts:
                continue
            源 = p.read_text(encoding="utf-8")
            if re.search(r"^\s*(import|from)\s+(urllib|socket|http\.client|requests)\b",
                         源, re.MULTILINE):
                犯规.append(str(p.relative_to(根)))

        self.assertEqual(犯规, [], msg=f"这些模块不该联网：{犯规}")

    def test_这条禁令自己扫得到东西(self):
        """**扫源码的测试最容易变成一句空话。**

        路径过滤写错一个字（比如把整个 `wechat_helper` 都跳过了），它就永远
        是空列表、永远绿。所以先确认它确实扫了一批文件，并且**确实认得出**
        一个 import 网络栈的文件。
        """
        import re
        from pathlib import Path

        根 = Path(__file__).resolve().parents[1] / "wechat_helper"
        扫到 = [p for p in 根.rglob("*.py")
                if "license" not in p.relative_to(根).parts and "__pycache__" not in p.parts]
        self.assertGreater(len(扫到), 20, "过滤写错了，压根没扫到几个文件")

        模式 = re.compile(r"^\s*(import|from)\s+(urllib|socket|http\.client|requests)\b",
                          re.MULTILINE)
        self.assertTrue(模式.search("import socket\n"), "这条正则认不出 import socket")
        self.assertTrue(模式.search("from urllib.request import urlopen\n"))
        self.assertIsNone(模式.search("# import socket 只是注释\n"))


if __name__ == "__main__":
    unittest.main()
