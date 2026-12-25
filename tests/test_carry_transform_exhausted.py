import unittest
from dataclasses import replace
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge, BattleSnapshot
from wechat_helper.team_workflow import TeamWorkflowEngine, ACTION_BATTLE_READY, ACTION_SUMMON_FAST
from wechat_helper.runtime import RuntimeController

class CarryExhaustedTests(unittest.TestCase):
    def rules(self):
        return MergeRules(main_carry="雷神", carry_enough_count=5, carry_enough_star=3,
                          heroes={"雷神": HeroMergeRule(min_keep=5, need_connected=True, merge_only_when_full=True)})

    def test_full_exhausted_can_merge_carry_despite_keep_and_stop(self):
        slots=[("雷神",3)]*5+[("妲己",4)]*7
        self.assertIsNotNone(decide_merge(slots,self.rules(),heroes_on_board=12,unlocked_slots=12,
                                         transforms_remaining=0).pair)

    def test_remaining_or_unknown_or_space_retains_carry_protection(self):
        slots=[("雷神",3)]*5+[("妲己",4)]*7
        for remaining,full in [(1,True),(None,True),(0,False)]:
            with self.subTest(remaining=remaining,full=full):
                self.assertIsNone(decide_merge(slots,self.rules(),heroes_on_board=12,unlocked_slots=12,
                                              board_full=full,transforms_remaining=remaining).pair)

    def test_four_stars_remain_unmergeable(self):
        self.assertIsNone(decide_merge([("雷神",4)]*12,self.rules(),heroes_on_board=12,unlocked_slots=12,
                                      transforms_remaining=0).pair)

class ReadyFillTests(unittest.TestCase):
    def test_fill_mode_has_no_time_cutoff_and_readies_when_full(self):
        c=RuntimeController();c.start();now=[0.]
        e=TeamWorkflowEngine(controller=c,clock=lambda:now[0],ready_fill_only=True,ready_max_seconds=5)
        b=BattleSnapshot(hero_count=3,occupied_slots=3,unlocked_slots=7,can_afford_summon=True,
                         can_afford_upgrade=True,ready_prompt=True)
        self.assertEqual(ACTION_SUMMON_FAST,e.step("BATTLE",.99,battle=b).action)
        now[0]=60.
        self.assertEqual(ACTION_SUMMON_FAST,e.step("BATTLE",.99,battle=b).action)
        self.assertEqual(ACTION_BATTLE_READY,e.step("BATTLE",.99,battle=replace(b,occupied_slots=7)).action)

    def test_ready_fill_config_assembles(self):
        from tests.test_coop_battle_pace import config
        cfg=config({"准备阶段招满即开战":True})
        self.assertTrue(cfg.battle_pace.ready_fill_only)
        from wechat_helper.runner import _build_engine
        from wechat_helper.config import TeamMode
        c=RuntimeController();c.start()
        router=_build_engine(controller=c,config=cfg,slot_point=lambda i:(1,2),
                             progress_by_role={TeamMode.MEMBER_JOIN:None})
        self.assertTrue(router.team_engine._ready_fill_only)
        self.assertEqual(2,router.transforms_remaining)
        router.team_engine.session.transforms_used=2
        self.assertEqual(0,router.transforms_remaining)


class TransformFreshEvidenceTests(unittest.TestCase):
    def test_old_star_memory_cannot_spend_transform_and_two_fresh_frames_required(self):
        from types import SimpleNamespace
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.policy.transform_policy import TransformSettings
        r=AutomationRunner.__new__(AutomationRunner)
        r._transform=TransformSettings(min_star=2,max_star=4)
        r._merge_rules=MergeRules(main_carry="雷神")
        r._last_slots=[("妲己",3),("洛基",2),("雷神",1)]
        # 高星记忆没有本帧证据；两星有新证据，需连续两帧。
        fresh=[None,SimpleNamespace(star=2),SimpleNamespace(star=1)]
        r._record_transform_observations(r._last_slots,fresh)
        self.assertIsNone(r._pick_transform_slot())
        r._record_transform_observations(r._last_slots,fresh)
        self.assertEqual(1,r._pick_transform_slot())
        # 当前读成一星，不能继续沿用上帧两星证据。
        r._last_slots[1]=("洛基",1)
        r._record_transform_observations(r._last_slots,[None,SimpleNamespace(star=1),None])
        self.assertIsNone(r._pick_transform_slot())


class TransformEligibleGeometryTests(unittest.TestCase):
    def test_ineligible_neighbour_still_counts_as_connected(self):
        from wechat_helper.policy.transform_policy import pick_transform_slot
        slots=[("洛基",3),("洛基",1)]+[None]*9+[("妲己",3)]
        self.assertEqual(11,pick_transform_slot(slots,"雷神",min_star=2,max_star=4,
            priority=("妲己","洛基"),need_connected=("洛基",),eligible_indexes={0,11}))


class ReadyFastRecognitionTests(unittest.TestCase):
    def test_ready_fill_skips_hero_merge_and_mount_recognition(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from PIL import Image
        from tests.test_runner import SlotIdentityMemoryTests
        from wechat_helper.config import TeamMode
        from wechat_helper.board_detector import BoardSnapshot,SlotState
        r=SlotIdentityMemoryTests()._runner()
        r._engine=SimpleNamespace(ready_fill_only=True,team_mode=TeamMode.MEMBER_JOIN)
        r._board_detector=SimpleNamespace(detect=lambda *a,**k:BoardSnapshot((SlotState.OCCUPIED,)*5+(SlotState.EMPTY,)*2))
        r._star_detector=None
        r._resource_detector=SimpleNamespace(detect=lambda f:SimpleNamespace(can_afford_summon=True,
            can_afford_upgrade=True,summon_cost=100,upgrade_cost=100))
        r._battle_ready_detector=SimpleNamespace(visible=lambda f:True,waiting=lambda f:False)
        r._find_merge_pair=Mock(side_effect=AssertionError("不该进行英雄合成识别"))
        r._mount_fields=Mock(side_effect=AssertionError("准备阶段不需要坐骑识别"))
        snapshot=r._detect_battle(Image.new("RGB",(598,1116)))
        self.assertTrue(snapshot.ready_prompt)
        self.assertEqual(5,snapshot.occupied_slots)
        self.assertEqual(7,snapshot.unlocked_slots)
        self.assertIsNone(snapshot.merge_pair)
        self.assertIsNone(snapshot.transform_slot)
        r._find_merge_pair.assert_not_called()
        r._scenery_slots={0}
        r._unlock_floor.reset()
        snapshot=r._detect_battle(Image.new("RGB",(598,1116)))
        self.assertEqual(6,snapshot.unlocked_slots)
        self.assertEqual(6,r._unlock_floor.observe(None))
        r._copy_feedback=SimpleNamespace(pending=True)
        with self.assertRaises(AssertionError):
            r._detect_battle(Image.new("RGB",(598,1116)))
        r._copy_feedback=SimpleNamespace(pending=False)
        r._battle_ready_detector.visible=lambda f:False
        with self.assertRaises(AssertionError):
            r._detect_battle(Image.new("RGB",(598,1116)))
