import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from pathlib import Path
import tempfile
from PySide6.QtCore import QCoreApplication, QEvent

from tests.test_ui_widgets import _app, _role_presets
from tests._live_config import write_pinned_user_config
from wechat_helper.config_io import load_document
from wechat_helper.ui.page_coop import CoopPage
from wechat_helper.ui.widget_battle_pace import BattlePaceWidget


class CoopPaceUiTests(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "用户设置.json"
        write_pinned_user_config(self.path)
        self.doc = load_document(self.path)
        self.doc.data["合作模式"].pop("战斗节奏", None)
        self.presets = _role_presets()
        self.doc.data.pop("战斗节奏", None)
        self.page = CoopPage(self.doc, self.presets)
        self.pace = BattlePaceWidget(self.doc)

    def tearDown(self):
        self.page.deleteLater()
        self.pace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.tmp.cleanup()

    def test_打开页面不凭空改写等待设置(self):
        self.assertNotIn("战斗节奏", self.doc.data)
        widget = self.pace
        self.assertFalse(widget.override_switch("召唤等待毫秒").isChecked())

    def test_独立召唤等待可修改及恢复跟随全局(self):
        widget = self.pace
        widget.override_switch("召唤等待毫秒").setChecked(True)
        low, high = widget.delay_spins("召唤等待毫秒")
        low.setValue(50)
        high.setValue(100)
        self.assertEqual({"最短": 50, "最长": 100}, self.doc.data["战斗节奏"]["召唤等待毫秒"])
        self.pace.reload_from_document()
        self.assertEqual(50, low.value())
        widget.override_switch("召唤等待毫秒").setChecked(False)
        self.assertNotIn("召唤等待毫秒", self.doc.data["战斗节奏"])

    def test_旧位置的值读得到_一改就搬到顶层(self):
        self.doc.data["合作模式"]["战斗节奏"] = {"截图间隔毫秒": 60}
        self.pace.reload_from_document()
        self.assertEqual(60, self.pace._scalars["截图间隔毫秒"].value())
        self.pace._scalars["截图间隔毫秒"].setValue(70)
        self.assertEqual(70, self.doc.data["战斗节奏"]["截图间隔毫秒"])
        self.assertNotIn("战斗节奏", self.doc.data["合作模式"])

    def test_分段花钱的次数能改能重载(self):
        spin = self.pace._spend["成型后强化几次召唤一次"]
        self.assertEqual(3, spin.value())
        spin.setValue(5)
        self.assertEqual(5, self.doc.data["战斗节奏"]["成型后强化几次召唤一次"])
        self.pace.reload_from_document()
        self.assertEqual(5, spin.value())

    def test_复制开关属于各自角色方案且能重载(self):
        captain = self.page.role_section("队长")
        captain.loki_copy_switch().setChecked(False)
        self.assertIs(False, self.presets["队长"]["英雄合成规则"]["幻洛基复制"])
        self.assertNotIn("幻洛基复制", self.presets["队员"]["英雄合成规则"])
        self.page.reload_from_document()
        self.assertFalse(captain.loki_copy_switch().isChecked())

    def test_未覆盖时展示实际系统截图间隔及冷却(self):
        import json
        self.path.with_name("runtime.json").write_text(json.dumps({
            "capture_interval_ms": 250, "action_cooldown_seconds": .12,
        }), encoding="utf-8")
        self.pace.reload_from_document()
        widget = self.pace
        self.assertEqual(250, widget._scalars["截图间隔毫秒"].value())
        self.assertEqual(120, widget._scalars["召唤冷却毫秒"].value())

    def test_战斗节奏走正常保存流程后可重新加载(self):
        import json
        from tests.test_config import _valid_runtime_payload
        from wechat_helper.config_io import save_document
        from wechat_helper.config import load_runtime_config
        runtime = self.path.with_name("runtime.json")
        runtime.write_text(json.dumps(_valid_runtime_payload()), encoding="utf-8")
        preset_root = self.path.parent / "方案"
        for role, data in self.presets.items():
            name = self.doc.data["合作模式"][role]["当前方案"]
            target = preset_root / role / f"{name}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        widget = self.pace
        widget.override_switch("召唤等待毫秒").setChecked(True)
        low, high = widget.delay_spins("召唤等待毫秒")
        low.setValue(50)
        high.setValue(100)
        for key, value in (("宝箱关闭等待毫秒", 500), ("准备阶段最长毫秒", 5000)):
            widget.override_switch(key).setChecked(True)
            widget._scalars[key].setValue(value)
        widget._fill_only.setChecked(True)
        save_document(self.doc, runtime_path=runtime, preset_root=preset_root)
        loaded = load_runtime_config(runtime, user_path=self.path, preset_root=preset_root)
        self.assertEqual((50, 100), loaded.battle_pace.delays["召唤等待毫秒"])
        self.assertEqual(500, loaded.battle_pace.chest_wait_ms)
        self.assertEqual(5000, loaded.battle_pace.ready_max_ms)
        self.assertTrue(loaded.battle_pace.ready_fill_only)

    def test_界面运行循环实际使用独立等待和截图间隔(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from tests.test_coop_battle_pace import config
        from wechat_helper.ui.worker import AutomationWorker
        from wechat_helper.runner import TickReport
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
        from wechat_helper.team_workflow import ACTION_SUMMON, ACTION_UPGRADE_CARDS
        settings = config({"召唤等待毫秒": {"最短": 50, "最长": 50},
            "选卡等待毫秒": {"最短": 50, "最长": 50}, "截图间隔毫秒": 30})
        for state, pace_state, action, expected in (
            ("BATTLE", "BATTLE", ACTION_SUMMON, [.05, .03]),
            ("UPGRADE_SELECTION", None, ACTION_UPGRADE_CARDS[0], [1., .15]),
        ):
            with self.subTest(state=state):
                worker = AutomationWorker(controller=None)
                report = TickReport(state, .99, ActionIntent(action, ActionKind.CLICK, state, 1),
                    ActionOutcome.EXECUTED, pace_state=pace_state)
                def step():
                    worker.request_stop()
                    return report
                assembled = SimpleNamespace(config=settings, step=SimpleNamespace(run_once=step))
                with patch("wechat_helper.ui.worker.build_capture_step", return_value=assembled), patch("wechat_helper.ui.worker.time.sleep") as sleep:
                    worker.run()
                self.assertEqual(expected, [c.args[0] for c in sleep.call_args_list])


if __name__ == "__main__":
    unittest.main()
