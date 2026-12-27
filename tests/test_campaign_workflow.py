# -*- coding: utf-8 -*-
"""自动推主线：引擎流程、配置、路由独占与装配接线。"""
from __future__ import annotations

import dataclasses
from dataclasses import replace
from pathlib import Path
import unittest
from types import SimpleNamespace

from PIL import Image

from tests._live_config import live_user_payload
from tests.test_orphan_state import _假引擎, _设置
from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.campaign_board import (
    CampaignBattle, CampaignDetector, CampaignPage, SLOT_CENTERS,
)
from wechat_helper.campaign_workflow import (
    ACTION_MAIN_DOUBLE, ACTION_MAIN_SKILL, ACTION_PET,
    ACTION_MAIN_BACK,
    ACTION_START_MAIN,
    ACTION_CHALLENGE, ACTION_CLAIM_CHEST, ACTION_CLOSE_INFO, ACTION_CLOSE_LIST, ACTION_MERGE,
    ACTION_OPEN_LEVEL, ACTION_OPEN_LIST, ACTION_REWARD_BLANK, ACTION_SUMMON, ACTION_UPGRADE,
    ACTION_VIEW, CampaignEngine, MAX_CHALLENGE_CLICKS, SUMMON_RETRY_SECONDS,
)
from wechat_helper.config import ConfigError, _parse_campaign
from wechat_helper.daily_workflow import DAILY_STATES
from wechat_helper.engine_router import EngineRouter
from wechat_helper.page_signatures import (
    AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
)
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules
from wechat_helper.policy.campaign_policy import (
    CampaignSettings, MAX_FRUITLESS_SUMMONS, NEAR4_MIN_CELLS, SkillTrigger, SlotMemory,
    campaign_merge_rules,
)
from wechat_helper.policy.skill_policy import SkillChoice
from wechat_helper.policy.transform_policy import HeroDetailSnapshot, TransformSettings
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_CLOSE_HERO_DETAIL, ACTION_PICK_HERO, ACTION_TRANSFORM,
    ACTION_REFRESH_UPGRADE, ACTION_RETURN_TO_LOBBY, ACTION_UPGRADE_CARDS, TEAM_STATES,
)

N = len(SLOT_CENTERS)
_关 = bytes(102 * 37)
_下一关 = bytes([255]) * (102 * 37)


def _盘(英雄=None, *, 空=(), 召唤=True, 强化=True):
    英雄 = 英雄 or {}
    return CampaignBattle(
        slots=tuple(英雄.get(i) for i in range(N)),
        states=tuple("occupied" if i in 英雄 else "empty" if i in 空 else "unknown" for i in range(N)),
        slot_points=SLOT_CENTERS, can_afford_summon=召唤, can_afford_upgrade=强化,
    )


class _台:
    """每一帧走过 `秒` 秒，点击默认都真的发出去了。"""

    def __init__(self, 秒=3.0, 规则=None, 优先级=(), **设置):
        self.t = 0.0
        self.秒 = 秒
        self.控 = RuntimeController()
        self.控.start()
        设置.setdefault("enabled", True)
        self.e = CampaignEngine(
            controller=self.控, settings=CampaignSettings(**设置), clock=lambda: self.t,
            merge_rules=规则, skill_priorities=优先级,
        )

    def 走(self, state, 结果=ActionOutcome.EXECUTED, **kw):
        self.t += self.秒
        i = self.e.step(state, 0.95, **kw)
        if i is not None:
            self.e.notify_result(i, 结果)
        return i

    def 名(self, state, **kw):
        i = self.走(state, **kw)
        return i and i.action

    def 打一局(self, mark=_关, 结算="DOUBLE_REWARD_CLAIMED"):
        页 = CampaignPage(level_mark=mark)
        动作 = [self.名("CAMPAIGN_LIST", page=页) for _ in range(3)]
        动作.append(self.名("CAMPAIGN_INFO", page=CampaignPage()))
        self.走("CAMPAIGN_BATTLE", battle=_盘(空=(0,)))
        self.走(结算, result=SimpleNamespace(back_point=(300, 1000)))
        return 动作


