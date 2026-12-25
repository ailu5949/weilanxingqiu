"""战斗节奏参数与幻洛基复制开关，旧设置必须保持原节奏。"""
import unittest
from unittest.mock import patch

from tests.test_config import _load_payload, _valid_user_payload, _valid_runtime_payload
from wechat_helper.config import ConfigError, TeamMode, _parse_merge_rules
from wechat_helper.policy.battle_policy import decide_merge
from wechat_helper.team_workflow import ACTION_SUMMON, ACTION_SUMMON_FAST


def config(pace=None):
    user = _valid_user_payload()
    user["点击后等待毫秒"] = {"最短": 1000, "最长": 1000}
    user.pop("战斗节奏", None)
    user["合作模式"].pop("战斗节奏", None)
    if pace is not None:
        user["合作模式"]["战斗节奏"] = pace
    runtime = _valid_runtime_payload()
    runtime["capture_interval_ms"] = 150
    runtime["action_cooldown_seconds"] = .5
    return _load_payload(runtime, user)


class BattlePaceTests(unittest.TestCase):
    def test_召唤独立等待只在战斗页生效(self):
        cfg = config({"召唤等待毫秒": {"最短": 50, "最长": 50}})
        self.assertEqual(.05, cfg.next_post_action_delay_seconds(ACTION_SUMMON, state="BATTLE"))
        self.assertEqual(1., cfg.next_post_action_delay_seconds(ACTION_SUMMON, state="MAIN_CITY"))
        self.assertEqual(1., cfg.next_post_action_delay_seconds(ACTION_SUMMON))

    def test_主线和竞技场共用同一份节奏(self):
        from wechat_helper import arena_workflow, campaign_workflow
        cfg = config({"召唤等待毫秒": {"最短": 50, "最长": 50}, "召唤冷却毫秒": 60,
                      "强化等待毫秒": {"最短": 70, "最长": 70}, "截图间隔毫秒": 30})
        for state, summon, upgrade in (
            ("CAMPAIGN_BATTLE", campaign_workflow.ACTION_SUMMON, campaign_workflow.ACTION_UPGRADE),
            ("ARENA_BATTLE", arena_workflow.ACTION_SUMMON, arena_workflow.ACTION_UPGRADE),
        ):
            with self.subTest(state=state):
                self.assertEqual(.05, cfg.next_post_action_delay_seconds(summon, state=state))
                self.assertEqual(.07, cfg.next_post_action_delay_seconds(upgrade, state=state))
                self.assertEqual(.06, cfg.action_cooldown_for(summon, state))
                self.assertEqual(.03, cfg.next_capture_interval_seconds(state))

    def test_顶层节奏优先于旧位置(self):
        user = _valid_user_payload()
        user["合作模式"]["战斗节奏"] = {"截图间隔毫秒": 40}
        user["战斗节奏"] = {"截图间隔毫秒": 30}
        cfg = _load_payload(_valid_runtime_payload(), user)
        self.assertEqual(30, cfg.battle_pace.capture_interval_ms)

    def test_准备召唤独立设置不重复乘倍率(self):
        cfg = config({"准备阶段召唤等待毫秒": {"最短": 80, "最长": 80}})
        self.assertEqual(.08, cfg.next_post_action_delay_seconds(ACTION_SUMMON_FAST, state="BATTLE"))

    def test_旧配置等待截图和冷却保持原值(self):
        cfg = config()
        self.assertEqual(1., cfg.next_post_action_delay_seconds(ACTION_SUMMON, state="BATTLE"))
        self.assertEqual(.35, cfg.next_post_action_delay_seconds(ACTION_SUMMON_FAST, state="BATTLE"))
        self.assertEqual(.15, cfg.next_capture_interval_seconds("BATTLE"))
        self.assertEqual(.5, cfg.action_cooldown_for(ACTION_SUMMON, "BATTLE"))

    def test_截图间隔和召唤冷却不影响其他页面动作(self):
        cfg = config({"截图间隔毫秒": 30, "召唤冷却毫秒": 60})
        self.assertEqual(.03, cfg.next_capture_interval_seconds("BATTLE"))
        self.assertEqual(.15, cfg.next_capture_interval_seconds("MAIN_CITY"))
        self.assertEqual(.06, cfg.action_cooldown_for(ACTION_SUMMON, "BATTLE"))
        self.assertEqual(.5, cfg.action_cooldown_for("强化按钮", "BATTLE"))
        self.assertEqual(.5, cfg.action_cooldown_for(ACTION_SUMMON, "MAIN_CITY"))

    def test_区间和参数类型严格校验(self):
        for pace in ({"召唤等待毫秒": {"最短": 100, "最长": 20}},
                     {"召唤等待毫秒": {"最短": True, "最长": 20}},
                     {"截图间隔毫秒": 0}, {"召唤冷却毫秒": -1}):
            with self.subTest(pace=pace), self.assertRaises(ConfigError):
                config(pace)

    def test_执行器装配使用合作召唤独立冷却(self):
        from wechat_helper.actions import ActionExecutor, ActionIntent, ActionKind, ActionOutcome
        from wechat_helper.runtime import RuntimeController
        cfg = config({"召唤冷却毫秒": 50})
        controller = RuntimeController()
        controller.start()
        now = [0.]
        executor = ActionExecutor.build(controller, {ACTION_SUMMON: (1, 2)}, runtime_config=cfg,
            dry_run=False, find_window=lambda *a: 1, is_window_foreground=lambda h: True,
            click=lambda *a: None, clock=lambda: now[0], sleep=lambda s: None)
        executor.confirm_state("BATTLE", 1)
        intent = ActionIntent(ACTION_SUMMON, ActionKind.CLICK, "BATTLE", 1, confidence=.99)
        self.assertEqual(ActionOutcome.EXECUTED, executor.execute(intent))
        now[0] = .02
        self.assertEqual(ActionOutcome.REJECTED_COOLDOWN, executor.execute(intent))
        now[0] = .06
        self.assertEqual(ActionOutcome.EXECUTED, executor.execute(intent))

    def test_执行器显式冷却覆盖不被旧配置遮蔽(self):
        from wechat_helper.actions import ActionExecutor, ActionIntent, ActionKind, ActionOutcome
        from wechat_helper.runtime import RuntimeController
        controller = RuntimeController()
        controller.start()
        now = [0.]
        executor = ActionExecutor.build(controller, {ACTION_SUMMON: (1, 2)}, runtime_config=config(),
            cooldown_seconds=.1, dry_run=False, find_window=lambda *a: 1, is_window_foreground=lambda h: True,
            click=lambda *a: None, clock=lambda: now[0], sleep=lambda s: None)
        executor.confirm_state("BATTLE", 1)
        intent = ActionIntent(ACTION_SUMMON, ActionKind.CLICK, "BATTLE", 1, confidence=.99)
        self.assertEqual(ActionOutcome.EXECUTED, executor.execute(intent))
        now[0] = .11
        self.assertEqual(ActionOutcome.EXECUTED, executor.execute(intent))


