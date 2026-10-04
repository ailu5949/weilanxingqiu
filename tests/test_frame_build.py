# -*- coding: utf-8 -*-
"""打「9:16 版」包（使用者 2026-10-04：标准版和 9:16 版各打一个，直接发人）。

与试用包同一套做法：环境变量选规格，spec 只负责调用这里的纯函数。两个包**代码完全
一样**，差别只在出厂配置里「画面规格」的默认值与文件夹名——用户拿错了包，在界面上
「基本」页切一下就行。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from tools import frame_build as fb
from wechat_helper.frame_profile import PROFILE_916, PROFILE_MINI

_ROOT = Path(__file__).resolve().parents[1]


class 环境变量Tests(unittest.TestCase):
    def test_没设就是标准版(self):
        self.assertIsNone(fb.profile_from_env({}))
        self.assertIsNone(fb.profile_from_env({"FRAME_PROFILE": ""}))

    def test_九比十六(self):
        self.assertEqual(PROFILE_916, fb.profile_from_env({"FRAME_PROFILE": "916"}))

    def test_写错当场报错_不许静默打成标准版(self):
        with self.assertRaises(ValueError) as 捕获:
            fb.profile_from_env({"FRAME_PROFILE": "16:9"})
        self.assertIn("916", str(捕获.exception))


class 目录名Tests(unittest.TestCase):
    def test_标准版名字不变(self):
        self.assertEqual("蔚蓝助手-2.0.1", fb.dist_suffix("蔚蓝助手-2.0.1", None))

    def test_九比十六版带后缀(self):
        self.assertEqual("蔚蓝助手-2.0.1-9比16", fb.dist_suffix("蔚蓝助手-2.0.1", PROFILE_916))

    def test_能和试用天数叠在一起(self):
        self.assertEqual("蔚蓝助手-2.0.1-试用3日-9比16", fb.dist_suffix("蔚蓝助手-2.0.1-试用3日", PROFILE_916))


class 出厂配置Tests(unittest.TestCase):
    def test_写上画面规格_其余原样(self):
        原 = json.dumps({"说明": ["别动我"], "演练模式": False}, ensure_ascii=False)
        改 = json.loads(fb.patch_user_settings(原, PROFILE_916))
        self.assertEqual(PROFILE_916, 改["画面规格"])
        self.assertEqual(["别动我"], 改["说明"])
        self.assertIs(False, 改["演练模式"])

    def test_改出来的仍是程序认的配置(self):
        """拿仓库里那份真配置改，再用真解析器读一遍。"""
        import shutil
        import tempfile

        from wechat_helper.config import load_runtime_config

        with tempfile.TemporaryDirectory() as tmp:
            目录 = fb.build_factory_config(_ROOT / "config", Path(tmp) / "出厂", PROFILE_916)
            config = load_runtime_config(user_path=目录 / "用户设置.json", preset_root=目录 / "方案")
            self.assertEqual(PROFILE_916, config.frame_profile)
            self.assertTrue((目录 / "方案").is_dir())
            self.assertTrue((目录 / "runtime.json").is_file())

    def test_仓库那份不被改动(self):
        import tempfile

        原 = (_ROOT / "config" / "用户设置.json").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fb.build_factory_config(_ROOT / "config", Path(tmp) / "出厂", PROFILE_916)
        self.assertEqual(原, (_ROOT / "config" / "用户设置.json").read_bytes())


class 接线Tests(unittest.TestCase):
    """函数写好了 spec 没调，打出来的「9:16 版」就是个标准版，而测试照样全绿。"""

    def setUp(self):
        self.spec = (_ROOT / "打包" / "助手.spec").read_text(encoding="utf-8")

    def test_spec_调了这三件事(self):
        for 名 in ("profile_from_env", "dist_suffix", "build_factory_config"):
            with self.subTest(名=名):
                self.assertIn(名, self.spec)

    def test_出厂配置那一项走改过的目录(self):
        self.assertIn("出厂配置目录", self.spec)
        self.assertIn('(str(出厂配置目录), "config出厂")', self.spec)