class 变身术Tests(unittest.TestCase):
    """使用者 2026-12-27：主线里 3 星非主C 要用变身术（原先主线根本不变身）。"""

    def _台(self, 次数=2, **规则):
        台 = _台(规则=MergeRules(main_carry="白蛇", **规则))
        台.e._transform = TransformSettings(per_battle=次数, max_star=4, min_star=3)
        return 台

    def _盘(self, 按钮=None):
        盘 = _盘({0: ("白蛇", 3), 1: ("死亡骑士", 3), 2: ("妲己", 1)}, 召唤=False, 强化=False)
        return replace(盘, transform_point=按钮)

    def test_三星非主C_连读两帧才点它_再点变身术按钮(self):
        台 = self._台()
        self.assertIsNone(台.走("CAMPAIGN_BATTLE", battle=self._盘()))
        点 = 台.走("CAMPAIGN_BATTLE", battle=self._盘())
        self.assertEqual((ACTION_PICK_HERO, SLOT_CENTERS[1]), (点.action, 点.point))
        变 = 台.走("HERO_DETAIL", detail=HeroDetailSnapshot((300, 700)))
        self.assertEqual((ACTION_TRANSFORM, (300, 700)), (变.action, 变.point))
        self.assertEqual(1, 台.e.transforms_used)

    def test_页面仍认成战斗页时_用战斗页上找到的按钮(self):
        台 = self._台()
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        变 = 台.走("CAMPAIGN_BATTLE", battle=self._盘(按钮=(300, 700)))
        self.assertEqual(ACTION_TRANSFORM, 变.action)

    def test_面板一直没出来_再试一次后放弃这一局(self):
        台 = self._台()
        动作 = [台.名("CAMPAIGN_BATTLE", battle=self._盘()) for _ in range(30)]
        self.assertEqual(2, 动作.count(ACTION_PICK_HERO))

    def test_面板上找不到按钮就关掉并放弃(self):
        台 = self._台()
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        动作 = [台.名("HERO_DETAIL", detail=HeroDetailSnapshot(None)) for _ in range(3)]
        self.assertEqual(ACTION_CLOSE_HERO_DETAIL, 动作[-1])

    def test_点了英雄后页面认不出_点空白关面板(self):
        台 = self._台()
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        动作 = [台.名("UNKNOWN") for _ in range(2)]
        self.assertEqual([None, ACTION_CLOSE_HERO_DETAIL], 动作)

    def test_次数为零不点(self):
        台 = self._台(次数=0)
        动作 = [台.名("CAMPAIGN_BATTLE", battle=self._盘()) for _ in range(3)]
        self.assertNotIn(ACTION_PICK_HERO, 动作)


class 主线英雄详情页Tests(unittest.TestCase):
    """面板半透明，背后的关卡名透上来，原来的上边框锚点对不上（2026-12-27 实机）。"""

    def test_主线的详情页认得出_按钮也找得到(self):
        from wechat_helper.transform_detector import TransformButtonDetector

        帧 = Image.open(Path(__file__).resolve().parents[1]
                        / "用户游戏截图/历史关卡/英雄详情_472_变身术.png").convert("RGB")
        全部 = load_page_signatures()
        结果 = AnchorPageClassifier(全部, build_anchor_matcher(全部)).classify(帧)
        self.assertEqual("HERO_DETAIL", 结果.state)
        self.assertIsNotNone(TransformButtonDetector.build().detect(帧).button_point)


class 推主线Tests(unittest.TestCase):
    def _台(self, **设置):
        return _台(mode="主线", **设置)

    def _打一局(self, 台, 结算="VICTORY_RESULT"):
        self.assertEqual(ACTION_START_MAIN, 台.名("HOME", page=CampaignPage(stamina=750)))
        台.走("CAMPAIGN_BATTLE", battle=_盘(空=(0,)))
        台.走(结算, result=SimpleNamespace(back_point=(300, 1000)))

    def test_首页直接开始挑战_打到局数上限停(self):
        台 = self._台(max_battles=2)
        self._打一局(台)
        self._打一局(台)
        self.assertIsNone(台.走("HOME", page=CampaignPage(stamina=750)))
        self.assertTrue(台.e.done)

    def test_体力不够就不点(self):
        台 = self._台()
        self.assertIsNone(台.走("HOME", page=CampaignPage(stamina=9)))
        self.assertTrue(台.e.done)

    def test_体力读不出照点_点几下进不去就停(self):
        台 = self._台()
        动作 = [台.名("HOME", page=CampaignPage()) for _ in range(6)]
        self.assertEqual([ACTION_START_MAIN] * 4, 动作[:4])
        self.assertTrue(台.e.done)

    def test_连着输到上限停_赢一局重新数(self):
        台 = self._台(attempts_per_level=2)
        self._打一局(台, "FAILURE_RESULT")
        self._打一局(台, "VICTORY_RESULT")
        self._打一局(台, "FAILURE_RESULT")
        self._打一局(台, "FAILURE_RESULT")
        self.assertIsNone(台.走("HOME", page=CampaignPage(stamina=750)))
        self.assertTrue(台.e.done)

    def test_误开着选关列表先关掉(self):
        台 = self._台()
        self.assertEqual(ACTION_CLOSE_LIST, 台.名("CAMPAIGN_LIST", page=CampaignPage()))