class LokiCopySwitchTests(unittest.TestCase):
    def test_关闭复制即使有同星主C也按洛基合成(self):
        slots = [("幻洛基", 2), ("幻洛基", 2), ("雷神", 2), ("洛基", 1)]
        rules = _parse_merge_rules({"主C": "雷神", "幻洛基复制": False})
        self.assertEqual((0, 1), decide_merge(slots, rules).pair)

    def test_默认仍保留同星主C复制机会(self):
        slots = [("幻洛基", 2), ("幻洛基", 2), ("雷神", 2), ("洛基", 1)]
        self.assertIsNone(decide_merge(slots, _parse_merge_rules({"主C": "雷神"})).pair)

    def test_开关不接受字符串假布尔值(self):
        with self.assertRaises(ConfigError):
            _parse_merge_rules({"幻洛基复制": "false"})

    def test_runner关闭后不产生复制组合(self):
        from tests.test_runner import SlotIdentityMemoryTests
        from wechat_helper.board_detector import BoardSnapshot, SlotState
        runner = SlotIdentityMemoryTests()._runner()
        runner._hero_detector = runner._star_detector = object()
        runner._merge_rules = _parse_merge_rules({"主C": "雷神", "幻洛基复制": False})
        runner._board_slots = lambda *a, **k: [("幻洛基", 2), ("幻洛基", 2), ("雷神", 2), ("洛基", 1)] + [None] * 8
        board = BoardSnapshot((SlotState.OCCUPIED,) * 4 + (SlotState.EMPTY,) * 8)
        self.assertEqual((0, 1), runner._find_merge_pair(None, board))
        self.assertIsNone(runner._last_copy_pair)

    def test_关闭复制时幻洛基也按普通洛基参加账号变身(self):
        from tests.test_runner import SlotIdentityMemoryTests
        from wechat_helper.policy.transform_policy import TransformSettings
        runner = SlotIdentityMemoryTests()._runner()
        runner._merge_rules = _parse_merge_rules({"主C": "雷神", "幻洛基复制": False})
        runner._transform = TransformSettings(min_star=2, max_star=3)
        runner._last_slots = [("幻洛基", 2)] + [None] * 11
        self.assertEqual(0, runner._pick_transform_slot())

    def test_绕道途中的战斗也走战斗节奏(self):
        from tests.test_runner import SlotIdentityMemoryTests
        runner = SlotIdentityMemoryTests()._runner()
        runner._engine.detouring = True
        self.assertEqual("ARENA_BATTLE", runner._pace_state("ARENA_BATTLE"))
        self.assertIsNone(runner._pace_state("MAIN_CITY"))


