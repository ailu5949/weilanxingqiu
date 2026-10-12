"""未知页最多两次边缘恢复；低置信度允许，失焦仍拦截，失败不吃点击预算。"""
import inspect
import unittest
from tests.test_actions import _build_executor, _FakeClicker, _FakeWindow
from tests.test_engine_router import _settings, _Clock
from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.daily_workflow import DailyTaskEngine
from wechat_helper.team_workflow import TeamWorkflowEngine
from wechat_helper.runtime import RuntimeController

ACTION = '未知页边缘空白'


class 边缘恢复Tests(unittest.TestCase):
    def engines(self):
        for cls in (DailyTaskEngine, TeamWorkflowEngine):
            controller = RuntimeController()
            controller.start()
            clock = _Clock()
            kwargs = {'settings': _settings()} if cls is DailyTaskEngine else {}
            yield cls(controller=controller, clock=clock, **kwargs), controller, clock

    def test_两种入口未知时都给边缘点击_最多成功两次(self):
        for engine, _, _ in self.engines():
            with self.subTest(engine=type(engine).__name__):
                emitted = []
                for _ in range(20):
                    intent = engine.step('UNKNOWN', 0.0)
                    if intent is not None:
                        emitted.append(intent.action)
                        engine.notify_result(intent, ActionOutcome.EXECUTED)
                self.assertEqual([ACTION, ACTION], emitted)

    def test_拒绝不消耗实际点击预算(self):
        for engine, _, _ in self.engines():
            intent = None
            for _ in range(4):
                intent = engine.step('UNKNOWN', 0.0)
            self.assertIsNotNone(intent)
            engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
            emitted = []
            for _ in range(12):
                intent = engine.step('UNKNOWN', 0.0)
                if intent:
                    emitted.append(intent.action)
                    engine.notify_result(intent, ActionOutcome.EXECUTED)
            self.assertEqual([ACTION, ACTION], emitted)

    def test_执行器放行指定边缘点击_失焦仍拒绝(self):
        controller = RuntimeController()
        controller.start()
        clicker = _FakeClicker()
        window = _FakeWindow()
        executor, _ = _build_executor(controller, clicker=clicker, window=window,
                                      click_points={ACTION: (2, 670)}, cooldown_seconds=0)
        executor.confirm_state('UNKNOWN', version=1)
        intent = ActionIntent(action=ACTION, kind=ActionKind.CLICK, state='UNKNOWN',
                              state_version=1, confidence=0.0)
        self.assertEqual(ActionOutcome.EXECUTED, executor.execute(intent))
        self.assertEqual([(100, 2, 670)], clicker.calls)
        window.foreground = False
        self.assertEqual(ActionOutcome.REJECTED_WINDOW_LOST_FOCUS, executor.execute(intent))
        self.assertEqual(1, len(clicker.calls))

    def test_经过路由后未知意图标识一致_结果回填到实际引擎(self):
        from dataclasses import replace
        from wechat_helper.engine_router import EngineRouter
        controller = RuntimeController()
        controller.start()
        settings = replace(_settings(), startup_first=True)
        daily = DailyTaskEngine(controller=controller, settings=settings)
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=daily, settings=settings, coop_enabled=True)
        router.step('TEAM_LOBBY_EMPTY', .95)
        emitted = []
        for _ in range(20):
            intent = router.step('UNKNOWN', 0.0)
            if intent:
                self.assertEqual((router.current_state, router.state_version),
                                 (intent.state, intent.state_version))
                emitted.append(intent.action)
                router.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertEqual([ACTION, ACTION], emitted)


if __name__ == '__main__':
    unittest.main()


class 边缘落点登记Tests(unittest.TestCase):
    """实机 2026-10-07：动作漏进 runner 的可点击清单，每帧 rejected_unregistered_action。"""

    def test_落点已登记且在上边缘且避开9比16白边(self):
        import json
        from pathlib import Path
        import wechat_helper.runner as runner_module

        # 一处是 import，另一处必须是 clickable 清单
        self.assertGreaterEqual(
            inspect.getsource(runner_module.AutomationRunner.build).count("ACTION_UNKNOWN_EDGE_BLANK"), 2
        )
        x, y, w, h = json.loads(
            (Path(__file__).resolve().parents[1] / "config" / "regions.json").read_text(encoding="utf-8")
        )[ACTION]
        self.assertGreater(y, 0.055)
        self.assertLess(y + h, 0.12)
        self.assertGreaterEqual(x, 0.3)


class 只开日常时停在宝箱页Tests(unittest.TestCase):
    """客户反复报 `停在「BOSS_CHEST」，没有任何正在跑的引擎认得这一页` 然后暂停。

    用真引擎、真执行器走一遍：合作模式关着、只开日常，停在宝箱页上——要由合作模式
    引擎点「宝箱关闭空白区」，执行器要真的点出去，程序不许暂停。
    """

    def test_真引擎关掉宝箱_不暂停(self):
        from wechat_helper.engine_router import EngineRouter
        from wechat_helper.runtime import RuntimeState
        from wechat_helper.team_workflow import ACTION_CLOSE_CHEST

        controller = RuntimeController()
        controller.start()
        clock = _Clock()
        team = TeamWorkflowEngine(controller=controller, clock=clock)
        daily = DailyTaskEngine(controller=controller, settings=_settings(), clock=clock)
        router = EngineRouter(team_engine=team, daily_engine=daily, settings=_settings(),
                              coop_enabled=False, clock=clock, controller=controller)
        clicker = _FakeClicker()
        executor, _ = _build_executor(controller, clicker=clicker, window=_FakeWindow(),
                                      click_points={ACTION_CLOSE_CHEST: (300, 900)},
                                      cooldown_seconds=0)
        outcomes = []
        for _ in range(6):
            intent = router.step('BOSS_CHEST', 0.95)
            executor.confirm_state(router.current_state, version=router.state_version)
            if intent is not None:
                self.assertEqual(ACTION_CLOSE_CHEST, intent.action)
                outcome = executor.execute(intent)
                outcomes.append(outcome)
                router.notify_result(intent, outcome)
            clock.now += 3
        self.assertIn(ActionOutcome.EXECUTED, outcomes)
        self.assertTrue(clicker.calls)
        self.assertIs(RuntimeState.RUNNING, controller.state)
