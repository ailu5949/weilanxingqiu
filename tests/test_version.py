# -*- coding: utf-8 -*-
"""版本号只能有一份。

## 为什么值得写测试

版本号要出现在四个地方：`--version`、`--check` 抬头、界面标题栏、Windows 文件
属性里的「产品版本」，另加打包出来的文件夹名。分头写死必然漂移，而漂移的表现
恰好最坏——**朋友看到的版本号是对的，程序里跑的却是另一版**，而排查时先看的
正是文件属性。

所以下面这几条钉的都是「别处不许再写一遍」，不是「这个数是多少」：把断言写成
`assertEqual("1.1.0", ...)` 的话，每次发版都要来改一次测试，那种测试挡不住
任何东西，只会让人习惯性地改绿它。
"""
from __future__ import annotations

import io
import re
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from wechat_helper.version import AUTHOR, APP_NAME, __version__, credit_line, version_line

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = _ROOT / "打包" / "助手.spec"


class 版本号Tests(unittest.TestCase):
    def test_是三段数字(self) -> None:
        """打包要把它拆成四元组塞进 Windows 版本资源，非数字会当场炸在构建里。"""
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_一行里同时有名字和版本(self) -> None:
        self.assertIn(APP_NAME, version_line())
        self.assertIn(__version__, version_line())


class 署名Tests(unittest.TestCase):
    """作者名与版本号同一条纪律：**只有一份，别处都从这里取**。

    它要出现在界面标题栏、`--version`、`--check` 抬头，以及 Windows 文件属性里的
    「公司」与「版权」。分头写死的话，改名时漏掉的那一处最可能是文件属性——
    而右键看属性正是朋友确认「这是谁给我的程序」的地方。
    """

    def test_有作者(self) -> None:
        self.assertTrue(AUTHOR.strip(), "作者名不能是空的")

    def test_署名那一行三样都在(self) -> None:
        """名字、版本、作者一行说完。三样分处三行的话，截图问「你用的是哪一版」
        时朋友只会截到其中一行。"""
        self.assertIn(APP_NAME, credit_line())
        self.assertIn(__version__, credit_line())
        self.assertIn(AUTHOR, credit_line())

    def test_版本行本身不带作者(self) -> None:
        """`version_line()` 有别的消费者（日志抬头），保持原样；
        署名是**另加**的一个函数，不是把它改掉。"""
        self.assertNotIn(AUTHOR, version_line())


class 命令行Tests(unittest.TestCase):
    def test_version_只印一行就退出(self) -> None:
        """`--check` 要跑完整套素材检查才印得出版本，而「你用的是哪一版」
        是朋友那边出问题时的第一句话，得有个立刻能答的办法。"""
        from wechat_helper.app import main

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(0, main(["--version"]))

        self.assertEqual(credit_line(), buffer.getvalue().strip())

    def test_报版本之前先切过_utf8(self) -> None:
        """**这条支路不许绕过切 UTF-8 那一句。**

        argparse 自带的版本动作在 `parse_args` 里就 print 并退出，跑在
        `use_utf8_output()` **前面**——实测打包版当时吐的确实是 GBK 字节，
        而 `--check` 是 UTF-8。今天两边都还看得懂（程序名在 GBK 里有），但这
        正是 `--check` 当年那个 `UnicodeEncodeError` 的同一个坑：版本行里哪天
        出现一个 GBK 没有的字，它就会在打印那一刻抛异常，而报错完全指不到
        编码上。断言「调过没有」而不是扫源码——扫源码连这段说明自己都会撞上。
        """
        from unittest import mock

        from wechat_helper import app

        with mock.patch.object(app, "use_utf8_output") as 切编码:
            with redirect_stdout(io.StringIO()):
                app.main(["--version"])

        切编码.assert_called_once()


class 打包脚本Tests(unittest.TestCase):
    """spec 里不许再出现第二份版本号或程序名。"""

    def setUp(self) -> None:
        self.source = _SPEC.read_text(encoding="utf-8")

    def test_spec_不写死版本号(self) -> None:
        self.assertNotIn(__version__, self.source, "版本号应当从 wechat_helper.version 取")

    def test_spec_从版本模块取名字和号(self) -> None:
        self.assertIn("from wechat_helper.version import", self.source)

    def test_spec_不写死作者名(self) -> None:
        """与版本号同一条：文件属性里的作者必须从 `wechat_helper.version` 取。"""
        self.assertNotIn(AUTHOR, self.source, "作者名应当从 wechat_helper.version 取")

    def test_spec_把作者写进文件属性(self) -> None:
        """光有常量不算数——版本资源里得真的用上它，否则右键属性里仍是空的。"""
        self.assertIn("CompanyName", self.source)
        self.assertIn("LegalCopyright", self.source)
        self.assertIn("AUTHOR", self.source)

    def test_spec_里没有写死的程序名字面量(self) -> None:
        """`name=` 三处都该用 `APP_NAME`。写死的话改名就会漏掉其中一处，
        而那一处正是文件夹名或 exe 名——最显眼、也最容易将错就错地留着。
        """
        字面量 = [
            line
            for line in self.source.splitlines()
            if f'"{APP_NAME}"' in line or f"'{APP_NAME}'" in line
        ]
        self.assertEqual([], 字面量, "程序名应当用 APP_NAME")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