class 分段节奏接线Tests(unittest.TestCase):
    def test_主C三星后以强化为主(self):
        from wechat_helper.policy.spend_policy import SpendPacer
        台 = _台(规则=MergeRules(main_carry="白蛇"))
        台.e._spend = SpendPacer(clock=lambda: 台.t)
        盘 = _盘({i: ("白蛇" if i == 0 else "天使", 3 if i == 0 else 4) for i in range(7)}, 空=(7,))
        动作 = [台.名("CAMPAIGN_BATTLE", battle=盘) for _ in range(8)]
        self.assertEqual(([ACTION_UPGRADE] * 3 + [ACTION_SUMMON]) * 2, 动作)


class 主C在场先强化接线Tests(unittest.TestCase):
    def test_一星主C在场也先强化_不在场照旧招(self):
        from wechat_helper.policy.spend_policy import SpendPacer, SpendSettings
        for 英雄, 期望 in (("白蛇", ACTION_UPGRADE), ("天使", ACTION_SUMMON)):
            with self.subTest(英雄):
                台 = _台(规则=MergeRules(main_carry="白蛇"))
                台.e._spend = SpendPacer(SpendSettings(opening_summons=5), clock=lambda: 台.t)
                盘 = _盘({0: (英雄, 1)}, 空=(7,))
                动作 = [台.名("CAMPAIGN_BATTLE", battle=盘) for _ in range(6)]
                self.assertEqual([ACTION_SUMMON] * 5 + [期望], 动作)


class 主线结算Tests(unittest.TestCase):
    _页 = CampaignPage(back_point=(425, 1028), double_point=(193, 1026))

    def _打完(self, 结算, **kw):
        kw.setdefault("claim_double", True)
        台 = _台(mode="主线", **kw)
        台.e._ad_member = True
        台.名("HOME", page=CampaignPage(stamina=750))
        台.走("CAMPAIGN_BATTLE", battle=_盘(空=(0,)))
        # 进页那一帧奖励还在滚，不点。
        assert 台.走(结算, page=self._页) is None
        return 台, 台.走(结算, page=self._页)

    def test_输了直接返回并记一次(self):
        台, i = self._打完("MAIN_DEFEAT", attempts_per_level=1, claim_double=False)
        self.assertEqual((ACTION_MAIN_BACK, (425, 1028)), (i.action, i.point))
        self.assertIsNone(台.走("HOME", page=CampaignPage(stamina=750)))
        self.assertTrue(台.e.done)

    def test_赢了先领一次双倍_关弹框后返回(self):
        台, i = self._打完("MAIN_VICTORY")
        self.assertEqual(ACTION_MAIN_DOUBLE, i.action)
        self.assertEqual(ACTION_REWARD_BLANK, 台.名("MINE_PURCHASE_REWARD"))
        台.走("MAIN_VICTORY", page=self._页)  # 回到结算页同样先等一下
        self.assertEqual(ACTION_MAIN_BACK, 台.名("MAIN_VICTORY", page=self._页))


    def test_输了也领双倍(self):
        _, i = self._打完("MAIN_DEFEAT")
        self.assertEqual(ACTION_MAIN_DOUBLE, i.action)

    def test_没开开关或不是广告会员就不领(self):
        _, i = self._打完("MAIN_VICTORY", claim_double=False)
        self.assertEqual(ACTION_MAIN_BACK, i.action)
        台 = _台(mode="主线", claim_double=True)
        台.走("MAIN_VICTORY", page=self._页)
        self.assertEqual(ACTION_MAIN_BACK, 台.名("MAIN_VICTORY", page=self._页))


    def test_返回按钮找不着_过一阵点固定位置(self):
        台 = _台(mode="主线")
        意图 = [台.走("MAIN_DEFEAT", page=CampaignPage()) for _ in range(5)]
        self.assertIsNone(意图[1])
        self.assertEqual(ACTION_RETURN_TO_LOBBY, 意图[-1].action)

    def test_迷宫打怪的胜利页同版式_找得到返回_没有双倍(self):
        path = Path(__file__).resolve().parents[1] / "用户游戏截图" / "迷宫寻宝" / "32_战斗30秒后.png"
        with Image.open(path) as image:
            page = CampaignDetector.build().page(image.convert("RGB"), "MAIN_VICTORY")
        self.assertIsNotNone(page.back_point)
        self.assertIsNone(page.double_point)


