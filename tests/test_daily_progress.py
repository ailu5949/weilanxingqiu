# -*- coding: utf-8 -*-
"""每日局数上限：打满设定的局数就停手，跨天自动清零。

**进度不写回 `config/runtime.json`。** 那份文件里有「说明」注释块和使用者手工
维护的配置，程序反复重写它有三重风险：写入中途崩溃会毁掉整份配置；使用者正在
编辑时会互相覆盖；每局一次的重写还会不断改动一个本该稳定的文件。因此上限留在
配置里（人写、程序只读），进度单独存一个只有程序写的小文件。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.daily_progress import DailyProgress


class DailyProgressTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "每日局数.json"

    def tearDown(self):
        self._dir.cleanup()

    def _progress(self, today="2026-07-29", limit=20):
        return DailyProgress(self.path, limit=limit, today=lambda: today)

    def test_starts_at_zero_when_there_is_no_file(self):
        progress = self._progress()

        self.assertEqual(progress.completed, 0)
        self.assertFalse(progress.reached_limit)

    def test_counts_completed_battles(self):
        progress = self._progress()

        progress.record_completed()
        progress.record_completed()

        self.assertEqual(progress.completed, 2)

    def test_persists_across_restarts(self):
        self._progress().record_completed()

        self.assertEqual(self._progress().completed, 1)

    def test_resets_on_a_new_day(self):
        """第二天启动时清零——上限是「每天」的。"""
        yesterday = DailyProgress(self.path, limit=20, today=lambda: "2026-07-28")
        yesterday.record_completed()
        yesterday.record_completed()

        today = DailyProgress(self.path, limit=20, today=lambda: "2026-07-29")

        self.assertEqual(today.completed, 0)

    def test_reports_reaching_the_limit(self):
        progress = self._progress(limit=2)

        progress.record_completed()
        self.assertFalse(progress.reached_limit)
        progress.record_completed()

        self.assertTrue(progress.reached_limit)

    def test_zero_limit_means_no_limit(self):
        """0 表示不限制，与其他配置里「0 = 这条不生效」保持一致。"""
        progress = self._progress(limit=0)

        for _ in range(50):
            progress.record_completed()

        self.assertFalse(progress.reached_limit)

    def test_describes_progress_for_logging(self):
        progress = self._progress(limit=20)
        progress.record_completed()
        progress.record_completed()
        progress.record_completed()

        self.assertEqual(progress.describe(), "3/20")

    def test_describes_no_limit_without_a_denominator(self):
        progress = self._progress(limit=0)
        progress.record_completed()

        self.assertEqual(progress.describe(), "1（不限制）")

    def test_corrupt_file_is_treated_as_a_fresh_day(self):
        """状态文件坏了不能让整个程序起不来——它只是个计数器。"""
        self.path.write_text("{不是合法 JSON", encoding="utf-8")

        progress = self._progress()

        self.assertEqual(progress.completed, 0)

    def test_file_is_readable_utf8_json(self):
        progress = self._progress()
        progress.record_completed()

        data = json.loads(self.path.read_text(encoding="utf-8"))

        self.assertEqual(data["日期"], "2026-07-29")
        self.assertEqual(data["已完成"], 1)

    def test_write_failure_does_not_crash_the_run(self):
        """磁盘写不进去也不该中断自动化——记不下来总比停机好。"""
        progress = DailyProgress(
            Path(self._dir.name) / "不存在的目录" / "子目录" / "x.json",
            limit=20,
            today=lambda: "2026-07-29",
            create_parents=False,
        )

        progress.record_completed()

        self.assertEqual(progress.completed, 1, msg="内存里的计数照样要涨")


if __name__ == "__main__":
    unittest.main()
