# -*- coding: utf-8 -*-
"""试用期：**从首次战斗开始算 N 天**，只管打开时那句提示。

## 与既有那道闸的关系

`expiry.EXPIRES_ON`（含当天）是**绝对**到期日，它不动——那个数有测试
钉死，也是写给使用者的承诺。试用期是**另一道**闸，两者哪个先到算哪个：

- 7 日包：首战当天起第 7 天仍可用，第 8 天起拦；
- 30 日包：第 30 天仍可用，第 31 天起拦；
- 绝对到期日照旧：试用期没用完但过了 `EXPIRES_ON`，一样拦。

「N 日内」按**含首日**算（首战那天是第 1 天），与「有效期至 X 含当天」同一条惯例。

## 为什么计时起点是「首次战斗」而不是首次启动

装好之后可能先摆着不用。按首次启动算，光是打开看一眼界面就开始烧天数；按首次
**战斗**算，计时从真正开始用的那一刻起。

## 这一段一个字都不许进日志（使用者要求）

它只控制**打开软件时那句提示**，运行日志里不留任何痕迹。所以：

- `trial.py` 源码里不许出现 `logging`/`logger`——写记录失败也只能静静咽掉
  （与 `daily_progress` 刻意相反：那个会 `logger.warning`）；
- 记录与判定跑一遍，`assertNoLogs` 必须成立；
- 提示文案沿用 `EXPIRY_MESSAGE`，**不说是哪一道闸拦的、也不说天数**，与既有
  「不提示有效期是哪一天」一字不差。

## 源码模式必须完全不受影响

与 `expiry` 那条同源，而且这里多一条：源码模式**连记录文件都不许写**——否则开发
机上跑一次测试就在仓库里留下一个文件。
"""
from __future__ import annotations

import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from wechat_helper import expiry, trial


class 试用期判定Tests(unittest.TestCase):
    """首战那天起 N 天内可用，之后拦下。"""

    def setUp(self) -> None:
        self.临时 = TemporaryDirectory()
        self.addCleanup(self.临时.cleanup)
        根 = Path(self.临时.name)
        for 目标 in (trial, expiry):
            补丁 = mock.patch.object(目标, "is_frozen", return_value=True)
            补丁.start()
            self.addCleanup(补丁.stop)
        补丁 = mock.patch.object(trial, "runtime_root", return_value=根)
        补丁.start()
        self.addCleanup(补丁.stop)

    def _记下首战(self, 当天: date) -> None:
        trial.mark_first_battle(当天)

    def test_七日包第七天仍可用(self) -> None:
        self._记下首战(date(2026, 9, 1))
        with mock.patch.object(expiry, "TRIAL_DAYS", 7):
            self.assertFalse(expiry.is_expired(date(2026, 9, 7)))

    def test_七日包第八天起拦下(self) -> None:
        self._记下首战(date(2026, 9, 1))
        with mock.patch.object(expiry, "TRIAL_DAYS", 7):
            self.assertTrue(expiry.is_expired(date(2026, 9, 8)))

    def test_三十日包第三十天仍可用(self) -> None:
        self._记下首战(date(2026, 9, 1))
        with mock.patch.object(expiry, "TRIAL_DAYS", 30):
            self.assertFalse(expiry.is_expired(date(2026, 9, 30)))

    def test_三十日包第三十一天起拦下(self) -> None:
        self._记下首战(date(2026, 9, 1))
        with mock.patch.object(expiry, "TRIAL_DAYS", 30):
            self.assertTrue(expiry.is_expired(date(2026, 10, 1)))

    def test_首战当天可用(self) -> None:
        self._记下首战(date(2026, 9, 1))
        with mock.patch.object(expiry, "TRIAL_DAYS", 7):
            self.assertFalse(expiry.is_expired(date(2026, 9, 1)))

    def test_还没打过第一局就不拦(self) -> None:
        """装好还没用，试用期压根还没开始计。

        **日期不能随手取 2030 年**：那种日期会被 `EXPIRES_ON` 那道绝对闸拦下，于是
        这条用例无论绿红都与试用期无关——两道闸混在同一句断言里，它就说不出自己
        想说的那件事。所以试用期单独问 `trial_expired`，再拿一个绝对期**之内**的
        日期验一次 `is_expired`。
        """
        with mock.patch.object(expiry, "TRIAL_DAYS", 7):
            self.assertFalse(expiry.trial_expired(date(2030, 1, 1)))
            self.assertFalse(expiry.is_expired(date(2026, 9, 30)))

    def test_没设试用天数时行为与从前一字不差(self) -> None:
        """出厂那个包（`TRIAL_DAYS is None`）只看绝对到期日。"""
        self._记下首战(date(2020, 1, 1))
        self.assertIsNone(expiry.TRIAL_DAYS, "默认不带试用期")
        self.assertFalse(expiry.is_expired(expiry.EXPIRES_ON))
        self.assertTrue(expiry.is_expired(expiry.EXPIRES_ON + timedelta(days=1)))

    def test_绝对到期日仍然生效(self) -> None:
        """试用期还没用完，但过了 `EXPIRES_ON`——一样拦。哪个先到算哪个。"""
        次日 = expiry.EXPIRES_ON + timedelta(days=1)
        self._记下首战(expiry.EXPIRES_ON - timedelta(days=3))
        with mock.patch.object(expiry, "TRIAL_DAYS", 30):
            self.assertFalse(expiry.trial_expired(次日))
            self.assertTrue(expiry.is_expired(次日))