if __name__ == "__main__":
    unittest.main()


class CoopTransitionPaceTests(unittest.TestCase):
    def test_chest_page_uses_coop_interval_and_action_delay(self):
        from wechat_helper.team_workflow import ACTION_CLOSE_CHEST
        cfg = config({"截图间隔毫秒": 100, "其他战斗动作等待毫秒": {"最短": 100, "最长": 100}})
        self.assertEqual(.1, cfg.next_capture_interval_seconds("BOSS_CHEST"))
        self.assertEqual(.1, cfg.next_post_action_delay_seconds(ACTION_CLOSE_CHEST, state="BOSS_CHEST"))
        self.assertEqual(.15, cfg.next_capture_interval_seconds("VICTORY_RESULT"))

    def test_new_parameters_validate_and_keep_legacy_defaults(self):
        pace = config({"宝箱关闭等待毫秒": 500, "准备阶段最长毫秒": 5000}).battle_pace
        self.assertEqual(500, pace.chest_wait_ms)
        self.assertEqual(5000, pace.ready_max_ms)
        self.assertIsNone(config().battle_pace.ready_max_ms)
        for key in ("宝箱关闭等待毫秒", "准备阶段最长毫秒"):
            for value in (-1, True, 60001):
                with self.subTest(key=key, value=value), self.assertRaises(ConfigError):
                    config({key: value})

    def test_engine_assembly_applies_new_pace_and_ready_deadline(self):
        from wechat_helper.runner import _build_engine
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import ACTION_BATTLE_READY, ACTION_CLOSE_CHEST
        from wechat_helper.policy.battle_policy import BattleSnapshot
        controller = RuntimeController(); controller.start()
        cfg = config({"宝箱关闭等待毫秒": 500, "准备阶段最长毫秒": 5000})
        team = _build_engine(controller=controller, config=cfg, slot_point=lambda i: None,
                             progress_by_role={TeamMode.MEMBER_JOIN: None}).team_engine
        now = [0.]; team._clock = lambda: now[0]
        self.assertIsNone(team.step("BOSS_CHEST", .99))
        now[0] = .49
        self.assertIsNone(team.step("BOSS_CHEST", .99))
        now[0] = .51
        self.assertEqual(ACTION_CLOSE_CHEST, team.step("BOSS_CHEST", .99).action)
        battle = BattleSnapshot(hero_count=1, occupied_slots=1, unlocked_slots=10,
                                ready_prompt=True, can_afford_summon=True, can_afford_upgrade=True)
        team.step("BATTLE", .99, battle=battle)
        now[0] += 5.01
        self.assertEqual(ACTION_BATTLE_READY, team.step("BATTLE", .99, battle=battle).action)


class ReadyDeadlineTests(unittest.TestCase):
    def test_zero_ready_budget_skips_new_copy(self):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine, ACTION_BATTLE_READY
        from wechat_helper.policy.battle_policy import BattleSnapshot
        controller = RuntimeController(); controller.start()
        engine = TeamWorkflowEngine(controller=controller, ready_max_seconds=0)
        battle = BattleSnapshot(hero_count=1, unlocked_slots=10, occupied_slots=1,
            can_afford_summon=True, can_afford_upgrade=True, ready_prompt=True, copy_pair=(1, 2), copy_points=((1, 1), (2, 2)))
        self.assertEqual(ACTION_BATTLE_READY, engine.step("BATTLE", .99, battle=battle).action)

    def test_ready_clock_includes_copy_before_summoning(self):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine, ACTION_COPY_LOKI, ACTION_BATTLE_READY
        from wechat_helper.policy.battle_policy import BattleSnapshot
        controller = RuntimeController(); controller.start()
        now = [0.]
        engine = TeamWorkflowEngine(controller=controller, ready_max_seconds=5, clock=lambda: now[0])
        battle = BattleSnapshot(hero_count=1, unlocked_slots=10, occupied_slots=1,
            can_afford_summon=True, can_afford_upgrade=True, ready_prompt=True, copy_pair=(1, 2), copy_points=((1, 1), (2, 2)))
        self.assertEqual(ACTION_COPY_LOKI, engine.step("BATTLE", .99, battle=battle).action)
        now[0] = 5.01
        self.assertEqual(ACTION_BATTLE_READY, engine.step("BATTLE", .99, battle=battle).action)
