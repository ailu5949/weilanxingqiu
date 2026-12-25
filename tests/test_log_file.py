# -*- coding: utf-8 -*-
"""运行日志同时写进文件（使用者 2026-11-30：「要，加上」）。

由来：该合没合的问题排查时，运行日志只在助手窗口里，磁盘上什么都没有。
"""
from __future__ import annotations

import datetime
import logging
import tempfile
import time
import unittest
from pathlib import Path

from wechat_helper import log_file

ROOT = Path(__file__).resolve().parents[1]


def _record(message: str, when: datetime.datetime, level=logging.INFO):
    record = logging.LogRecord("wechat_helper.x", level, __file__, 1, message, (), None)
    record.created = time.mktime(when.timetuple())
    return record


class 写文件Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.logger = logging.getLogger(f"test_log_file.{self.id()}")
        self.logger.propagate = False
        self.logger.setLevel(logging.INFO)
        self.addCleanup(log_file.uninstall, self.logger)

    def _install(self, today=datetime.date(2026, 11, 30)):
        return log_file.install(self.root, logger=self.logger, today=lambda: today)

    def _text(self, name):
        return (self.root / "运行日志" / name).read_text(encoding="utf-8")

    def test_按天写进文件_中文不乱码(self):
        handler = self._install()
        handler.handle(_record("合成决策｜场上 8/9 格", datetime.datetime(2026, 11, 30, 15, 10, 46)))

        text = self._text("2026-11-30.log")
        self.assertIn("2026-11-30 15:10:46", text)
        self.assertIn("INFO 合成决策｜场上 8/9 格", text)

    def test_启动时写一行版本号(self):
        from wechat_helper.version import __version__

        self._install()
        text = "".join(p.read_text(encoding="utf-8")
                       for p in (self.root / "运行日志").glob("*.log"))
        self.assertIn("助手启动", text)
        self.assertIn(__version__, text)

    def test_跨天换文件(self):
        handler = self._install()
        handler.handle(_record("昨天", datetime.datetime(2026, 11, 30, 23, 59, 59)))
        handler.handle(_record("今天", datetime.datetime(2026, 12, 1, 0, 0, 1)))

        self.assertIn("昨天", self._text("2026-11-30.log"))
        self.assertNotIn("今天", self._text("2026-11-30.log"))
        self.assertIn("今天", self._text("2026-12-01.log"))

    def test_只留最近十四天_别的文件不碰(self):
        folder = self.root / "运行日志"
        folder.mkdir()
        today = datetime.date.today()
        old, expired, oldest_kept = (
            f"{today - datetime.timedelta(days=days)}.log" for days in (29, 14, 13))
        for name in (old, expired, oldest_kept, "我的笔记.log"):
            (folder / name).write_text("x", encoding="utf-8")

        self._install(today)

        names = {p.name for p in folder.iterdir()}
        self.assertNotIn(old, names)
        self.assertNotIn(expired, names)
        self.assertIn(oldest_kept, names)
        self.assertIn("我的笔记.log", names)

    def test_装两次只写一份(self):
        first = self._install()
        second = self._install()

        self.assertIs(first, second)
        self.logger.info("只该出现一次")
        text = "".join(p.read_text(encoding="utf-8")
                       for p in (self.root / "运行日志").glob("*.log"))
        self.assertEqual(1, text.count("只该出现一次"))

    def test_写不了也不让程序起不来(self):
        (self.root / "运行日志").write_text("这里被一个同名文件占着", encoding="utf-8")

        self.assertIsNone(self._install())


class 接线Tests(unittest.TestCase):
    def test_两个入口都接上了(self):
        for name in ("wechat_helper/app.py", "wechat_helper/ui/__main__.py"):
            with self.subTest(入口=name):
                self.assertIn("log_file.install(", (ROOT / name).read_text(encoding="utf-8"))

    def test_日志目录不进版本库(self):
        self.assertIn("运行日志/", (ROOT / ".gitignore").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