class 机关与宠物Tests(unittest.TestCase):
    def _放(self, 帧数=2, 秒=4.0, **设置):
        台 = _台(秒=秒, **设置.pop("台", {}))
        盘 = replace(_盘(召唤=False, 强化=False), **{"wave": 1, **设置})
        return 台, [台.走("CAMPAIGN_BATTLE", battle=盘) for _ in range(帧数)]

    def test_按波次放时钟_一帧不算数(self):
        _, (一, 二) = self._放(台={"clock": SkillTrigger("按波次", 3)}, wave=3, clock_point=(49, 693))
        self.assertIsNone(一)
        self.assertEqual((ACTION_MAIN_SKILL, (49, 693)), (二.action, 二.point))

    def test_波次没到或读不出不放(self):
        for wave in (2, None):
            _, 意图 = self._放(台={"fire": SkillTrigger("按波次", 3)}, wave=wave, fire_point=(49, 781))
            self.assertEqual([None, None], 意图)

    def test_波次读不出时怪物再多也不放(self):
        _, 意图 = self._放(台={"fire": SkillTrigger("怪物靠近城墙4格")}, wave=None, monsters4=15,
                         fire_point=(49, 781))
        self.assertEqual([None, None], 意图)

    def test_保底_整局读不出波次就按开打时间估(self):
        """使用者 2026-12-28：要个保底。开打 60 秒还一次没读到，每 25 秒算一波。"""
        _, 意图 = self._放(秒=40.0, 帧数=4, 台={"pet_wave": 4}, wave=None,
                         pet_name="仙人天降", pet_point=(548, 778))
        # 进帧时刻是开打后 0、40、80、120 秒：估成第 -、-、4、5 波，连着两帧够了才放。
        self.assertEqual([None, None, None, ACTION_PET], [i and i.action for i in 意图])

    def test_保底_读到过波次就不再估(self):
        台 = _台(秒=100.0, pet_wave=4)
        盘 = replace(_盘(召唤=False, 强化=False), pet_name="仙人天降", pet_point=(548, 778))
        意图 = [台.走("CAMPAIGN_BATTLE", battle=replace(盘, wave=w)) for w in (2, None, None, None)]
        self.assertEqual([None] * 4, 意图)

    def test_怪物靠近才放爆燃(self):
        规则 = {"fire": SkillTrigger("怪物靠近城墙4格")}
        _, 意图 = self._放(台=规则, monsters4=3, fire_point=(49, 781))
        self.assertEqual([None, None], 意图)
        _, 意图 = self._放(台=规则, monsters4=4, fire_point=(49, 781))
        self.assertEqual(ACTION_MAIN_SKILL, 意图[1].action)

    def test_八格看的是八格内的数(self):
        _, 意图 = self._放(台={"fire": SkillTrigger("怪物靠近城墙8格")}, monsters8=5, fire_point=(49, 781))
        self.assertEqual(ACTION_MAIN_SKILL, 意图[1].action)

    def test_宠物到波次后露一个放一个_同一个最多点三下(self):
        _, 意图 = self._放(帧数=6, 台={"pet_wave": 3}, wave=3, pet_name="雄鹦出击", pet_point=(549, 780))
        self.assertEqual([None, ACTION_PET, ACTION_PET, ACTION_PET, None, None],
                         [i and i.action for i in 意图])

    def test_缺省什么都不放(self):
        _, 意图 = self._放(wave=9, monsters4=20, monsters8=20,
                         clock_point=(49, 693), fire_point=(49, 781), pet_point=(549, 780), pet_name="x")
        self.assertEqual([None, None], 意图)


class 主线画面读数Tests(unittest.TestCase):
    def test_实机帧读出机关宠物波次与怪物(self):
        root = Path(__file__).resolve().parents[1] / "用户游戏截图" / "历史关卡"
        检测 = CampaignDetector.build()

        def 读(name):
            with Image.open(root / name) as image:
                return 检测.battle(image.convert("RGB"))

        开局 = 读("主线战斗_472_第2波.png")
        self.assertEqual(2, 开局.wave)
        self.assertEqual("雄鹦出击", 开局.pet_name)
        self.assertLess(abs(开局.pet_point[1] - 780), 20)
        self.assertEqual(((49, 693), (49, 781)), (开局.clock_point, 开局.fire_point))
        self.assertLess(开局.monsters4, NEAR4_MIN_CELLS)
        压城 = 读("主线战斗_472_第6波压城.png")
        self.assertEqual(6, 压城.wave)
        self.assertIsNone(压城.fire_point)  # 冷却中
        self.assertGreaterEqual(压城.monsters4, NEAR4_MIN_CELLS)


