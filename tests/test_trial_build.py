# -*- coding: utf-8 -*-
"""打两个试用包（7 日 / 30 日）：天数按包注入，不靠手改常量。

## 为什么不手改 `expiry.TRIAL_DAYS` 再打包

那正是本项目已经踩过的坑：PyInstaller 会缓存分析结果，**改了源码里的常量不
`--clean` 就会打出一个内容是旧值的包**。2026-08-24 为了做「过期演示包」把
`EXPIRES_ON` 临时改到过去，改回真日期后重打，打出来的正式包**仍然是过期的**
——`--version` 直接回「软件更新中…」，而源码怎么看都没问题。

两个包轮流改同一个数，必然重演这件事。所以天数由**环境变量**给，spec 据此生成
一个 PyInstaller 运行时钩子（`runtime_hooks`），钩子在程序起来之前设好
`expiry.TRIAL_DAYS`。一次构建一个值，源码一个字都不用动。

## 这些判定为什么抽成纯函数

spec 是给 PyInstaller 执行的脚本，跑一遍要好几分钟、还有 `raise SystemExit`
和一堆路径读取，测不动。所以「天数怎么来、目录名叫什么、钩子写什么」三件事都
做成纯函数放在 `tools/`，spec 只负责调用——与 `app.window_report`（纯函数，
Win32 那几句留在调用方）同一路数。

另有一条**接线**测试扫 spec 源码：函数写好了而 spec 没调，后果是打出来的包
没有试用期，而这边测试照样全绿。这与「有效期那道闸接在 spec 指定的入口上」
是同一类，那一条的注释里已经写着「别等下一个地方再踩一遍」。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from tools.trial_build import dist_name, hook_source, trial_days_from_env

_SPEC = Path(__file__).resolve().parents[1] / "打包" / "助手.spec"
_ENV_NAME = "TRIAL_DAYS"


class 天数从环境变量来Tests(unittest.TestCase):
    def test_没设就是不带试用期(self) -> None:
        """出厂那个包的行为必须与从前一字不差。"""
        self.assertIsNone(trial_days_from_env({}))

    def test_设了七天(self) -> None:
        self.assertEqual(7, trial_days_from_env({_ENV_NAME: "7"}))

    def test_设了三十天(self) -> None:
        self.assertEqual(30, trial_days_from_env({_ENV_NAME: "30"}))

    def test_空串当作没设(self) -> None:
        """`set TRIAL_DAYS=` 之后那个变量是空串而不是不存在。"""
        self.assertIsNone(trial_days_from_env({_ENV_NAME: ""}))
        self.assertIsNone(trial_days_from_env({_ENV_NAME: "   "}))

    def test_零当作没设(self) -> None:
        self.assertIsNone(trial_days_from_env({_ENV_NAME: "0"}))

    def test_不是数字就当场报错_不要静默按没设处理(self) -> None:
        """**打错一个字的后果是打出一个没有试用期的包**，而那件事没有任何提示。

        与项目里「配置写错当场报错，不要半吊子取默认」同一条：静默退化成「不带
        试用期」正好是最坏的方向。
        """
        for 坏 in ("七", "7天", "-1", "3.5"):
            with self.subTest(值=坏):
                with self.assertRaises(ValueError):
                    trial_days_from_env({_ENV_NAME: 坏})


class 目录名Tests(unittest.TestCase):
    """发出去的是一整个文件夹，名字必须自己说清是哪一个包。"""

    def test_不带试用期时与从前一字不差(self) -> None:
        self.assertEqual("蔚蓝助手-1.4.2", dist_name("蔚蓝助手", "1.4.2", None))

    def test_七日包(self) -> None:
        self.assertEqual("蔚蓝助手-1.4.2-试用7日", dist_name("蔚蓝助手", "1.4.2", 7))

    def test_三十日包(self) -> None:
        self.assertEqual("蔚蓝助手-1.4.2-试用30日", dist_name("蔚蓝助手", "1.4.2", 30))

    def test_两个包的名字不一样(self) -> None:
        """名字一样的话，谁也说不清正在跑的是哪个，覆盖解压还会把两版混在一起。"""
        self.assertNotEqual(
            dist_name("蔚蓝助手", "1.4.2", 7), dist_name("蔚蓝助手", "1.4.2", 30)
        )


class 运行时钩子Tests(unittest.TestCase):
    def test_钩子设的是expiry那个常量(self) -> None:
        源码 = hook_source(7)

        self.assertIn("wechat_helper.expiry", 源码)
        self.assertIn("TRIAL_DAYS", 源码)
        self.assertIn("7", 源码)

    def test_钩子是能跑的python并且真的设上了(self) -> None:
        """光看字符串不算数——真执行一遍，看那个常量有没有被改掉。"""
        from wechat_helper import expiry

        原值 = expiry.TRIAL_DAYS
        self.addCleanup(setattr, expiry, "TRIAL_DAYS", 原值)

        exec(compile(hook_source(30), "<试用期钩子>", "exec"), {})

        self.assertEqual(30, expiry.TRIAL_DAYS)


class 接线Tests(unittest.TestCase):
    """**函数写好了而 spec 没调，等于没做。**

    漏接的后果是打出来的包**没有试用期**，而这边所有用例照样全绿——与
    `tests/test_expiry.py::打包脚本Tests`（spec 的入口必须是接了闸的那个脚本）
    是同一类，那里栽过一次就够了。
    """

    def setUp(self) -> None:
        self.source = _SPEC.read_text(encoding="utf-8")

    def test_spec_从这个模块取三件事(self) -> None:
        self.assertIn("from tools.trial_build import", self.source)
        for 名 in ("trial_days_from_env", "dist_name", "hook_source"):
            with self.subTest(函数=名):
                self.assertIn(名, self.source)

    def test_spec_把钩子接进runtime_hooks(self) -> None:
        """`runtime_hooks=[]` 写死的话，钩子生成了也不会被装进包里。"""
        self.assertNotIn("runtime_hooks=[]", self.source)
        self.assertIn("runtime_hooks=", self.source)

    def test_spec_的目录名走dist_name(self) -> None:
        """名字里不许再出现手拼的 f-string——那样试用后缀就会漏在某一处。

        外面可以再包一层（`dist_suffix` 加「-9比16」，`tools/frame_build.py`），
        但 `name=` 那一行里必须经过 `dist_name(`。"""
        # 两处 `name=`：EXE 那一处是固定的 exe 名，COLLECT 那一处才是文件夹名。
        名字行 = [行 for 行 in self.source.splitlines()
                 if 行.strip().startswith("name=") and "APP_NAME," not in 行.split("name=")[1][:9]]
        self.assertEqual(1, len(名字行), 名字行)
        self.assertIn("dist_name(APP_NAME, __version__, TRIAL_DAYS)", 名字行[0])


if __name__ == "__main__":
    unittest.main()
