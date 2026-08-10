# -*- coding: utf-8 -*-
"""打包版首次启动：把出厂配置铺到 exe 旁边。

朋友解压双击时 exe 旁边还没有 `config/`，而程序启动第一件事就是读它——不铺的话
直接报「配置文件不存在」，那是个没人看得懂的开局。

**这是整个打包改动里唯一会写用户配置的代码，所以判据只有一条：`config/` 不存在
才铺。** 存在就一个字都不碰——不覆盖、不合并、不补齐缺项。理由是这份配置里有
使用者亲手调的打法与「说明」注释块，而「帮你补一下」这种好意一旦判断错，损失
是不可逆的，且当事人多半不会立刻发现。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from wechat_helper import first_run


class 冻结后首次启动Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.exe_dir = self.root / "app"
        self.exe_dir.mkdir()
        self.factory = self.root / "包内" / "config出厂"
        (self.factory / "方案" / "队长").mkdir(parents=True)
        (self.factory / "用户设置.json").write_text("{}", encoding="utf-8")
        (self.factory / "方案" / "队长" / "默认方案.json").write_text("{}", encoding="utf-8")
        self.addCleanup(self._tmp.cleanup)

    def _frozen(self):
        return mock.patch.multiple(
            sys, frozen=True, executable=str(self.exe_dir / "助手.exe"), create=True
        )

    def test_没有配置时整份铺出来(self):
        with self._frozen():
            铺了 = first_run.ensure_user_config(factory_root=self.factory)

        self.assertTrue(铺了)
        self.assertTrue((self.exe_dir / "config" / "用户设置.json").is_file())
        self.assertTrue(
            (self.exe_dir / "config" / "方案" / "队长" / "默认方案.json").is_file()
        )

    def test_已有配置时一个字都不碰(self):
        """**这一条最重要**：使用者亲手调的打法与「说明」注释块不可再生。"""
        existing = self.exe_dir / "config"
        existing.mkdir()
        (existing / "用户设置.json").write_text("我改过的", encoding="utf-8")

        with self._frozen():
            铺了 = first_run.ensure_user_config(factory_root=self.factory)

        self.assertFalse(铺了)
        self.assertEqual(
            (existing / "用户设置.json").read_text(encoding="utf-8"), "我改过的"
        )

    def test_不补齐缺的文件(self):
        """只缺了某一份方案时也不许「顺手补一下」——判据只有「整个目录在不在」。

        补的那一下看着是好意，可它把「使用者删掉了这份方案」与「文件丢了」当成
        同一件事，而前者是明确的意愿。
        """
        existing = self.exe_dir / "config"
        existing.mkdir()
        (existing / "用户设置.json").write_text("我改过的", encoding="utf-8")

        with self._frozen():
            first_run.ensure_user_config(factory_root=self.factory)

        self.assertFalse((existing / "方案").exists())


class 源码模式什么都不做Tests(unittest.TestCase):
    def test_不冻结就直接返回(self):
        """源码运行时 `config/` 本来就在仓库里，铺过去只会覆盖使用者的配置。"""
        with TemporaryDirectory() as tmp:
            铺了 = first_run.ensure_user_config(factory_root=Path(tmp))

        self.assertFalse(铺了)


if __name__ == "__main__":
    unittest.main()