class 带词缀的详情页Tests(unittest.TestCase):
    """实机 362 关：多一行关卡词缀，弹窗高一截，原先认不出、卡在这一页。"""

    def test_认得出且挑战和宝箱跟着下移(self):
        root = Path(__file__).resolve().parents[1] / "用户游戏截图"
        sigs = load_page_signatures()
        分类 = AnchorPageClassifier(sigs, build_anchor_matcher(sigs, screenshot_root=root))
        with Image.open(root / "历史关卡" / "关卡详情_362_带词缀.png") as image:
            frame = image.convert("RGB")
        self.assertEqual("CAMPAIGN_INFO", 分类.classify(frame).state)
        page = CampaignDetector.build().page(frame, "CAMPAIGN_INFO")
        self.assertLess(abs(page.challenge_point[1] - 886), 6)
        self.assertEqual((), page.chest_points)  # 两个已领（绿勾），第三个没到手


class 首页体力Tests(unittest.TestCase):
    def test_从实机首页读出体力(self):
        from pathlib import Path
        from PIL import Image
        from wechat_helper.campaign_board import CampaignDetector
        root = Path(__file__).resolve().parents[1]
        with Image.open(root / "用户游戏截图" / "历史关卡" / "首页_472_体力750.png") as image:
            page = CampaignDetector.build().page(image.convert("RGB"), "HOME")
        self.assertEqual(750, page.stamina)


class 流程Tests(unittest.TestCase):
    def test_从首页点进列表_优先用现找的位置(self):
        台 = _台()
        i = 台.走("HOME", page=CampaignPage(entry_point=(194, 309)))
        self.assertEqual((ACTION_OPEN_LIST, ActionKind.CLICK_AT, (194, 309)), (i.action, i.kind, i.point))
        self.assertIs(ActionKind.CLICK, 台.走("HOME", page=CampaignPage()).kind)

    def test_每次进列表都先点查看再点第一行再挑战(self):
        台 = _台()
        for _ in range(2):
            self.assertEqual(
                [ACTION_VIEW, ACTION_VIEW, ACTION_OPEN_LEVEL, ACTION_CHALLENGE], 台.打一局())

    def test_有红点的宝箱先领完才点关卡(self):
        台 = _台()
        台.走("CAMPAIGN_LIST"), 台.走("CAMPAIGN_LIST")
        i = 台.走("CAMPAIGN_LIST", page=CampaignPage(chest_points=((487, 360),)))
        self.assertEqual((ACTION_CLAIM_CHEST, (487, 360)), (i.action, i.point))
        self.assertEqual(ACTION_REWARD_BLANK, 台.名("CAMPAIGN_REWARD"))

    def test_在详情页领完奖回列表重新找关_不接着打这一关(self):
        台 = _台()
        for _ in range(3):
            台.走("CAMPAIGN_LIST", page=CampaignPage(level_mark=_关))
        self.assertEqual(ACTION_CLAIM_CHEST, 台.名("CAMPAIGN_INFO", page=CampaignPage(chest_points=((145, 701),))))
        台.走("CAMPAIGN_REWARD")
        self.assertEqual(ACTION_CLOSE_INFO, 台.名("CAMPAIGN_INFO", page=CampaignPage()))

    def test_一上来就停在详情页_先关掉_不知道是哪一关(self):
        self.assertEqual(ACTION_CLOSE_INFO, _台().名("CAMPAIGN_INFO", page=CampaignPage()))

    def test_结算页点现找的返回(self):
        i = _台().走("DOUBLE_REWARD_CLAIMED", result=SimpleNamespace(back_point=(299, 998)))
        self.assertEqual((ACTION_RETURN_TO_LOBBY, (299, 998)), (i.action, i.point))


