# -*- coding: utf-8 -*-
"""好友名字素材的公共库：`好友/` 下有哪些名字图。

**权威是素材本身，不另建清单文件**——与「英雄名来自 `英雄/` 下的模板图、技能名
来自 `技能/提取卡片/` 下的卡片图」同一条：让「能识别的」和「能配置的」自动一致。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from wechat_helper.friend_catalog import (
    available_friends,
    friend_template_path,
    has_template,
)


class 好友素材清单Tests(unittest.TestCase):
    def test_列出目录里的名字(self):
        """只认 .png，按名字排序；别的文件一律忽略。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "少艾.png").write_bytes(b"")
            (root / "半生缘.png").write_bytes(b"")
            (root / "说明.txt").write_bytes(b"")

            self.assertEqual(available_friends(root), ("半生缘", "少艾"))

    def test_目录不存在时是空清单而不是报错(self):
        """没建这个目录 = 没配指定好友，程序照跑。"""
        self.assertEqual(available_friends(Path("根本没有这个目录")), ())

    def test_仓库里那五张图都在(self):
        names = available_friends()

        for name in ("半生缘", "少艾", "呐喊的豌豆", "灭霸", "根号C"):
            self.assertIn(name, names)

    def test_有没有这张图(self):
        self.assertTrue(has_template("少艾"))
        self.assertFalse(has_template("根本没有这个人"))

    def test_空名字不算有图(self):
        """没配指定好友时不该去拼一个 好友/.png 出来。"""
        self.assertFalse(has_template(""))

    def test_路径按名字拼(self):
        self.assertEqual(friend_template_path("少艾").name, "少艾.png")
