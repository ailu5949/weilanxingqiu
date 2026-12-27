# -*- coding: utf-8 -*-
"""变身现场留图（使用者 2026-12-27）：点英雄、点变身术各存一帧，下一局开打时清掉。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.team_workflow import ACTION_PICK_HERO, ACTION_TRANSFORM
from wechat_helper.transform_snapshots import TransformSnapshots


def _intent(action: str, reason: str = "") -> ActionIntent:
    return ActionIntent(action=action, kind=ActionKind.CLICK, state="CAMPAIGN_BATTLE",
                        state_version=1, confidence=1.0, reason=reason)


class 变身现场Tests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shots = TransformSnapshots(self.root, timestamp=lambda: "20261227_233852")
        self.frame = Image.new("RGB", (598, 1116))

    def _record(self, action, outcome=ActionOutcome.EXECUTED, reason="格13 死亡骑士3星"):
        self.shots.record(self.frame, _intent(action, reason), outcome)

    def _images(self):
        return sorted(p.name for p in self.root.glob("*.png"))

    def test_点英雄与点变身术各留一帧并记下认出的结果(self):
        self._record(ACTION_PICK_HERO)
        self._record(ACTION_TRANSFORM, reason="面板立绘认出 死亡骑士")
        self.assertEqual(2, len(self._images()))
        notes = "".join(p.read_text(encoding="utf-8") for p in self.root.glob("*.txt"))
        self.assertIn("格13 死亡骑士3星", notes)
        self.assertIn("面板立绘认出 死亡骑士", notes)

    def test_没点出去与别的动作不留(self):
        self._record(ACTION_TRANSFORM, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
        self._record("历史关卡召唤")
        self.assertEqual([], self._images())

    def test_下一局开打才清掉(self):
        self.shots.observe("CAMPAIGN_BATTLE")
        self._record(ACTION_TRANSFORM)
        self.shots.observe("UPGRADE_SELECTION")
        self.shots.observe("CAMPAIGN_BATTLE")
        self.assertEqual(1, len(self._images()), "同一局里来回换页不清")
        self.shots.observe("MAIN_VICTORY")
        self.shots.observe("HOME")
        self.assertEqual(1, len(self._images()), "刚打完还要能看")
        self.shots.observe("CAMPAIGN_BATTLE")
        self.assertEqual([], self._images())
        self.assertEqual([], list(self.root.glob("*.txt")))

    def test_合作的局同样清(self):
        self._record(ACTION_TRANSFORM)
        self.shots.observe("VICTORY_RESULT")
        self.shots.observe("BATTLE")
        self.assertEqual([], self._images())

    def test_存盘失败不打断(self):
        blocked = self.root / "文件"
        blocked.write_text("x", encoding="utf-8")
        shots = TransformSnapshots(blocked)
        with self.assertLogs("wechat_helper", "WARNING"):
            shots.record(self.frame, _intent(ACTION_TRANSFORM), ActionOutcome.EXECUTED)


class 主循环接线Tests(unittest.TestCase):
    def test_runner_把执行过的变身动作交给留图(self):
        source = (Path(__file__).resolve().parents[1] / "wechat_helper" / "runner.py").read_text(encoding="utf-8")
        self.assertIn("self._transform_shots.record(frame, intent, outcome)", source)
        self.assertIn("self._transform_shots.observe(state)", source)
        self.assertIn('TransformSnapshots(Path(config.cache_dir) / "变身现场")', source)


if __name__ == "__main__":
    unittest.main()