class 停手Tests(unittest.TestCase):
    def test_同一关打满次数就停(self):
        台 = _台(attempts_per_level=2)
        台.打一局(), 台.打一局(结算="FAILURE_RESULT")
        动作 = [台.名("CAMPAIGN_LIST", page=CampaignPage(level_mark=_关)) for _ in range(3)]
        self.assertEqual(ACTION_CLOSE_LIST, 动作[-1])
        self.assertTrue(台.e.done)

    def test_换了关就重新数(self):
        台 = _台(attempts_per_level=1)
        for mark in (_关, _下一关, _关):
            台.打一局(mark)
        self.assertFalse(台.e.done)

    def test_打满局数就停(self):
        台 = _台(max_battles=1)
        台.打一局()
        for _ in range(3):
            台.走("CAMPAIGN_LIST", page=CampaignPage(level_mark=_下一关))
        self.assertTrue(台.e.done)

    def test_点挑战进不去就停_多半没体力(self):
        台 = _台()
        for _ in range(3):
            台.走("CAMPAIGN_LIST", page=CampaignPage(level_mark=_关))
        动作 = [台.名("CAMPAIGN_INFO", page=CampaignPage()) for _ in range(MAX_CHALLENGE_CLICKS + 1)]
        self.assertEqual([ACTION_CHALLENGE] * MAX_CHALLENGE_CLICKS + [ACTION_CLOSE_INFO], 动作)
        self.assertTrue(台.e.done)

    def test_没发出去的点击不计数(self):
        台 = _台()
        for _ in range(3):
            台.走("CAMPAIGN_LIST", page=CampaignPage(level_mark=_关))
        for _ in range(MAX_CHALLENGE_CLICKS * 2):
            台.走("CAMPAIGN_INFO", ActionOutcome.REJECTED_COOLDOWN, page=CampaignPage())
        self.assertFalse(台.e.done)

    def test_认不出太久就暂停_中途蹦一帧不算(self):
        台 = _台(秒=5)
        台.走("UNKNOWN"), 台.走("CAMPAIGN_LIST")
        self.assertIs(RuntimeState.RUNNING, 台.控.state)
        for _ in range(8):
            台.走("UNKNOWN")
        self.assertIs(RuntimeState.PAUSED, 台.控.state)


