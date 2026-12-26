# -*- coding: utf-8 -*-
"""底栏「今日」那一栏把主线打了几局也算进去（使用者 2026-12-27）。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_campaign_workflow import _台
from wechat_helper.daily_progress import DailyProgress, role_progress_path


class 计数Tests(unittest.TestCase):
    def test_开打一局记一次_两关都算(self):
        with tempfile.TemporaryDirectory() as 目录:
            记 = DailyProgress(Path(目录) / "主线.json", limit=0)
            台 = _台()
            台.e._daily_progress = 记
            台.打一局()
            台.打一局()
            self.assertEqual(2, 记.completed)


class 底栏Tests(unittest.TestCase):
    def _文字(self, 目录, *, 开主线):
        from wechat_helper.ui import main_window

        config = SimpleNamespace(
            daily_progress_file=Path(目录) / "每日局数.json", play_as_captain=False,
            play_as_member=True, accept_battle_invite=False, member_battle_limit=20,
            captain_battle_limit=0, campaign=SimpleNamespace(enabled=开主线),
        )
        with mock.patch.object(main_window, "load_runtime_config", return_value=config):
            return main_window.MainWindow._daily_text(None)

    def test_开着主线就显示局数(self):
        with tempfile.TemporaryDirectory() as 目录:
            self.assertEqual("今日 队员 0/20　主线 0 局", self._文字(目录, 开主线=True))

    def test_关了主线_今天打过仍显示_没打过不显示(self):
        with tempfile.TemporaryDirectory() as 目录:
            self.assertEqual("今日 队员 0/20 局", self._文字(目录, 开主线=False))
            DailyProgress(role_progress_path(Path(目录) / "每日局数.json", "主线"),
                          limit=0).record_completed()
            self.assertEqual("今日 队员 0/20　主线 1 局", self._文字(目录, 开主线=False))


if __name__ == "__main__":
    unittest.main()
