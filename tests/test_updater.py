# -*- coding: utf-8 -*-
"""版本检查与一键更新：验签、下载校验、待安装、备份、解压、替换脚本。

真正的「替换文件、重新打开」发生在本进程退出之后，单测碰不到——这里验的是它之前的
每一步，以及生成出来的脚本里该有的那几句。
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from license_protocol.canonical import payload_bytes
from wechat_helper import updater
from wechat_helper.updater import ReleaseInfo, UpdateError


def _包(version="2.11.0", extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        top = f"蔚蓝助手-{version}/"
        z.writestr(top + "蔚蓝助手.exe", b"EXE-" + version.encode())
        z.writestr(top + "_internal/lib.dll", b"DLL")
        z.writestr(top + "config/regions.json", '{"新":1}'.encode())
        z.writestr(top + "config/用户设置.json", '{"出厂":1}'.encode())
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


class _响应:
    def __init__(self, data: bytes):
        self._b = io.BytesIO(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _信息(data: bytes, version="2.11.0", url="https://f.example/x.zip") -> ReleaseInfo:
    return ReleaseInfo(version, url, hashlib.sha256(data).hexdigest(), len(data), "说明")


class 版本比较Tests(unittest.TestCase):
    def test_按数字比(self):
        self.assertTrue(updater.is_newer("2.10.8", "2.9.9"))
        self.assertFalse(updater.is_newer("2.10.8", "2.10.8"))
        self.assertFalse(updater.is_newer("2.10.7", "2.10.8"))
        self.assertFalse(updater.is_newer("乱写", "2.10.8"))


class 检查Tests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()

    def _回复(self, **改):
        payload = {"protocol": 1, "version": "2.11.0", "url": "https://f.example/x.zip",
                   "sha256": "a" * 64, "size": 10, "notes": "n", **改}
        sig = base64.b64encode(self.key.sign(payload_bytes(payload))).decode()
        return {"ok": True, "payload": payload, "sig": sig}

    class _客户端:
        def __init__(self, reply):
            self.reply = reply

        def latest(self):
            return self.reply

    def _查(self, reply, current="2.10.8"):
        return updater.fetch_latest(self._客户端(reply), current, public_key=self.key.public_key())

    def test_有新版本且验签通过(self):
        self.assertEqual("2.11.0", self._查(self._回复()).version)

    def test_已经是最新就是None(self):
        self.assertIsNone(self._查(self._回复(), current="2.11.0"))

    def test_签名被改过就是None(self):
        r = self._回复()
        r["payload"]["url"] = "https://evil.example/x.zip"
        self.assertIsNone(self._查(r))

    def test_联不上或没登记都是None(self):
        self.assertIsNone(self._查(None))
        self.assertIsNone(self._查({"ok": False, "error": "no_release"}))

    def test_链接不是https或校验值畸形就是None(self):
        self.assertIsNone(self._查(self._回复(url="http://f.example/x.zip")))
        self.assertIsNone(self._查(self._回复(sha256="zz")))


class 下载Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_下载校验通过并写待安装记录(self):
        data = _包()
        done = []
        path = updater.download(
            _信息(data), self.root, opener=lambda url, timeout: _响应(data),
            progress=lambda d, t: done.append((d, t)),
        )
        self.assertEqual(data, path.read_bytes())
        self.assertEqual((len(data), len(data)), done[-1])
        self.assertIsNotNone(updater.pending_update(self.root, "2.10.8"))
        self.assertFalse(list((self.root / "更新").glob("*.part")))

    def test_校验不对就删掉且不写记录(self):
        data = _包()
        info = ReleaseInfo("2.11.0", "https://f.example/x.zip", "0" * 64, len(data))
        with self.assertRaises(UpdateError):
            updater.download(info, self.root, opener=lambda u, timeout: _响应(data))
        self.assertIsNone(updater.pending_update(self.root, "2.10.8"))
        self.assertEqual([], list((self.root / "更新").glob("update-*")))

    def test_大小不符或超出都拒绝(self):
        data = _包()
        for 声称 in (len(data) - 1, len(data) + 5):
            with self.subTest(声称=声称), self.assertRaises(UpdateError):
                updater.download(
                    ReleaseInfo("2.11.0", "https://f.example/x.zip", hashlib.sha256(data).hexdigest(), 声称),
                    self.root, opener=lambda u, timeout: _响应(data),
                )

    def test_http链接拒绝(self):
        with self.assertRaises(UpdateError):
            updater.download(_信息(b"x", url="http://f.example/x.zip"), self.root)

    def test_下载的包没有比当前新就清掉(self):
        data = _包()
        updater.download(_信息(data), self.root, opener=lambda u, timeout: _响应(data))
        self.assertIsNone(updater.pending_update(self.root, "2.11.0"))
        self.assertEqual([], list((self.root / "更新").glob("update-*")))

    def test_包被改动后待安装失效(self):
        data = _包()
        path = updater.download(_信息(data), self.root, opener=lambda u, timeout: _响应(data))
        path.write_bytes(data[:-1] + b"X")
        self.assertIsNone(updater.pending_update(self.root, "2.10.8"))


class 应用Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.root / "config" / "方案" / "队长").mkdir(parents=True)
        (self.root / "config" / "用户设置.json").write_text('{"我的":1}', encoding="utf-8")
        (self.root / "config" / "授权.json").write_text('{"卡":1}', encoding="utf-8")

    def _待装(self, data=None):
        data = data or _包()
        updater.download(_信息(data), self.root, opener=lambda u, timeout: _响应(data))
        return updater.pending_update(self.root, "2.10.8")

    def test_备份进带日期的文件夹且内容齐全(self):
        目录 = updater.backup_config(self.root, "2.10.8", dt.datetime(2026, 10, 10, 8, 30, 5))
        self.assertEqual(self.root / "配置备份" / "20261010-083005_自2.10.8" / "config", 目录)
        self.assertEqual('{"我的":1}', (目录 / "用户设置.json").read_text(encoding="utf-8"))
        self.assertTrue((目录 / "授权.json").exists())

    def test_准备更新_备份加暂存加脚本_且不碰现有配置(self):
        script = updater.prepare_apply(self.root, self._待装(), "2.10.8", pid=4321)
        暂存 = self.root / "更新" / "暂存"
        self.assertEqual(b"EXE-2.11.0", (暂存 / "蔚蓝助手.exe").read_bytes())  # 去掉了最外层目录
        self.assertTrue((暂存 / "_internal" / "lib.dll").exists())
        self.assertEqual('{"我的":1}', (self.root / "config" / "用户设置.json").read_text(encoding="utf-8"))
        self.assertEqual(1, len(list((self.root / "配置备份").iterdir())))
        文本 = script.read_text(encoding="utf-8")
        self.assertIn('PID eq 4321', 文本)
        self.assertIn("robocopy", 文本)
        self.assertIn('robocopy "更新\暂存\config" "config"', 文本)
        self.assertIn('start "" "蔚蓝助手.exe"', 文本)

    def test_暂存里的配置是新版为底_旧值填回(self):
        """使用者 2026-10-10：不能只留旧配置，新版加的参数要补上；但他调过的值不能丢。"""
        (self.root / "config" / "用户设置.json").write_text(
            json.dumps({"说明": ["旧说明"], "演练模式": False, "我自己的": 1}, ensure_ascii=False), encoding="utf-8")
        新 = _包(extra={"蔚蓝助手-2.11.0/config/用户设置.json": json.dumps(
            {"说明": ["新说明"], "演练模式": True, "新参数": 5}, ensure_ascii=False).encode()})
        # 同名条目：后写的那个覆盖——zip 里有两个同名会取到后一个，这里直接换掉默认的
        updater.prepare_apply(self.root, self._待装(新), "2.10.8", pid=1)
        合并 = json.loads((self.root / "更新" / "暂存" / "config" / "用户设置.json").read_text(encoding="utf-8"))
        self.assertEqual(False, 合并["演练模式"])      # 旧值保留
        self.assertEqual(5, 合并["新参数"])            # 新参数补上
        self.assertEqual(1, 合并["我自己的"])          # 旧版独有的留着
        self.assertEqual(["新说明"], 合并["说明"])      # 说明用新版的
        # 授权等暂存里没有的文件不会进暂存，所以也不会被覆盖
        self.assertFalse((self.root / "更新" / "暂存" / "config" / "授权.json").exists())
        # 现有配置在备份之外、更新之前一个字没动
        self.assertEqual({"说明": ["旧说明"], "演练模式": False, "我自己的": 1},
                         json.loads((self.root / "config" / "用户设置.json").read_text(encoding="utf-8")))

    def test_合并失败不挡更新_只更新程序数据(self):
        from unittest import mock

        with mock.patch("wechat_helper.config_merge.merge_config_dir", side_effect=RuntimeError("炸了")):
            updater.prepare_apply(self.root, self._待装(), "2.10.8", pid=1)
        暂存配置 = self.root / "更新" / "暂存" / "config"
        self.assertEqual(["regions.json"], sorted(p.name for p in 暂存配置.iterdir()))

    def test_越界路径的包拒绝(self):
        坏 = _包(extra={"蔚蓝助手-2.11.0/../../evil.txt": b"x"})
        with self.assertRaises(UpdateError):
            updater.prepare_apply(self.root, self._待装(坏), "2.10.8", pid=1)
        self.assertFalse((self.root.parent / "evil.txt").exists())

    def test_包里没有程序文件拒绝(self):
        空 = io.BytesIO()
        with zipfile.ZipFile(空, "w") as z:
            z.writestr("蔚蓝助手-2.11.0/readme.txt", b"x")
        with self.assertRaises(UpdateError):
            updater.prepare_apply(self.root, self._待装(空.getvalue()), "2.10.8", pid=1)

    def test_程序改名那一版_新exe文件名不同就删旧的并启动新的(self):
        新包 = io.BytesIO()
        with zipfile.ZipFile(新包, "w") as z:
            顶 = "猫头鹰-蔚蓝助手-2.11.0/"
            z.writestr(顶 + "猫头鹰-蔚蓝助手.exe", b"EXE")
            z.writestr(顶 + "_internal/lib.dll", b"DLL")
        script = updater.prepare_apply(self.root, self._待装(新包.getvalue()), "2.10.8", pid=1)
        文本 = script.read_text(encoding="utf-8")
        self.assertIn('"猫头鹰-蔚蓝助手.exe"', 文本)
        self.assertIn('start "" "猫头鹰-蔚蓝助手.exe"', 文本)
        self.assertIn(f'del /q "{updater.current_exe_name()}"', 文本)

    def test_exe文件名没变就不删旧的(self):
        script = updater.prepare_apply(self.root, self._待装(), "2.10.8", pid=1)
        self.assertNotIn("del /q \"蔚蓝助手.exe\"", script.read_text(encoding="utf-8"))

    def test_启动时选否就跳过_且之后不再问_按钮仍可用(self):
        from unittest import mock

        self._待装()
        问过 = []
        with mock.patch.object(updater, "launch") as 启动:
            self.assertFalse(updater.apply_pending_on_start(
                self.root, "2.10.8", confirm=lambda p: 问过.append(p["version"]) or False))
            self.assertFalse(updater.apply_pending_on_start(
                self.root, "2.10.8", confirm=lambda p: 问过.append(p["version"]) or True))
        self.assertEqual(["2.11.0"], 问过)          # 第二次启动没有再问
        启动.assert_not_called()
        pending = updater.pending_update(self.root, "2.10.8")
        self.assertIsNotNone(pending)               # 包还在，界面按钮仍可用它
        self.assertTrue(pending["skip_prompt"])

    def test_启动时选是就更新并退出(self):
        from unittest import mock

        self._待装()
        with mock.patch.object(updater, "launch") as 启动:
            self.assertTrue(updater.apply_pending_on_start(self.root, "2.10.8", confirm=lambda p: True))
        启动.assert_called_once()

    def test_重新下载会清掉跳过标记(self):
        self._待装()
        updater._mark_skip(self.root)
        data = _包()
        updater.download(_信息(data), self.root, opener=lambda u, timeout: _响应(data))
        self.assertNotIn("skip_prompt", updater.pending_update(self.root, "2.10.8"))

    def test_没有待安装时启动不退出(self):
        self.assertFalse(updater.apply_pending_on_start(self.root, "2.10.8"))

    def test_应用失败时清残留且照常启动(self):
        待 = self._待装()
        (self.root / "更新" / 待["zip"]).write_bytes(b"not a zip")  # 破坏它（校验会先挡住）
        self.assertFalse(updater.apply_pending_on_start(self.root, "2.10.8"))
        self.assertIsNone(updater.pending_update(self.root, "2.10.8"))



class 下载链接编码Tests(unittest.TestCase):
    def test_中文链接编码成百分号_已编码的不重复编码(self):
        from wechat_helper.license.download import quote_url

        self.assertEqual(
            "https://h:9443/download/%E7%8C%AB-2.zip", quote_url("https://h:9443/download/猫-2.zip")
        )
        self.assertEqual(
            "https://h:9443/download/%E7%8C%AB-2.zip", quote_url("https://h:9443/download/%E7%8C%AB-2.zip")
        )
        self.assertEqual("https://h/a/b.zip?x=1&y=2", quote_url("https://h/a/b.zip?x=1&y=2"))


if __name__ == "__main__":
    unittest.main()