class 源码模式Tests(unittest.TestCase):
    """源码模式：既不拦，也不留文件。"""

    def setUp(self) -> None:
        self.临时 = TemporaryDirectory()
        self.addCleanup(self.临时.cleanup)
        self.根 = Path(self.临时.name)
        补丁 = mock.patch.object(trial, "runtime_root", return_value=self.根)
        补丁.start()
        self.addCleanup(补丁.stop)

    def test_源码模式不写记录文件(self) -> None:
        """否则开发机上跑一次就在仓库里留下一个文件。"""
        with mock.patch.object(trial, "is_frozen", return_value=False):
            trial.mark_first_battle(date(2026, 9, 1))

        self.assertEqual([], list(self.根.iterdir()))

    def test_源码模式永不拦(self) -> None:
        with mock.patch.object(trial, "is_frozen", return_value=True):
            trial.mark_first_battle(date(2020, 1, 1))
        with mock.patch.object(expiry, "is_frozen", return_value=False):
            with mock.patch.object(expiry, "TRIAL_DAYS", 7):
                self.assertFalse(expiry.is_expired(date(2030, 1, 1)))


class 记录Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.临时 = TemporaryDirectory()
        self.addCleanup(self.临时.cleanup)
        self.根 = Path(self.临时.name)
        for 名 in ("runtime_root",):
            补丁 = mock.patch.object(trial, 名, return_value=self.根)
            补丁.start()
            self.addCleanup(补丁.stop)
        补丁 = mock.patch.object(trial, "is_frozen", return_value=True)
        补丁.start()
        self.addCleanup(补丁.stop)

    def test_只记第一次(self) -> None:
        """第二局、第三局都不许把起点往后推——那样试用期永远用不完。"""
        trial.mark_first_battle(date(2026, 9, 1))
        trial.mark_first_battle(date(2026, 9, 20))

        self.assertEqual(date(2026, 9, 1), trial.first_battle_on())

    def test_没有记录时报None(self) -> None:
        self.assertIsNone(trial.first_battle_on())

    def test_记录坏掉时当作没有记录(self) -> None:
        """坏掉的状态文件不能让程序起不来——与 `daily_progress` 同一条。"""
        trial.record_path().write_text("这不是 JSON", encoding="utf-8")

        self.assertIsNone(trial.first_battle_on())

    def test_写不进去也不抛异常(self) -> None:
        with mock.patch.object(trial.Path, "write_text", side_effect=OSError("只读")):
            trial.mark_first_battle(date(2026, 9, 1))  # 不许炸

        self.assertIsNone(trial.first_battle_on())


class 不进日志Tests(unittest.TestCase):
    """使用者要求：这一段不体现在 log 日志里，只控制打开时那句提示。"""

    def setUp(self) -> None:
        self.临时 = TemporaryDirectory()
        self.addCleanup(self.临时.cleanup)
        补丁 = mock.patch.object(trial, "runtime_root", return_value=Path(self.临时.name))
        补丁.start()
        self.addCleanup(补丁.stop)

    def test_模块源码里没有logging(self) -> None:
        """写记录失败也只能静静咽掉。扫源码，免得日后有人「顺手加一条 warning」。"""
        源码 = Path(trial.__file__).read_text(encoding="utf-8")

        for 禁 in ("import logging", "logger", "getLogger"):
            self.assertNotIn(禁, 源码, f"试用期这一段不许出现 {禁!r}")

    def test_记录与判定都不产生任何日志(self) -> None:
        with mock.patch.object(trial, "is_frozen", return_value=True):
            with mock.patch.object(expiry, "is_frozen", return_value=True):
                with mock.patch.object(expiry, "TRIAL_DAYS", 7):
                    with self.assertNoLogs():
                        trial.mark_first_battle(date(2026, 9, 1))
                        expiry.is_expired(date(2026, 9, 20))

    def test_提示里不许出现天数或首战日期(self) -> None:
        """与既有「不提示有效期是哪一天」一字不差：说出来等于把判据念给人听。"""
        全文 = expiry.EXPIRY_MESSAGE + expiry.update_notice()

        for 片段 in ("试用", "天", "首次战斗", "2026"):
            self.assertNotIn(片段, 全文, f"提示里不该出现 {片段!r}")


class 接线Tests(unittest.TestCase):
    """**写好了没人调 = 与不存在没有区别。**

    本项目栽过：`material_missing_digits()` 注释写着「供 --check 消费」，而没有
    任何一处调用它，于是它成了那几类静默失效里唯一真正静默的一个。试用期这道闸
    漏接的后果是**永不过期**，而测试照样全绿。
    """

    def test_runner认到战斗页时记下首战(self) -> None:
        源码 = Path(__file__).resolve().parents[1] / "wechat_helper" / "runner.py"
        文本 = 源码.read_text(encoding="utf-8")

        self.assertIn("mark_first_battle", 文本, "runner 要在认到战斗页时记一次首战")

    def test_判定真的问过首战日期(self) -> None:
        """断言「调过没有」而不是只看返回值——返回值靠绝对到期日也能凑对。"""
        with mock.patch.object(expiry, "is_frozen", return_value=True):
            with mock.patch.object(expiry, "TRIAL_DAYS", 7):
                with mock.patch.object(
                    expiry, "first_battle_on", return_value=None
                ) as 问过吗:
                    expiry.is_expired(date(2026, 9, 1))

        问过吗.assert_called()


if __name__ == "__main__":
    unittest.main()
