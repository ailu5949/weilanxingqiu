# -*- coding: utf-8 -*-
"""界面主题：两套配色与一份 QSS 模板。

这里守两条性质：

一、**两套配色的键必须完全一致**。QSS 模板是用 `str.format(**palette)` 套的，
   深色那份少一个键就会抛 KeyError——而它只在使用者切到深色时才发作，表现是
   「点了切换深色，窗口崩了」。浅色下测得再多也碰不到。

二、**主题模块不能拉起 Qt**。控制台入口与全套测试都不该依赖 PySide6，没装它的
   机器也要能跑通。这条靠 `wechat_helper/ui/__init__.py` 保持为空来保证，而
   「保持为空」需要有东西盯着，否则某天有人往里加一行 import 就破了。
"""
from __future__ import annotations

import re
import subprocess
import sys
import unittest

from wechat_helper.ui.theme import (
    DEFAULT_THEME,
    PALETTES,
    build_qss,
    other_theme,
)


class PaletteTests(unittest.TestCase):
    def test_both_palettes_have_exactly_the_same_keys(self):
        """少一个键会在切换主题时抛 KeyError，而浅色下永远测不到。"""
        light = set(PALETTES["light"])
        dark = set(PALETTES["dark"])

        self.assertEqual(
            light,
            dark,
            f"浅色多出：{sorted(light - dark)}；深色多出：{sorted(dark - light)}",
        )

    def test_every_colour_is_a_hex_literal(self):
        for theme, palette in PALETTES.items():
            for name, value in palette.items():
                with self.subTest(theme=theme, name=name):
                    self.assertRegex(value, r"^#[0-9a-fA-F]{6}$")

    def test_default_theme_exists(self):
        self.assertIn(DEFAULT_THEME, PALETTES)

    def test_other_theme_flips_both_ways(self):
        self.assertEqual(other_theme("light"), "dark")
        self.assertEqual(other_theme("dark"), "light")


class BuildQssTests(unittest.TestCase):
    def test_builds_for_every_palette(self):
        """两套都要能套出来——这条就是在替使用者提前踩一次深色。"""
        for theme in PALETTES:
            with self.subTest(theme=theme):
                self.assertIn("QWidget", build_qss(PALETTES[theme]))

    def test_no_placeholder_survives_as_a_literal(self):
        """把 `{accent}` 误写成 `{{accent}}` 会留下字面量 `{accent}`。

        这种笔误不会报错：`str.format` 把双花括号当转义，套出来的 QSS 里就多了一段
        `border: 1px solid {accent}`，Qt 认不出便**静默忽略整条规则**——表现是
        「某个控件的样式莫名不生效」，而 QSS 没有任何报错机制可查。

        （缺键那种笔误不需要测：`format` 会直接抛 KeyError，
        `test_builds_for_every_palette` 已经覆盖。）
        """
        leftover = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")

        for theme in PALETTES:
            with self.subTest(theme=theme):
                found = leftover.findall(build_qss(PALETTES[theme]))
                self.assertEqual(found, [], f"这些占位符没被替换：{found}")

    def test_substitutes_the_actual_colours(self):
        qss = build_qss(PALETTES["dark"])

        self.assertIn(PALETTES["dark"]["accent"], qss)

    def test_carries_the_invalid_property_selector(self):
        """输入越界标红靠这条属性选择器；丢了它校验就没有视觉反馈。"""
        self.assertIn('*[invalid="true"]', build_qss(PALETTES["light"]))


class UiPackageStaysQtFreeTests(unittest.TestCase):
    """导入 `wechat_helper.ui.theme` 不许把 Qt 一起拉进来。

    用子进程验，因为同一进程里别的测试可能已经导入过 PySide6，那样断言就失效了。
    """

    def test_importing_theme_does_not_import_pyside6(self):
        code = (
            "import sys;"
            "import wechat_helper.ui.theme;"
            "mods=[m for m in sys.modules if 'PySide6' in m or 'shiboken' in m];"
            "print(mods)"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.strip(), "[]", msg=result.stdout)


if __name__ == "__main__":
    unittest.main()
