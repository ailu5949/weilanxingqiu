# -*- coding: utf-8 -*-
"""杂项任务·擂鼓招募：首页 → 商城 → 擂鼓招募，一直招到招募券不足 10 张。"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw

from tests._live_config import live_user_payload
from wechat_helper.actions import ACTION_UNKNOWN_EDGE_BLANK, ActionIntent, ActionOutcome
from wechat_helper.config import ConfigError, MiscTaskSettings, load_runtime_config
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, ACTION_NAV_TERRITORY
from wechat_helper import drum_workflow as drum
from wechat_helper.drum_detector import DrumDetector, DrumSnapshot
from wechat_helper.engine_router import EngineRouter
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine
from wechat_helper.page_signatures import (
    AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
)

try:  # pragma: no cover - 装没装 Qt 是环境差异
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

_根 = Path(__file__).resolve().parents[1]
_图 = _根 / "用户游戏截图" / "擂鼓招募"


def _帧(名: str) -> Image.Image:
    with Image.open(_图 / 名) as image:
        return image.convert("RGB").resize((598, 1116), Image.LANCZOS)


def _写配置(tmp: Path, *, 合作=True, 日常=True, 杂项=None) -> Path:
    base = live_user_payload()
    base["合作模式"]["启用"] = 合作
    base["日常任务"]["启用"] = 日常
    base.pop("杂项任务", None)
    if 杂项 is not None:
        base["杂项任务"] = 杂项
    path = tmp / "用户设置.json"
    path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    return path


def _载入(**kw):
    with tempfile.TemporaryDirectory() as tmp:
        path = _写配置(Path(tmp), **kw)
        return load_runtime_config(user_path=path, preset_root=Path("config/方案"))


_开 = {"启用": True, "擂鼓招募": {"启用": True}}


class 配置Tests(unittest.TestCase):
    def test_缺省关(self):
        self.assertFalse(_载入().misc_tasks.drum_active)
        self.assertFalse(_载入(杂项={"启用": True}).misc_tasks.drum_active)

    def test_开着(self):
        misc = _载入(杂项=_开).misc_tasks

        self.assertTrue(misc.drum_active)
        # 它不是图腾洗炼那种「整块跳过合作模式」。
        self.assertFalse(misc.active)

    def test_总开关关着就不做(self):
        misc = _载入(杂项={"启用": False, "擂鼓招募": {"启用": True}}).misc_tasks

        self.assertFalse(misc.drum_active)

    def test_写错类型要报错(self):
        with self.assertRaises(ConfigError):
            _载入(杂项={"启用": True, "擂鼓招募": {"启用": "是"}})

    def test_只开它也是合法配置(self):
        self.assertTrue(_载入(合作=False, 日常=False, 杂项=_开).misc_tasks.drum_active)


class 页面Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_四张实机帧(self):
        for 名, 页 in (
            ("商城页.png", "SHOP_RECRUIT"),
            ("商城页_招过一次.png", "SHOP_RECRUIT"),
            ("招募动画.png", "DRUM_ANIMATION"),
            ("累计获得.png", "DRUM_RESULT"),
        ):
            with self.subTest(名=名):
                self.assertEqual(页, self.classifier.classify(_帧(名)).state)


class 券数Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = DrumDetector.build()

    def test_两页都读得出够(self):
        for 名, 页 in (
            ("商城页.png", "SHOP_RECRUIT"),
            ("商城页_招过一次.png", "SHOP_RECRUIT"),
            ("累计获得.png", "DRUM_RESULT"),
        ):
            with self.subTest(名=名):
                self.assertIs(True, self.detector.detect(_帧(名), 页).enough)

    def test_只剩一位数是不够(self):
        """把「1565」的前三位涂掉，剩「5/10」。没有实机样本。"""
        frame = _帧("商城页.png")
        draw = ImageDraw.Draw(frame)
        x0, x1 = 146, 177
        draw.rectangle((x0, 650, x1, 672), fill=frame.getpixel((211, 655)))

        self.assertIs(False, self.detector.detect(frame, "SHOP_RECRUIT").enough)

    def test_没有招募券图标就是读不出(self):
        blank = Image.new("RGB", (598, 1116), (90, 90, 120))

        self.assertIsNone(self.detector.detect(blank, "SHOP_RECRUIT").enough)


class _Clock:
    now = 0.0

    def __call__(self):
        return self.now


class 引擎Tests(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.engine = drum.DrumRecruitEngine(enabled=True, clock=self.clock)

    def _步(self, state, enough=None, *, 执行=True):
        self.clock.now += 5
        intent = self.engine.step(state, 0.95, DrumSnapshot(enough))
        if intent is not None and 执行:
            self.engine.notify_result(intent, ActionOutcome.EXECUTED)
        return None if intent is None else intent.action

    def test_一整圈(self):
        self.assertEqual(drum.ACTION_OPEN_SHOP, self._步("HOME"))
        self.assertEqual(drum.ACTION_DRUM, self._步("SHOP_RECRUIT", True))
        self.assertIsNone(self._步("DRUM_ANIMATION"))
        self.assertEqual(drum.ACTION_DRUM_AGAIN, self._步("DRUM_RESULT", True))
        self.assertIsNone(self._步("DRUM_ANIMATION"))
        self.assertEqual(drum.ACTION_CLOSE_RESULT, self._步("DRUM_RESULT", False))
        self.assertEqual(drum.ACTION_LEAVE_SHOP, self._步("SHOP_RECRUIT", False))
        self.assertTrue(self.engine.active, "退回首页之前还算在做")
        self.assertIsNone(self._步("HOME"))
        self.assertFalse(self.engine.active)

    def test_从领地页和待机页走过去(self):
        self.assertEqual(ACTION_NAV_TERRITORY, self._步("MAIN_CITY"))
        self.assertEqual(ACTION_BACK_ARROW, self._步("COOP_IDLE"))

    def test_读不出不点_连着几帧就收手(self):
        for _ in range(drum.MAX_UNREADABLE_FRAMES - 1):
            self.assertIsNone(self._步("SHOP_RECRUIT", None))
        self.assertEqual(drum.ACTION_LEAVE_SHOP, self._步("SHOP_RECRUIT", None))

    def test_刚点过不连点(self):
        self.assertEqual(drum.ACTION_DRUM, self._步("SHOP_RECRUIT", True))
        self.clock.now -= 4
        self.assertIsNone(self.engine.step("SHOP_RECRUIT", 0.95, DrumSnapshot(True)))

    def test_点了几下没反应就收手(self):
        for _ in range(drum.MAX_FRUITLESS_CLICKS):
            self.assertEqual(drum.ACTION_DRUM, self._步("SHOP_RECRUIT", True))

        self.assertEqual(drum.ACTION_LEAVE_SHOP, self._步("SHOP_RECRUIT", True))

    def test_门控拒绝的那一下不算(self):
        for _ in range(drum.MAX_FRUITLESS_CLICKS + 2):
            self.assertEqual(drum.ACTION_DRUM, self._步("SHOP_RECRUIT", True, 执行=False))

    def test_没开时只管退出去(self):
        engine = drum.DrumRecruitEngine(enabled=False, clock=self.clock)

        self.assertFalse(engine.active)
        self.assertEqual(
            drum.ACTION_LEAVE_SHOP,
            engine.step("SHOP_RECRUIT", 0.95, DrumSnapshot(True)).action,
        )
        self.assertEqual(
            drum.ACTION_CLOSE_RESULT,
            engine.step("DRUM_RESULT", 0.95, DrumSnapshot(True)).action,
        )


class _假合作:
    current_state = ""
    state_version = 0
    daily_limit_reached = False
    team_mode = None

    def __init__(self):
        self.seen = []

    def step(self, state, *args, **kwargs):
        self.seen.append(state)
        return None

    def notify_result(self, intent, outcome):
        pass


class _控制器:
    reason = None

    def pause(self, reason):
        self.reason = reason


class 分派Tests(unittest.TestCase):
    def _router(self, *, coop=True):
        self.team = _假合作()
        self.controller = _控制器()
        self.engine = drum.DrumRecruitEngine(enabled=True)
        return EngineRouter(
            team_engine=self.team,
            daily_engine=SimpleNamespace(arena_enabled=False),
            settings=SimpleNamespace(enabled=False, startup_first=False),
            coop_enabled=coop,
            drum_engine=self.engine,
            controller=self.controller,
            today=lambda: date(2026, 12, 28),
        )

    def test_招募优先_做完交回合作(self):
        router = self._router()

        intent = router.step("HOME", 0.95)
        self.assertEqual(drum.ACTION_OPEN_SHOP, intent.action)
        self.assertEqual((intent.state, intent.state_version),
                         (router.current_state, router.state_version))
        self.assertEqual([], self.team.seen)

        self.engine.finish("测试")
        router.step("HOME", 0.95)
        self.assertEqual(["HOME"], self.team.seen)
        self.assertIsNone(self.controller.reason)

    def test_只开了招募_做完就暂停(self):
        router = self._router(coop=False)
        self.engine.finish("测试")

        router.step("HOME", 0.95)

        self.assertEqual("pause_drum_done", self.controller.reason)

    def test_回填给招募引擎(self):
        router = self._router()
        intent = router.step("SHOP_RECRUIT", 0.95, drum_page=DrumSnapshot(True))
        router.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(1, self.engine.clicks_without_progress)


class 过场Tests(unittest.TestCase):
    """实机 2026-12-28 09:10：「累计获得」飞卡过场认不出，13 秒就暂停了。"""

    def setUp(self):
        self.clock = _Clock()
        self.controller = RuntimeController()
        self.controller.start()
        self.team = TeamWorkflowEngine(controller=self.controller, clock=self.clock)
        self.engine = drum.DrumRecruitEngine(enabled=True, clock=self.clock)
        self.router = EngineRouter(
            team_engine=self.team,
            daily_engine=SimpleNamespace(arena_enabled=False),
            settings=SimpleNamespace(enabled=False, startup_first=False),
            coop_enabled=True,
            drum_engine=self.engine,
            controller=self.controller,
            today=lambda: date(2026, 12, 28),
        )

    def _步(self, state, 秒=1.0, enough=None):
        self.clock.now += 秒
        page = None if enough is None else DrumSnapshot(enough)
        confidence = 0.0 if state == UNKNOWN_STATE else 0.95
        return self.router.step(state, confidence, drum_page=page)

    def _招一次(self):
        intent = self._步("SHOP_RECRUIT", enough=True)
        self.router.notify_result(intent, ActionOutcome.EXECUTED)

    def test_招募途中的过场只等不点(self):
        self._招一次()
        self._步("DRUM_ANIMATION")
        for _ in range(15):
            self.assertIsNone(self._步(UNKNOWN_STATE))
        self.assertIs(RuntimeState.RUNNING, self.controller.state)

        intent = self._步("DRUM_RESULT", enough=True)
        self.assertEqual(drum.ACTION_DRUM_AGAIN, intent.action)

    def test_过场计时每段各算各的(self):
        self._招一次()
        for _ in range(3):
            for _ in range(15):
                self._步(UNKNOWN_STATE)
            self._步("DRUM_ANIMATION")
        self.assertIs(RuntimeState.RUNNING, self.controller.state)

    def test_过场太久先点上边缘_再不行就暂停(self):
        self._招一次()
        self._步(UNKNOWN_STATE)
        intent = self._步(UNKNOWN_STATE, drum.UNKNOWN_CLICK_SECONDS)
        self.assertEqual(ACTION_UNKNOWN_EDGE_BLANK, intent.action)
        self.assertEqual((intent.state, intent.state_version),
                         (self.router.current_state, self.router.state_version))

        self._步(UNKNOWN_STATE, drum.UNKNOWN_PAUSE_SECONDS)
        self.assertIs(RuntimeState.PAUSED, self.controller.state)

    def test_别的引擎处理过认得出的页面_合作的未知计时要清零(self):
        self.engine.finish("测试")
        self._步("HOME")
        self._步(UNKNOWN_STATE)
        self._步("SHOP_RECRUIT", 30.0)
        self._步(UNKNOWN_STATE)
        self.assertIs(RuntimeState.RUNNING, self.controller.state)


class 接线Tests(unittest.TestCase):
    def test_坐标都登记了(self):
        regions = json.loads((_根 / "config" / "regions.json").read_text(encoding="utf-8"))
        源码 = (_根 / "wechat_helper" / "runner.py").read_text(encoding="utf-8")
        for 动作 in (drum.ACTION_OPEN_SHOP, drum.ACTION_LEAVE_SHOP, drum.ACTION_DRUM,
                   drum.ACTION_DRUM_AGAIN, drum.ACTION_CLOSE_RESULT):
            with self.subTest(动作=动作):
                self.assertIn(动作, regions)
        self.assertIn("*DRUM_ACTIONS", 源码)

    def test_check_里说得出开没开(self):
        from wechat_helper.app import report_misc_tasks

        out = io.StringIO()
        with redirect_stdout(out):
            report_misc_tasks(MiscTaskSettings(enabled=True, drum_recruit=True))

        self.assertIn("擂鼓招募：开", out.getvalue())


@unittest.skipUnless(HAS_QT, "需要 PySide6")
class 界面Tests(unittest.TestCase):
    def setUp(self):
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_misc import MiscPage

        self._app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.doc = load_document(_写配置(Path(tmp.name)))
        self.page = MiscPage(self.doc)
        self.addCleanup(self.page.deleteLater)

    def test_打开页面不建节(self):
        self.assertNotIn("杂项任务", self.doc.data)

    def test_两个开关都能开_洗炼仍停用(self):
        self.assertTrue(self.page.enabled_switch().isEnabled())
        self.page.set_enabled(True)
        self.assertTrue(self.page.drum_switch().isEnabled())
        self.page.set_drum_enabled(True)

        self.assertEqual({"启用": True, "擂鼓招募": {"启用": True}}, self.doc.data["杂项任务"])
        self.assertFalse(self.page.reforge_switch().isEnabled())


if __name__ == "__main__":
    unittest.main()
