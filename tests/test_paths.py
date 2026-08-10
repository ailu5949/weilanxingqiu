# -*- coding: utf-8 -*-
"""「配置与可写数据放哪」——源码运行时必须与今天一字不差。

## 这条测试存在的唯一理由

打包会引入一个新的根目录概念（exe 旁边），而使用者明确要求**打包不能影响现在
的用法**。「看起来一样」不算数，所以直接断言：非冻结时算出来的路径，与改动前
那套 `Path(__file__).resolve().parents[1]` 逐字相同。

## 素材路径为什么不在这里

素材（`英雄/`、`技能/`、`用户游戏截图/`……）走的是**包内**路径，冻结后
`__file__` 指向解包目录、`parents[1]` 正好是那个根，原样就对。只有**要写的
东西**（配置、方案、cache、战斗记录）必须落在 exe 外面——那才是这个模块管的。
把两者混成一个「项目根」是最容易犯的错：素材跟着 exe 走、配置跟着用户走。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from wechat_helper import paths


class 源码运行时一字不差Tests(unittest.TestCase):
    def test_可写根就是项目根(self):
        期望 = Path(paths.__file__).resolve().parents[1]

        self.assertEqual(paths.runtime_root(), 期望)

    def test_三个默认配置路径没变(self):
        from wechat_helper import config

        根 = Path(config.__file__).resolve().parents[1]

        self.assertEqual(config.DEFAULT_RUNTIME_CONFIG_PATH, 根 / "config" / "runtime.json")
        self.assertEqual(config.DEFAULT_USER_CONFIG_PATH, 根 / "config" / "用户设置.json")
        self.assertEqual(config.DEFAULT_REGIONS_CONFIG_PATH, 根 / "config" / "regions.json")

    def test_相对路径不被改写(self):
        """`cache` 这类相对路径在源码模式下保持原样（今天是相对当前工作目录）。

        改成相对项目根**更稳**，但那是行为改变，不该混进打包这件事里。
        """
        self.assertEqual(paths.writable_path("cache"), Path("cache"))
        self.assertEqual(
            paths.writable_path("cache/每日局数.json"), Path("cache/每日局数.json")
        )


class 冻结之后落在exe旁边Tests(unittest.TestCase):
    """PyInstaller 下 `__file__` 指向解包目录——那是临时的，改完就没了。

    表现极难认：朋友在界面上改了配置、点了保存、也没报错，重启之后全部复原。
    """

    def _frozen(self, exe: str):
        return mock.patch.multiple(sys, frozen=True, executable=exe, create=True)

    def test_可写根是exe所在目录(self):
        with self._frozen(r"D:\蔚蓝助手\助手.exe"):
            self.assertEqual(paths.runtime_root(), Path(r"D:\蔚蓝助手"))

    def test_相对路径挂到exe旁边(self):
        """双击 exe 时当前工作目录不确定（可能是桌面，也可能是 System32）。"""
        with self._frozen(r"D:\蔚蓝助手\助手.exe"):
            self.assertEqual(
                paths.writable_path("cache"), Path(r"D:\蔚蓝助手\cache")
            )

    def test_绝对路径原样不动(self):
        """使用者把 cache_dir 配成绝对路径时，那是明确的意愿，不许改写。"""
        with self._frozen(r"D:\蔚蓝助手\助手.exe"):
            self.assertEqual(
                paths.writable_path(r"E:\我的缓存"), Path(r"E:\我的缓存")
            )


if __name__ == "__main__":
    unittest.main()
