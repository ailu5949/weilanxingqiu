# -*- coding: utf-8 -*-
"""保卫宠物入口（使用者 2026-11-30）。

「战斗过程跟合作完全一样的，只是入口不一样」「每日能获取的宠物币有上限，打满了就不打了」。

「两个都需要：开了保卫宠物就先打它，打满了再打合作」——它很快就到上限。

取材：`用户游戏截图/保卫宠物/`。**没有**以下实机截图，相应用例是合成图或缺席：
宠物币打满、三页签下「保卫宠物」亮着、队员点过准备之后、失败结算。
结算页与队员等待页各只有一张取材，没有留出集。
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tests._live_config import live_user_payload
from wechat_helper import pet_mode
from wechat_helper.config import (
    ConfigError,
    TeamMode,
    load_regions_config,
    load_runtime_config,
)
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.member_policy import ReadyButton, RecruitSnapshot
from wechat_helper.policy.team_policy import ChallengeDecision, decide_challenge
from wechat_helper.recruit_detector import RecruitDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_BACK_ARROW,
    ACTION_CLOSE_PET_BUFF,
    ACTION_JOIN_TEAM,
    ACTION_PICK_COOP_MODE,
    ACTION_PICK_PET_MODE,
    ACTION_SELECT_COOP_TAB,
    ACTION_SELECT_PET_TAB,
    ESCAPE_ACTIONS,
    TEAM_STATES,
    TeamWorkflowEngine,
)
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图" / "保卫宠物"

_PAGES = (
    ("队长空大厅_宠物币2800.png", "PET_LOBBY_EMPTY"),
    ("待匹配_宠物币未满.png", "PET_LOBBY_EMPTY"),
    ("待匹配_宠物币8640.png", "PET_LOBBY_EMPTY"),
    ("待匹配_队友已进来.png", "PET_TEAM_READY"),
    ("队员待准备_宠物币0.png", "PET_MEMBER_WAITING"),
    ("战斗结束.png", "PET_RESULT"),
)
_COIN_SHOTS = (
    "队长空大厅_宠物币2800.png", "待匹配_宠物币未满.png", "待匹配_宠物币8640.png",
    "待匹配_队友已进来.png", "队员待准备_宠物币0.png",
)


def _frame(name: str) -> Image.Image:
    with Image.open(_SHOTS / name) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


def _fill_coins(frame: Image.Image, colour=None) -> Image.Image:
    """合成「打满」：把斜杠右边的上限整块搬到斜杠左边（2800 那张）。**不是实机取材。**"""
    boxes = pet_mode.coin_glyph_boxes(frame)
    assert boxes is not None
    left_digits, limit = boxes
    box = (min(b[0] for b in limit), min(b[1] for b in limit),
           max(b[2] for b in limit), max(b[3] for b in limit))
    patch = frame.crop((box[0] - 1, box[1] - 2, box[2] + 1, box[3] + 2))
    if colour is not None:
        pixels = patch.load()
        for x in range(patch.width):
            for y in range(patch.height):
                if max(pixels[x, y]) > 170:
                    pixels[x, y] = colour
    out = frame.copy()
    slash_left = left_digits[-1][2] + 1
    start = slash_left - patch.width
    out.paste(patch, (start, box[1] - 2))
    return out


class 页面签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_宠物页面认得出(self):
        for name, state in _PAGES:
            with self.subTest(截图=name):
                self.assertEqual(state, self.classifier.classify(_frame(name)).state)

    def test_每个宠物页面都有引擎认领(self):
        for state in ("PET_LOBBY_EMPTY", "PET_TEAM_READY", "PET_MEMBER_WAITING",
                      "PET_RESULT"):
            self.assertIn(state, TEAM_STATES)

    def test_邀请框与战斗页沿用合作模式(self):
        for name, state in (("邀请弹框_推荐.png", "INVITE_DIALOG"),
                            ("邀请弹框_好友.png", "INVITE_DIALOG_FRIENDS"),
                            ("战斗_第4波.png", "BATTLE")):
            with self.subTest(截图=name):
                self.assertEqual(state, self.classifier.classify(_frame(name)).state)


class 页面翻译Tests(unittest.TestCase):
    def test_宠物玩法下翻译成合作的同类页面(self):
        cases = (
            ("PET_LOBBY_EMPTY", TeamMode.CAPTAIN_RECRUIT, "TEAM_LOBBY_EMPTY"),
            ("PET_LOBBY_EMPTY", TeamMode.MEMBER_JOIN, "COOP_IDLE"),
            ("PET_TEAM_READY", TeamMode.CAPTAIN_RECRUIT, "TEAM_READY"),
            ("PET_MEMBER_WAITING", TeamMode.MEMBER_JOIN, "MEMBER_WAITING"),
            ("PET_RESULT", TeamMode.MEMBER_JOIN, "VICTORY_RESULT"),
            ("COOP_IDLE", TeamMode.MEMBER_JOIN, pet_mode.OTHER_MODE_LOBBY),
            ("TEAM_LOBBY_EMPTY", TeamMode.CAPTAIN_RECRUIT, pet_mode.OTHER_MODE_LOBBY),
            ("TEAM_READY", TeamMode.CAPTAIN_RECRUIT, pet_mode.OTHER_MODE_TEAM),
            ("MEMBER_WAITING", TeamMode.MEMBER_JOIN, pet_mode.OTHER_MODE_TEAM),
            ("BATTLE", TeamMode.MEMBER_JOIN, "BATTLE"),
        )
        for raw, role, expected in cases:
            with self.subTest(raw=raw, role=role):
                self.assertEqual(expected, pet_mode.translate_state(raw, True, role))

    def test_合作玩法下只翻译结算页(self):
        for raw in ("COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "PET_LOBBY_EMPTY",
                    "PET_TEAM_READY", "PET_MEMBER_WAITING"):
            with self.subTest(raw=raw):
                self.assertEqual(
                    raw, pet_mode.translate_state(raw, False, TeamMode.CAPTAIN_RECRUIT))
        self.assertEqual(
            "VICTORY_RESULT",
            pet_mode.translate_state("PET_RESULT", False, TeamMode.CAPTAIN_RECRUIT))


class 宠物币Tests(unittest.TestCase):
    def test_没打满的实机图都判没满(self):
        for name in _COIN_SHOTS:
            with self.subTest(截图=name):
                self.assertIs(False, pet_mode.read_coins_full(_frame(name)))

    def test_两个数一样就是打满_合成图(self):
        full = _fill_coins(_frame("队长空大厅_宠物币2800.png"))
        self.assertIs(True, pet_mode.read_coins_full(full))

    def test_打满时左边变色也认得(self):
        """打满后左边那个数什么颜色没有截图，所以判据不许依赖颜色。"""
        for colour in ((130, 230, 80), (255, 90, 90), (240, 240, 240)):
            with self.subTest(colour=colour):
                full = _fill_coins(_frame("队长空大厅_宠物币2800.png"), colour)
                self.assertIs(True, pet_mode.read_coins_full(full))

    def test_别的页面读不出(self):
        for name in ("战斗_第4波.png", "邀请弹框_推荐.png", "保卫宠物入口-右侧点进入.png"):
            with self.subTest(截图=name):
                self.assertIsNot(True, pet_mode.read_coins_full(_frame(name)))


class 帮打上限Tests(unittest.TestCase):
    """队员帮打有每日次数上限（使用者 2026-12-18 实机 71 次）：结算页写
    「今日已帮打N次，无法获得非首通奖励」，之后再打拿不到宠物币，不该一直打。

    只有一张取材（N=71），**没有留出集**；N 是变的，模板只取后半句固定文字。
    上限本身是多少看不出，只在日志里记 N（见 `runner._check_pet_helper_cap`）。
    """

    _SAMPLE = "结算_今日已帮打71次无法获得奖励.png"

    def test_取材帧认得出(self):
        self.assertTrue(pet_mode.read_helper_cap(_frame(self._SAMPLE)))

    def test_没有这行字的结算页不算(self):
        self.assertFalse(pet_mode.read_helper_cap(_frame("战斗结束.png")))

    def test_别的宠物页面都不算(self):
        for name, _state in _PAGES:
            with self.subTest(页=name):
                self.assertFalse(pet_mode.read_helper_cap(_frame(name)))

    def test_取材帧是宠物结算页(self):
        signatures = load_page_signatures()
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        self.assertEqual(pet_mode.PET_RESULT, classifier.classify(_frame(self._SAMPLE)).state)

    def test_结算页读到上限当天改打合作(self):
        # 复用装配Tests 的 runner 搭法：结算页连续几帧，引擎记下「今日宠物币已满」。
        case = 装配Tests("test_开局先打保卫宠物")
        case.setUp()
        runner = case._runner(TeamMode.MEMBER_JOIN)
        self.assertFalse(runner._team_engine().pet_coins_full)

        case._ticks(runner, _frame(self._SAMPLE), count=6)

        self.assertTrue(runner._team_engine().pet_coins_full)

    def test_普通结算页不误判为上限(self):
        case = 装配Tests("test_开局先打保卫宠物")
        case.setUp()
        runner = case._runner(TeamMode.MEMBER_JOIN)

        case._ticks(runner, _frame("战斗结束.png"), count=6)

        self.assertFalse(runner._team_engine().pet_coins_full)

    def test_没开先打保卫宠物时不记(self):
        case = 装配Tests("test_开局先打保卫宠物")
        case.setUp()
        runner = case._runner(TeamMode.MEMBER_JOIN, pet_first=False)

        case._ticks(runner, _frame(self._SAMPLE), count=6)

        self.assertFalse(runner._team_engine().pet_coins_full)


class 按钮与大厅Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regions = pet_mode.pet_regions(load_regions_config())

    def _hit(self, action: str, x: float, y: float):
        region = self.regions[action]
        self.assertTrue(region.x < x < region.x + region.width, f"{action} 横向不含 {x}")
        self.assertTrue(region.y < y < region.y + region.height, f"{action} 纵向不含 {y}")

    def test_落点落在宠物大厅的按钮上(self):
        # 量自 620x1144 的实机截图。
        self._hit("组队邀请入口", 479 / 620, 866 / 1144)
        self._hit("挑战按钮", 331 / 620, 1075 / 1144)
        self._hit("请离按钮", 499 / 620, 985 / 1144)
        self._hit("退队按钮", 497 / 620, 983 / 1144)
        self._hit("聊天入口", 580 / 620, 627 / 1144)
        self._hit(ACTION_PICK_PET_MODE, 450 / 620, 500 / 1144)
        self._hit(ACTION_SELECT_PET_TAB, 348 / 620, 1016 / 1144)

    def test_合作模式的坐标不受影响(self):
        original = load_regions_config()
        for action in ("组队邀请入口", "挑战按钮", "请离按钮", "退队按钮", "聊天入口"):
            self.assertNotEqual(original[action], self.regions[action])
        self.assertEqual(original, load_regions_config())

    def test_队友已进来但没准备(self):
        snapshot = pet_mode.build_lobby_detector(load_regions_config()).detect(
            _frame("待匹配_队友已进来.png"))
        self.assertEqual(7, snapshot.challenge_tickets)
        self.assertTrue(snapshot.kick_button_visible)
        self.assertFalse(snapshot.invite_placeholder_visible)
        self.assertFalse(snapshot.challenge_button_enabled)
        self.assertIs(ChallengeDecision.WAIT, decide_challenge(snapshot))

    def test_空大厅读得出票数与邀请位(self):
        snapshot = pet_mode.build_lobby_detector(load_regions_config()).detect(
            _frame("队长空大厅_宠物币2800.png"))
        self.assertEqual(5, snapshot.challenge_tickets)
        self.assertTrue(snapshot.invite_placeholder_visible)
        self.assertTrue(snapshot.challenge_button_enabled)

    def test_队员的准备按钮认得出并点在按钮上(self):
        found = pet_mode.build_member_detector().detect(_frame("队员待准备_宠物币0.png"))
        self.assertIs(ReadyButton.READY, found.button)
        x, y = found.button_point
        self.assertTrue(228 / 620 < x / 598 < 436 / 620)
        self.assertTrue(1045 / 1144 < y / 1116 < 1125 / 1144)

    def test_别的页面不认成准备按钮(self):
        detector = pet_mode.build_member_detector()
        for name in ("队长空大厅_宠物币2800.png", "待匹配_队友已进来.png", "战斗_第4波.png"):
            with self.subTest(截图=name):
                self.assertIsNone(detector.detect(_frame(name)).button)


class 招募频道三页签Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = RecruitDetector.build()

    def test_实机图合作模式亮着(self):
        snapshot = self.detector.detect(_frame("招募频道_三页签_合作模式亮着.png"))
        self.assertIs(True, snapshot.coop_tab_selected)
        self.assertIs(False, snapshot.pet_tab_selected)

    def _lit(self, index: int) -> Image.Image:
        """合成图：把金黄底换到第 index 个页签（0 合作／1 宠物／2 蛇妖）。**不是实机取材。**"""
        frame = _frame("招募频道_三页签_合作模式亮着.png")
        spans = ((135, 270), (275, 408), (410, 540))
        top, bottom = 970, 1009
        grey = frame.crop((spans[2][0], top, spans[2][1], bottom))
        yellow = frame.crop((spans[0][0], top, spans[0][1], bottom))
        frame.paste(grey.resize(yellow.size), (spans[0][0], top))
        width = spans[index][1] - spans[index][0]
        frame.paste(yellow.resize((width, bottom - top)), (spans[index][0], top))
        return frame

    def test_宠物页签亮着(self):
        snapshot = self.detector.detect(self._lit(1))
        self.assertIs(False, snapshot.coop_tab_selected, "否则合作队员会抢进宠物队")
        self.assertIs(True, snapshot.pet_tab_selected)

    def test_蛇妖页签亮着两边都不是(self):
        snapshot = self.detector.detect(self._lit(2))
        self.assertIs(False, snapshot.coop_tab_selected)
        self.assertIs(False, snapshot.pet_tab_selected)


def _engine(role=TeamMode.MEMBER_JOIN, *, pet=True, today=None):
    controller = RuntimeController()
    controller.start()
    kwargs = {} if today is None else {"today": today}
    return TeamWorkflowEngine(
        controller=controller, team_mode=role, min_confidence=0.6, pet_mode=pet, **kwargs)


class 引擎Tests(unittest.TestCase):
    def test_模式选择框按玩法选卡(self):
        for role in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            with self.subTest(role=role):
                self.assertEqual(ACTION_PICK_PET_MODE,
                                 _engine(role).step("MODE_SELECT_COOP", 0.95).action)
                self.assertEqual(
                    ACTION_PICK_COOP_MODE,
                    _engine(role, pet=False).step("MODE_SELECT_COOP", 0.95).action)

    def test_停在另一种玩法的大厅就退出去(self):
        for pet, state in ((True, pet_mode.OTHER_MODE_LOBBY), (False, "PET_LOBBY_EMPTY")):
            with self.subTest(state=state):
                self.assertEqual(ACTION_BACK_ARROW,
                                 _engine(pet=pet).step(state, 0.95).action)
                self.assertEqual(ACTION_BACK_ARROW, ESCAPE_ACTIONS[state])

    def test_另一种玩法的组队页什么都不点(self):
        for state in (pet_mode.OTHER_MODE_TEAM, "PET_TEAM_READY", "PET_MEMBER_WAITING"):
            with self.subTest(state=state):
                self.assertIn(state, TEAM_STATES)
                self.assertIsNone(_engine().step(state, 0.95))

    def test_宠物队员没确认页签亮着绝不点加入(self):
        recruit = RecruitSnapshot(
            join_point=(364, 844), picker_present=True, coop_tab_selected=True,
            pet_tab_selected=None)
        action = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit).action
        self.assertEqual(ACTION_SELECT_PET_TAB, action)

    def test_宠物页签亮着才加入(self):
        recruit = RecruitSnapshot(
            join_point=(364, 844), picker_present=True, coop_tab_selected=False,
            pet_tab_selected=True)
        action = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit).action
        self.assertEqual(ACTION_JOIN_TEAM, action)

    def test_合作队员看见别的页签照旧切回合作(self):
        recruit = RecruitSnapshot(picker_present=True, join_point=(364, 844), coop_tab_selected=False,
                                  pet_tab_selected=True)
        action = _engine(pet=False).step("RECRUIT_CHANNEL", 0.95, recruit=recruit).action
        self.assertEqual(ACTION_SELECT_COOP_TAB, action)

    def test_页签来回切个不停就退出招募频道重进(self):
        """实机视频 2026-12-24：合作模式 <-> 共战蛇妖每秒切一次。保底：连切 6 次就退出重进。"""
        from wechat_helper.team_workflow import TAB_SWITCH_LIMIT
        recruit = RecruitSnapshot(picker_present=True, join_point=(364, 844),
                                  coop_tab_selected=False, pet_tab_selected=False)
        engine = _engine(pet=False)
        actions = [engine.step("RECRUIT_CHANNEL", 0.95, recruit=recruit).action
                   for _ in range(TAB_SWITCH_LIMIT)]
        self.assertEqual([ACTION_SELECT_COOP_TAB] * (TAB_SWITCH_LIMIT - 1) + [ACTION_BACK_ARROW],
                         actions)
        # 退出之后重新计数，不是每一下都退。
        self.assertEqual(ACTION_SELECT_COOP_TAB,
                         engine.step("RECRUIT_CHANNEL", 0.95, recruit=recruit).action)

    def test_切到合作之后照合作的规矩走(self):
        engine = _engine()
        engine.set_play(False, claim_double_reward=True, difficulty_layers=("彩虹1层",),
                        stamina=None)

        self.assertEqual(ACTION_PICK_COOP_MODE,
                         engine.step("MODE_SELECT_COOP", 0.95).action)
        self.assertTrue(engine._claim_double_reward)
        self.assertEqual(("彩虹1层",), engine._difficulty_layers)

    def test_打满只记当天_不挡开局(self):
        day = [datetime.date(2026, 11, 30)]
        engine = _engine(TeamMode.CAPTAIN_RECRUIT, today=lambda: day[0])
        self.assertFalse(engine.pet_coins_full)

        engine.mark_pet_coins_full()

        self.assertTrue(engine.pet_coins_full)
        self.assertFalse(engine.daily_limit_reached, "打满是转去打合作，不是停手")
        day[0] = datetime.date(2026, 12, 1)
        self.assertFalse(engine.pet_coins_full)


class _Progress:
    """一个打满／没打满的当日局数计数器。"""

    def __init__(self, completed=0, limit=10):
        self.completed, self.limit = completed, limit

    @property
    def reached_limit(self):
        return self.completed >= self.limit

    def record_completed(self):
        self.completed += 1

    def describe(self):
        return f"{self.completed}/{self.limit}"


def _play_one_battle(engine, *, switch_before_leaving=False):
    engine.step("BATTLE", 0.95)
    engine.step("VICTORY_RESULT", 0.95)
    if switch_before_leaving:
        # 最后一局打完回到宠物大厅读出打满：主循环先换玩法，引擎才看见离开结算页。
        engine.set_play(False, claim_double_reward=False, difficulty_layers=(), stamina=None)
    engine.step("TEAM_LOBBY_EMPTY", 0.95)


class 局数Tests(unittest.TestCase):
    """使用者 2026-11-30：保卫宠物打的局不算进每天局数。"""

    def _engine(self, progress, *, pet=True):
        engine = _engine(TeamMode.CAPTAIN_RECRUIT, pet=pet)
        engine.daily_progress = progress
        return engine

    def test_保卫宠物的局不记账(self):
        progress = _Progress()
        engine = self._engine(progress)
        _play_one_battle(engine)
        self.assertEqual(0, progress.completed)
        self.assertEqual(1, engine.pet_games_finished)

    def test_最后一局即使先换了玩法也不记账(self):
        progress = _Progress()
        engine = self._engine(progress)
        _play_one_battle(engine, switch_before_leaving=True)
        self.assertEqual(0, progress.completed)

    def test_合作的局照记(self):
        progress = _Progress()
        engine = self._engine(progress, pet=False)
        _play_one_battle(engine)
        self.assertEqual(1, progress.completed)
        self.assertEqual(0, engine.pet_games_finished)

    def test_局数打满不挡保卫宠物(self):
        full = _Progress(completed=10)
        self.assertFalse(self._engine(full).daily_limit_reached)
        self.assertTrue(self._engine(full, pet=False).daily_limit_reached)

    def test_合作券拦下队长也不挡保卫宠物(self):
        for pet, barred in ((True, False), (False, True)):
            with self.subTest(pet=pet):
                engine = self._engine(_Progress(), pet=pet)
                engine.bar_captain("合作券不够")
                self.assertIs(barred, engine.captain_barred)
        engine = self._engine(_Progress())
        engine.bar_captain("合作券不够")
        self.assertIsNotNone(engine.step("TEAM_LOBBY_EMPTY", 0.95))

    def test_日常任务按局数检查时仍数得到保卫宠物(self):
        from wechat_helper.engine_router import EngineRouter

        engine = self._engine(_Progress())
        router = EngineRouter.__new__(EngineRouter)
        router._team = engine
        router._daily_progress = _Progress()
        router._seen_completed = 0
        router._games_since_check = 0
        _play_one_battle(engine)

        router._sync_games()
        router._sync_games()

        self.assertEqual(1, router._games_since_check)


def _load_config(**coop):
    payload = live_user_payload()
    payload["合作模式"].update(coop)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(user_path=path)


class 配置Tests(unittest.TestCase):
    def test_缺省不打保卫宠物(self):
        self.assertFalse(_load_config().pet_first)

    def test_开关(self):
        self.assertTrue(_load_config(先打保卫宠物=True).pet_first)
        self.assertFalse(_load_config(先打保卫宠物=False).pet_first)

    def test_写错类型当场报错(self):
        with self.assertRaises(ConfigError):
            _load_config(先打保卫宠物="是")

    def test_保卫宠物必须当队长或队员(self):
        with self.assertRaises(ConfigError):
            _load_config(先打保卫宠物=True, 当队长=False, 当队员=False)


class 界面Tests(unittest.TestCase):
    def test_拨开关写进设置(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtCore import QCoreApplication, QEvent
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("没装 PySide6")
        from wechat_helper.ui.page_coop import CoopPage

        app = QApplication.instance() or QApplication([])

        from tests._live_config import write_pinned_user_config
        from wechat_helper.config_io import load_document

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        doc = load_document(write_pinned_user_config(Path(folder.name) / "用户设置.json"))
        page = CoopPage(doc, {"队长": {}, "队员": {}})
        self.addCleanup(lambda: (page.deleteLater(), QCoreApplication.sendPostedEvents(
            None, QEvent.Type.DeferredDelete), app.processEvents()))

        self.assertIn("先打保卫宠物", page.header_switches())
        self.assertNotIn("先打保卫宠物", doc.data["合作模式"], "打开页面不该改配置")
        page._switches["先打保卫宠物"].setChecked(True)
        self.assertIs(True, doc.data["合作模式"]["先打保卫宠物"])


class 装配Tests(unittest.TestCase):
    """主循环整条接线：宠物大厅 → 该点什么、点在哪；打满之后整套换回合作。"""

    def setUp(self):
        self._clock = 0.0

    def _coop_frame(self):
        path = _SHOTS.parent / "Windows图2_合作模式待机.png"
        with Image.open(path) as image:
            return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)

    def _runner(self, role=TeamMode.CAPTAIN_RECRUIT, *, pet_first=True):
        from tests.test_runner import _config
        from wechat_helper.runner import AutomationRunner

        controller = RuntimeController()
        controller.start()
        config = _config(pet_first=pet_first, team_mode=role, dry_run=True,
                         play_as_captain=role is TeamMode.CAPTAIN_RECRUIT,
                         play_as_member=role is TeamMode.MEMBER_JOIN,
                         accept_battle_invite=True, claim_double_reward=True,
                         captain_battle_limit=0, member_battle_limit=0)
        config = dataclasses.replace(
            config, daily_tasks=dataclasses.replace(config.daily_tasks, enabled=False),
            arena=dataclasses.replace(config.arena, enabled=False))
        runner = AutomationRunner.build(controller, runtime_config=config)
        runner._archive = None
        runner._unknown_capture_dir = None
        # 不看电脑上真实的窗口：否则游戏没开在最前面时执行器会暂停，结果随环境变。
        runner._executor._find_window = lambda _title: 1
        runner._executor._is_window_foreground = lambda _hwnd: True
        return runner

    def _ticks(self, runner, frame, count=5):
        start = self._clock
        self._clock = start + 1000.0 * count
        reports = [runner.tick(frame, start + 1000.0 * i) for i in range(1, count + 1)]
        return [r.intent.action for r in reports if r.intent is not None]

    def test_队长在宠物大厅点邀请_坐标是宠物的(self):
        runner = self._runner()
        actions = self._ticks(runner, _frame("队长空大厅_宠物币2800.png"))

        self.assertIn("组队邀请入口", actions)
        x, y = runner._executor._click_points["组队邀请入口"]
        self.assertAlmostEqual(479 / 620, x / 598, delta=0.04)
        self.assertAlmostEqual(866 / 1144, y / 1116, delta=0.03)

    def test_队员在宠物大厅点聊天(self):
        runner = self._runner(TeamMode.MEMBER_JOIN)
        self.assertIn("聊天入口",
                      self._ticks(runner, _frame("队长空大厅_宠物币2800.png")))

    def _assert_coop_setup(self, runner):
        for name in ("_stamina_detector", "_stamina", "_ticket_detector",
                     "_coop_ticket_detector"):
            with self.subTest(名=name):
                self.assertIsNotNone(getattr(runner, name))
        self.assertTrue(runner._engine._accept_battle_invite)
        self.assertTrue(runner._team_engine()._claim_double_reward)
        self.assertIs(runner._stamina, runner._team_engine()._stamina)
        x, _y = runner._executor._click_points["组队邀请入口"]
        regions = load_regions_config()
        left, _t, right, _b = regions["组队邀请入口"].to_pixels(598, 1116)
        self.assertEqual((left + right) // 2, x, "点击坐标要换回合作的")

    def _assert_pet_setup(self, runner):
        for name in ("_stamina_detector", "_stamina", "_ticket_detector",
                     "_coop_ticket_detector"):
            with self.subTest(名=name):
                self.assertIsNone(getattr(runner, name))
        self.assertFalse(runner._engine._accept_battle_invite)
        self.assertFalse(runner._team_engine()._claim_double_reward)
        self.assertEqual((), tuple(runner._team_engine()._difficulty_layers))

    def test_开局先打保卫宠物(self):
        self._assert_pet_setup(self._runner())

    def test_打满就退出宠物大厅改打合作_合成图(self):
        runner = self._runner()
        full = _fill_coins(_frame("队长空大厅_宠物币2800.png"))

        actions = self._ticks(runner, full)

        self.assertNotIn("组队邀请入口", actions, "打满之后不许再开宠物局")
        self.assertIn(ACTION_BACK_ARROW, actions)
        self._assert_coop_setup(runner)
        self.assertEqual(
            ACTION_PICK_COOP_MODE,
            runner._team_engine().step("MODE_SELECT_COOP", 0.95).action)

    def test_第二天回到大厅切回保卫宠物(self):
        day = [datetime.date(2026, 11, 30)]
        runner = self._runner()
        runner._team_engine()._today = lambda: day[0]
        self._ticks(runner, _fill_coins(_frame("队长空大厅_宠物币2800.png")))
        self._assert_coop_setup(runner)

        self._ticks(runner, self._coop_frame())
        self._assert_coop_setup(runner)  # 当天一直打合作

        day[0] = datetime.date(2026, 12, 1)
        actions = self._ticks(runner, self._coop_frame())

        self._assert_pet_setup(runner)
        self.assertIn(ACTION_BACK_ARROW, actions)

    def test_跨天不打断组好的队(self):
        day = [datetime.date(2026, 11, 30)]
        runner = self._runner()
        runner._team_engine()._today = lambda: day[0]
        self._ticks(runner, _fill_coins(_frame("队长空大厅_宠物币2800.png")))
        day[0] = datetime.date(2026, 12, 1)

        path = _SHOTS.parent / "Windows图5_匹配成功.png"
        with Image.open(path) as image:
            ready = image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        self._ticks(runner, ready)

        self._assert_coop_setup(runner)

    def test_打宠物时队长局数打满也不改当队员(self):
        from wechat_helper.runner import AutomationRunner  # noqa: F401

        for pet_first, expected in ((True, TeamMode.CAPTAIN_RECRUIT),
                                    (False, TeamMode.MEMBER_JOIN)):
            with self.subTest(pet_first=pet_first):
                runner = self._runner(pet_first=pet_first)
                runner._can_demote_to_member = True
                runner._team_engine()._progress_by_role = {
                    TeamMode.CAPTAIN_RECRUIT: _Progress(completed=10),
                    TeamMode.MEMBER_JOIN: _Progress(),
                }
                runner._check_role_limits("TEAM_LOBBY_EMPTY")
                self.assertIs(expected, runner._team_engine().team_mode)

    def test_没开开关从头到尾是合作(self):
        runner = self._runner(pet_first=False)

        actions = self._ticks(runner, _frame("队长空大厅_宠物币2800.png"))

        self.assertIn(ACTION_BACK_ARROW, actions)
        self._assert_coop_setup(runner)


#: 实机 2026-12-01 00:53：当天第一次进保卫宠物弹「本周Buff」，认不出 → 暂停。
#: 两张是**同一个弹框**的两次采集（使用者缩过的截图／程序自己存的现场帧），没有
#: 第二种 Buff 内容的样本。
_BUFF_SHOTS = ("本周Buff弹框.png", "本周Buff弹框_实机帧.png")


class 本周Buff弹框Tests(页面签名Tests):
    def test_宠物页面认得出(self):
        for name in _BUFF_SHOTS:
            with self.subTest(截图=name):
                result = self.classifier.classify(_frame(name))
                self.assertEqual("PET_WEEKLY_BUFF", result.state)

    def test_每个宠物页面都有引擎认领(self):
        self.assertIn("PET_WEEKLY_BUFF", TEAM_STATES)
        self.assertEqual(ACTION_CLOSE_PET_BUFF, ESCAPE_ACTIONS["PET_WEEKLY_BUFF"])

    def test_邀请框与战斗页沿用合作模式(self):
        """Buff 文字与图标每周都变：涂掉两条 Buff 还得认得出。"""
        frame = _frame(_BUFF_SHOTS[1])
        for top, bottom in ((398, 490), (530, 621)):
            frame.paste((238, 230, 220), (60, top, 525, bottom))
        self.assertEqual("PET_WEEKLY_BUFF", self.classifier.classify(frame).state)

    def test_点知道了_两条路线与两种玩法都一样(self):
        for role in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            for pet in (True, False):
                with self.subTest(role=role, pet=pet):
                    intent = _engine(role, pet=pet).step("PET_WEEKLY_BUFF", 0.95)
                    self.assertEqual(ACTION_CLOSE_PET_BUFF, intent.action)

    def test_落点在知道了按钮上(self):
        region = load_regions_config()[ACTION_CLOSE_PET_BUFF]
        # 量自 598x1116 的实机帧：按钮 x 213~399、y 813~877。
        self.assertTrue(213 / 598 < region.x + region.width / 2 < 399 / 598)
        self.assertTrue(813 / 1116 < region.y + region.height / 2 < 877 / 1116)

    def test_主循环登记了这个动作(self):
        source = (Path(__file__).resolve().parents[1] / "wechat_helper" / "runner.py")
        self.assertIn("ACTION_CLOSE_PET_BUFF,", source.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