class 战斗Tests(unittest.TestCase):
    def test_有同星对子先合成_坐标是那两格(self):
        i = _台().走("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1), 3: ("甲", 1), 5: ("甲", 2)}, 空=(1,)))
        self.assertEqual(ActionKind.DRAG, i.kind)
        self.assertEqual({SLOT_CENTERS[0], SLOT_CENTERS[3]}, {i.drag_from, i.drag_to})

    def test_没得合先召唤_招不起才强化(self):
        台 = _台()
        self.assertEqual(ACTION_SUMMON, 台.名("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1)}, 空=(1,))))
        self.assertEqual(ACTION_UPGRADE, 台.名("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1)}, 空=(1,), 召唤=False)))
        self.assertIsNone(台.名("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1)}, 召唤=False, 强化=False)))

    def test_没招满下限时攒钱召唤不去强化(self):
        台 = _台(规则=MergeRules(min_heroes_on_board=5))
        self.assertIsNone(台.名("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1)}, 空=(1,), 召唤=False)))

    def test_招了几下没多出人就转强化_隔一阵再试一下(self):
        台 = _台(秒=2)
        盘 = _盘({i: (f"英雄{i}", 1) for i in range(7)})
        动作 = [台.名("CAMPAIGN_BATTLE", battle=盘) for _ in range(MAX_FRUITLESS_SUMMONS + 2)]
        self.assertEqual([ACTION_SUMMON] * MAX_FRUITLESS_SUMMONS + [ACTION_UPGRADE] * 2, 动作)
        台.t += SUMMON_RETRY_SECONDS
        self.assertEqual(ACTION_SUMMON, 台.名("CAMPAIGN_BATTLE", battle=盘))
        self.assertEqual(ACTION_UPGRADE, 台.名("CAMPAIGN_BATTLE", battle=盘))

    def test_露出空格就接着召唤(self):
        台 = _台(秒=2)
        七个 = {i: (f"英雄{i}", 1) for i in range(7)}
        for _ in range(MAX_FRUITLESS_SUMMONS + 1):
            台.走("CAMPAIGN_BATTLE", battle=_盘(七个))
        self.assertEqual(ACTION_SUMMON, 台.名("CAMPAIGN_BATTLE", battle=_盘(七个, 空=(9,))))

    def test_合成成功后把两格的旧记忆丢掉(self):
        台 = _台()
        i = 台.走("CAMPAIGN_BATTLE", battle=_盘({0: ("甲", 1), 3: ("甲", 1), 5: ("甲", 2)}, 空=(1,)))
        self.assertEqual(ACTION_MERGE, i.action)
        源, 标 = SLOT_CENTERS.index(i.drag_from), SLOT_CENTERS.index(i.drag_to)
        # 合出来的那一格先被光效盖着：不许拿旧的「甲1星」再去配对。
        for _ in range(4):
            i = 台.走("CAMPAIGN_BATTLE", battle=_盘({5: ("甲", 2)}, 空=(源, 1)))
            self.assertNotEqual(ACTION_MERGE, i and i.action)
        self.assertIsNone(台.e._slots[标])

    def test_被特效盖住几帧沿用_露出空台座就清掉(self):
        m = SlotMemory(1)
        m.update([("甲", 2)], ["occupied"])
        self.assertEqual((("甲", 2),), m.update([None], ["unknown"]))
        self.assertEqual((("甲", 2),), m.update([("甲", None)], ["occupied"]))
        self.assertEqual((None,), m.update([None], ["empty"]))
        m.update([("甲", 2)], ["occupied"])
        for _ in range(SlotMemory.MAX_AGE + 1):
            尾 = m.update([None], ["unknown"])
        self.assertEqual((None,), 尾)

    def test_合成规则沿用合作的_只去掉需要相连(self):
        规则 = MergeRules(heroes={"甲": HeroMergeRule(max_star=2, need_connected=True)}, min_heroes_on_board=4)
        新 = campaign_merge_rules(规则)
        self.assertEqual(4, 新.min_heroes_on_board)
        self.assertEqual(dataclasses.replace(规则.heroes["甲"], need_connected=False), 新.heroes["甲"])


class 选卡Tests(unittest.TestCase):
    def test_按给的优先级选(self):
        from wechat_helper.policy.skill_policy import parse_skill_priorities

        优先 = parse_skill_priorities(["丙_甲", "乙_甲"])
        卡 = [SkillChoice("别的", "甲", 0), SkillChoice("乙", "甲", 1), SkillChoice("丙", "甲", 2)]
        self.assertEqual(ACTION_UPGRADE_CARDS[2], _台(优先级=优先).名("UPGRADE_SELECTION", cards=卡))

    def test_都不想要就刷新一次_满星面板不刷(self):
        from wechat_helper.policy.skill_policy import parse_skill_priorities

        优先 = parse_skill_priorities(["丙_甲"])
        卡 = [SkillChoice(f"别的{i}", "甲", i) for i in range(3)]
        台 = _台(优先级=优先)
        self.assertEqual(ACTION_REFRESH_UPGRADE, 台.名("UPGRADE_SELECTION", cards=卡))
        self.assertIn(台.名("UPGRADE_SELECTION", cards=卡), ACTION_UPGRADE_CARDS)
        self.assertIn(_台(优先级=优先).名("UPGRADE_BONUS_SELECTION", cards=卡), ACTION_UPGRADE_CARDS)


class 配置Tests(unittest.TestCase):
    _全 = {"启用": True, "每关最多打几次": 4, "最多打几局": 7}

    def test_没写就是关(self):
        self.assertFalse(_parse_campaign(None).enabled)

    def test_读得进来(self):
        self.assertEqual(CampaignSettings(True, 4, 7), _parse_campaign({**self._全, "说明": ["x"]}))

    def test_使用方案缺省跟随合作模式_也可指定角色(self):
        self.assertEqual("", _parse_campaign(self._全).scheme_role)
        self.assertEqual("", _parse_campaign({**self._全, "使用方案": "跟随合作模式"}).scheme_role)
        for 角色 in ("队长", "队员"):
            self.assertEqual(角色, _parse_campaign({**self._全, "使用方案": 角色}).scheme_role)
        with self.assertRaises(ConfigError):
            _parse_campaign({**self._全, "使用方案": "别的"})

    def test_写错当场报(self):
        for 坏 in ({"启用": True}, {**self._全, "每关最多打几次": 0}, {**self._全, "最多打几局": True},
                  {**self._全, "启用": 1}, {**self._全, "多的": 1}, []):
            with self.subTest(坏=坏), self.assertRaises(ConfigError):
                _parse_campaign(坏)

    def test_隔离层把这一节钉掉(self):
        self.assertNotIn("历史关卡", live_user_payload())


def _路由(*, coop=True, daily=False, **设置):
    控 = RuntimeController()
    控.start()
    钟 = SimpleNamespace(t=0.0)

    def clock():
        钟.t += 3.0
        return 钟.t

    设置.setdefault("enabled", True)
    camp = CampaignEngine(controller=控, settings=CampaignSettings(**设置), clock=clock)
    team = _假引擎("队伍", TEAM_STATES)
    r = EngineRouter(
        team_engine=team, daily_engine=_假引擎("日常", DAILY_STATES), settings=_设置(enabled=daily),
        coop_enabled=coop, campaign_engine=camp, clock=clock, controller=控,
    )
    return r, camp, team, 控


class 路由Tests(unittest.TestCase):
    def _意图对得上(self, r, i):
        self.assertEqual((i.state, i.state_version), (r.current_state, r.state_version))

    def test_开着时首页去推主线_并收得到回填(self):
        r, camp, team, _ = _路由()
        i = r.step("HOME", 0.95)
        self.assertEqual(ACTION_OPEN_LIST, i.action)
        self._意图对得上(r, i)
        r.notify_result(i, ActionOutcome.EXECUTED)
        self.assertEqual(1, camp._clicks[ACTION_OPEN_LIST])
        self.assertEqual([], team.回填)

    def test_停在别的页面先退出来_那一下不回填给别人(self):
        r, _, team, _ = _路由()
        i = r.step("COOP_IDLE", 0.95)
        self.assertEqual("左下返回箭头", i.action)
        self._意图对得上(r, i)
        r.notify_result(i, ActionOutcome.EXECUTED)
        self.assertEqual([], team.回填)

    def test_正打着合作就让合作引擎打完(self):
        r, _, team, _ = _路由()
        for state in ("BATTLE", "UPGRADE_SELECTION", "VICTORY_RESULT"):
            i = r.step(state, 0.95)
            self.assertEqual("队伍的动作", i.action)
            self._意图对得上(r, i)
            r.notify_result(i, ActionOutcome.EXECUTED)
        self.assertEqual(3, len(team.回填))

    def test_主线局里的选卡归主线(self):
        r, _, team, _ = _路由()
        r.step("CAMPAIGN_BATTLE", 0.95, campaign_battle=_盘(空=(0,)))
        r.step("UPGRADE_SELECTION", 0.95, None, [SkillChoice("a", "b", 0)])
        self.assertEqual([], team.看过)

    def test_没开时完全不插手_但自己的弹窗会关掉(self):
        r, _, team, _ = _路由(enabled=False)
        self.assertEqual("队伍的动作", r.step("COOP_IDLE", 0.95).action)
        self.assertEqual(ACTION_CLOSE_LIST, r.step("CAMPAIGN_LIST", 0.95).action)

    def test_停下后合作接着跑(self):
        r, camp, team, 控 = _路由()
        camp.done = True
        self.assertEqual("队伍的动作", r.step("COOP_IDLE", 0.95).action)
        self.assertIs(RuntimeState.RUNNING, 控.state)

    def test_只开了主线_停下就暂停并说明(self):
        r, camp, _, 控 = _路由(coop=False)
        camp.done = True
        self.assertIsNone(r.step("HOME", 0.95))
        self.assertIs(RuntimeState.PAUSED, 控.state)
        self.assertEqual("pause_campaign_done", 控.last_action)
        self.assertFalse(camp.done, "再按一次开始就重新推")


class 装配Tests(unittest.TestCase):
    def test_技能优先级与合成规则取合作当前那份方案(self):
        from tests.test_runner import _config
        from wechat_helper.runner import AutomationRunner

        config = _config(campaign=CampaignSettings(enabled=True))
        runner = AutomationRunner.build(RuntimeController(), runtime_config=config)
        camp = runner._engine.campaign_engine
        self.assertTrue(camp.active)
        self.assertEqual(tuple(config.roles[config.active_role].skill_priorities), camp.skill_priorities)
        self.assertEqual(campaign_merge_rules(config.merge_rules), camp.merge_rules)
        self.assertIsNotNone(runner._campaign_detector)

    def test_指定了角色就取那个角色的方案(self):
        from dataclasses import replace

        from tests.test_runner import _config
        from wechat_helper.runner import AutomationRunner

        config = _config(campaign=CampaignSettings(enabled=True))
        other = "队长" if config.active_role == "队员" else "队员"
        roles = dict(config.roles)
        roles[other] = replace(
            roles[other], skill_priorities=roles[other].skill_priorities[:1],
            merge_rules=replace(roles[other].merge_rules, min_heroes_on_board=3),
        )
        config = replace(config, roles=roles,
                         campaign=CampaignSettings(enabled=True, scheme_role=other))
        camp = AutomationRunner.build(
            RuntimeController(), runtime_config=config)._engine.campaign_engine
        self.assertEqual(tuple(roles[other].skill_priorities), camp.skill_priorities)
        self.assertEqual(3, camp.merge_rules.min_heroes_on_board)


if __name__ == "__main__":
    unittest.main()
