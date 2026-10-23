# -*- coding: utf-8 -*-
"""游戏更新后多出来的那一步：「模式选择」弹框。

实机 2026-09-11 使用者报：领地页上的两个入口点下去**不再直接进页面**，而是先
弹一个「模式选择」框，左右两张卡：

- 点领地左上角那座斗兽场（现在叫「巅峰决斗」）→ 左「竞技场」／右「巅峰决斗」，
  **点左侧的竞技场**才是原来领竞技币的那一页（`ARENA`）；
- 点「合作模式」入口 → 左「合作模式」／右「保卫宠物」，**点左侧的合作模式**
  才是原来的合作挑战待机页（`COOP_IDLE`）。

## 两个框分成两个状态

两个框共用标题「模式选择」与底部「点击空白处关闭」，**唯一的区分度是卡片名**。
合成一个状态的话「点左侧那张」对两边碰巧都对，但那是巧合：日常任务在合作模式
那个框上点左侧，等于替人进了合作模式；合作模式引擎在竞技场那个框上点左侧，
等于进了一页它不认得的页面。分开之后每台引擎只点它想去的那张，别的一律关掉。

## 两台引擎都认领两个框

返回键从 `ARENA`／`COOP_IDLE` 退出来会落在哪一页，**手上没有截图能证明**
（可能直接回领地，也可能退回这个框）。所以两台引擎在两个框上都要给出下一步：
认领了却返回 None 就是「认得出、没人管」的静默黑洞（见 `test_orphan_state`），
绕道回来卡在框上一动不动。

## 右侧那张卡刻意不当必中锚点

`min_anchor_hits` 取 2（标题 + 任一张卡名）：右侧是另一种玩法，这种位置最容易
随活动轮换。左侧卡名两个框各不相同，单独就分得开两个框。
"""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import (
    ClaimSettings,
    DailyTaskSettings,
    MineSettings,
    TeamMode,
    load_regions_config,
)
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    ACTION_CLAIM_ARENA_COIN,
    ACTION_CLOSE_ARENA_REWARD,
    ACTION_CLOSE_MODE_SELECT,
    ACTION_ENTER_ARENA,
    ACTION_ENTER_MINE,
    ACTION_PICK_ARENA_MODE,
    DAILY_STATES,
    ESCAPE_ACTIONS as DAILY_ESCAPES,
    MAX_ARENA_ACTIONS,
    DailyTaskEngine,
)
from wechat_helper.engine_router import EngineRouter
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.mine_policy import MineBadge
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_ENTER_COOP_MODE,
    ACTION_PICK_COOP_MODE,
    ESCAPE_ACTIONS as TEAM_ESCAPES,
    TEAM_STATES,
    TeamWorkflowEngine,
)

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"
_ARENA_SHOT = "模式选择/点巅峰决斗后弹出，点左侧竞技场.png"
_COOP_SHOT = "模式选择/点合作模式后弹出，点左侧合作模式.png"
_PET_ENTRY_SHOT = "保卫宠物/保卫宠物入口-右侧点进入.png"
_MODE_STATES = ("MODE_SELECT_ARENA", "MODE_SELECT_COOP")


def _centre(region) -> tuple[float, float]:
    return region.x + region.width / 2, region.y + region.height / 2


def _open(relative: str) -> Image.Image:
    with Image.open(_SHOTS / relative) as image:
        return image.convert("RGB")


# ------------------------------------------------------------------ 页面签名


class 模式选择页面签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            cls.signatures, build_anchor_matcher(cls.signatures)
        )

    def _state(self, image: Image.Image) -> str:
        return self.classifier.classify(image).state

    def test_竞技场那个框(self):
        self.assertEqual("MODE_SELECT_ARENA", self._state(_open(_ARENA_SHOT)))

    def test_合作模式那个框(self):
        self.assertEqual("MODE_SELECT_COOP", self._state(_open(_COOP_SHOT)))

    def test_保卫宠物入口也是合作模式选择框(self):
        self.assertEqual("MODE_SELECT_COOP", self._state(_open(_PET_ENTRY_SHOT)))

    def test_缩放到别的窗口尺寸也认得出(self):
        """运行时每一帧都缩到 598×1116 再认；这两张取材图是 583×1079。

        **这不是留出验证**——同一张图重采样，证明的只是「换个尺度模板照样
        跟得上」，证明不了另一次截屏的渲染差异。手上每个框只有一张。
        """
        for relative, state in ((_ARENA_SHOT, "MODE_SELECT_ARENA"),
                                (_COOP_SHOT, "MODE_SELECT_COOP")):
            for size in ((598, 1116), (561, 1040), (482, 899)):
                with self.subTest(state=state, size=size):
                    image = _open(relative).resize(size, Image.LANCZOS)
                    self.assertEqual(state, self._state(image))

    def test_右侧那张卡换了也认得出(self):
        """右侧是另一种玩法，最容易随活动轮换。把它的卡名涂掉，照样要认得出。"""
        for relative, state in ((_ARENA_SHOT, "MODE_SELECT_ARENA"),
                                (_COOP_SHOT, "MODE_SELECT_COOP")):
            with self.subTest(state=state):
                image = _open(relative)
                array = np.array(image)
                h, w = array.shape[:2]
                array[int(h * 0.64):int(h * 0.73), int(w * 0.58):int(w * 0.90)] = (
                    236, 226, 200,
                )
                self.assertEqual(state, self._state(Image.fromarray(array)))

    def test_别的截图都不会被认成这两个框(self):
        """负例扫一遍全部已知截图——认错的后果是在别的页面上点「左侧那张卡」。"""
        mode_shots = {
            (_SHOTS / _ARENA_SHOT).resolve(),
            (_SHOTS / _COOP_SHOT).resolve(),
            # 标题与左右卡名均是模式选择页，不能因它放在保卫宠物目录就当负例。
            (_SHOTS / _PET_ENTRY_SHOT).resolve(),
            # 竞技场对战那批截图里的第一张（2026-10-05）——它就是竞技场的模式选择框。
            (_SHOTS / "竞技场对战" / "竞技场入口（左侧）.png").resolve(),
        }
        checked = 0
        for path in sorted(_SHOTS.rglob("*.png")):
            if path.resolve() in mode_shots:
                continue
            with Image.open(path) as image:
                state = self._state(image.convert("RGB"))
            checked += 1
            with self.subTest(截图=str(path.relative_to(_SHOTS))):
                self.assertNotIn(state, _MODE_STATES)
        self.assertGreater(checked, 100, "负例太少，这条测试已经没有意义")

    def test_两个框都不许只靠共用的标题(self):
        """标题与「点击空白处关闭」两个框都有，只靠它们会互相罩住。"""
        for state in _MODE_STATES:
            names = [anchor.name for anchor in self.signatures[state].anchors]
            with self.subTest(state=state):
                self.assertGreaterEqual(self.signatures[state].min_anchor_hits, 2)
                self.assertTrue(any("卡名" in name for name in names), names)


# ------------------------------------------------------------------ 点击坐标


class 点击坐标Tests(unittest.TestCase):
    """两张卡在两个框上的位置一样；落点取卡面画的正中，躲开下面那排奖励图标
    （点到图标会弹道具说明，而不是进玩法）。"""

    def test_点的是左侧那张卡(self):
        regions = load_regions_config()
        for action in (ACTION_PICK_ARENA_MODE, ACTION_PICK_COOP_MODE):
            with self.subTest(action=action):
                x, y = _centre(regions[action])
                self.assertTrue(0.07 < x < 0.46, f"横向 {x} 不在左侧卡片里")
                # 卡片画面 y 0.35~0.57；再往下是「拥有」那行与奖励图标。
                self.assertTrue(0.35 < y < 0.57, f"纵向 {y} 没落在卡面画上")

    def test_空白处落在两张卡之外(self):
        _x, y = _centre(load_regions_config()[ACTION_CLOSE_MODE_SELECT])
        # 卡片下沿约 y 0.76，底栏从 y 0.90 起。
        self.assertTrue(0.78 < y < 0.88, f"纵向 {y}")


# ------------------------------------------------------------------ 日常任务


def _daily(*, arena=True, auto_mine=False):
    controller = RuntimeController()
    controller.start()
    settings = DailyTaskSettings(
        enabled=True,
        mine=MineSettings(
            auto_mine=auto_mine,
            check_interval_minutes=30,
            check_every_games=5,
            auto_buy_compass=False,
            daily_buy_quantity=0,
            gem_floor=500,
        ),
        claims=ClaimSettings(arena_coin=arena, idle_reward=False, interval_minutes=120),
    )
    return DailyTaskEngine(controller=controller, settings=settings, clock=lambda: 0.0)


def _run(engine, state: str, **kwargs):
    intent = engine.step(state, 0.95, **kwargs)
    if intent is not None:
        engine.notify_result(intent, ActionOutcome.EXECUTED)
    return intent


class 日常任务在模式选择框上Tests(unittest.TestCase):
    def test_两个框都归日常任务引擎管(self):
        for state in _MODE_STATES:
            self.assertIn(state, DAILY_STATES)

    def test_点了斗兽场之后点左侧竞技场(self):
        engine = _daily()
        self.assertEqual(ACTION_ENTER_ARENA, _run(engine, "MAIN_CITY").action)

        intent = engine.step("MODE_SELECT_ARENA", 0.95)

        self.assertEqual(ACTION_PICK_ARENA_MODE, intent.action)

    def test_进了竞技场照旧领币(self):
        engine = _daily()
        _run(engine, "MAIN_CITY")
        _run(engine, "MODE_SELECT_ARENA")

        self.assertEqual(ACTION_CLAIM_ARENA_COIN, engine.step("ARENA", 0.95).action)

    def test_这一轮不领竞技币就关掉它(self):
        """人手动点开的，或者别的原因落上来——**不顺手点进去**。"""
        engine = _daily(arena=False, auto_mine=True)

        intent = engine.step("MODE_SELECT_ARENA", 0.95)

        self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)

    def test_领完从竞技场退回框上就关掉它(self):
        """返回键可能退回这个框。币已经领了，再点竞技场就是原地打转。"""
        engine = _daily(auto_mine=True)
        _run(engine, "MAIN_CITY")
        _run(engine, "MODE_SELECT_ARENA")
        _run(engine, "ARENA")
        _run(engine, "MINE_PURCHASE_REWARD")
        self.assertEqual(ACTION_BACK_ARROW, _run(engine, "ARENA").action)

        intent = engine.step("MODE_SELECT_ARENA", 0.95)

        self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)

    def test_关掉之后接着做矿(self):
        engine = _daily(auto_mine=True)
        for state in ("MAIN_CITY", "MODE_SELECT_ARENA", "ARENA",
                      "MINE_PURCHASE_REWARD", "ARENA", "MODE_SELECT_ARENA"):
            _run(engine, state, badge=MineBadge.ORE)

        self.assertFalse(engine.finished)
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)
        self.assertEqual(ACTION_ENTER_MINE, intent.action)

    def test_整趟多了两下仍在预算之内(self):
        """进 → 选竞技场 → 领 → 关恭喜获得 → 返回 → 关框，六下。预算原来是按
        四下量的，不跟着涨的话正常走一趟就会半路放弃。"""
        engine = _daily(auto_mine=True)
        path = ("MAIN_CITY", "MODE_SELECT_ARENA", "ARENA", "MINE_PURCHASE_REWARD",
                "ARENA", "MODE_SELECT_ARENA")
        actions = [_run(engine, state, badge=MineBadge.ORE).action for state in path]

        self.assertEqual(
            [ACTION_ENTER_ARENA, ACTION_PICK_ARENA_MODE, ACTION_CLAIM_ARENA_COIN,
             ACTION_CLOSE_ARENA_REWARD, ACTION_BACK_ARROW, ACTION_CLOSE_MODE_SELECT],
            actions,
        )
        self.assertLess(len(path), MAX_ARENA_ACTIONS)

    def test_点了竞技场没反应也有个头(self):
        """卡片点不中时页面不变——没有上限就会永远点下去。"""
        engine = _daily(auto_mine=True)
        _run(engine, "MAIN_CITY")
        for _ in range(MAX_ARENA_ACTIONS + 2):
            intent = _run(engine, "MODE_SELECT_ARENA")

        self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)

    def test_合作模式那个框日常任务一律关掉(self):
        """绕道时从合作待机页退出来可能落在这个框上。日常任务要去的是领地页，
        点左侧那张等于又走回合作模式，接着又退出来——原地打转。"""
        engine = _daily()

        intent = engine.step("MODE_SELECT_COOP", 0.95)

        self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)


# ------------------------------------------------------------------ 合作模式


def _team(team_mode):
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(controller=controller, team_mode=team_mode, min_confidence=0.6)


class 合作模式在模式选择框上Tests(unittest.TestCase):
    def test_两个框都归合作模式引擎管(self):
        for state in _MODE_STATES:
            self.assertIn(state, TEAM_STATES)

    def test_点了入口之后点左侧合作模式(self):
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            with self.subTest(mode=mode):
                engine = _team(mode)
                self.assertEqual(
                    ACTION_ENTER_COOP_MODE, engine.step("MAIN_CITY", 0.95).action
                )

                intent = engine.step("MODE_SELECT_COOP", 0.95)

                self.assertEqual(ACTION_PICK_COOP_MODE, intent.action)

    def test_竞技场那个框关掉(self):
        """合作模式不认得竞技场那一页，点进去就是另一个没人管的地方。"""
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            with self.subTest(mode=mode):
                intent = _team(mode).step("MODE_SELECT_ARENA", 0.95)

                self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)


# ------------------------------------------------------------------ 分派


def _router(clock):
    controller = RuntimeController()
    controller.start()
    settings = DailyTaskSettings(
        enabled=True,
        mine=MineSettings(
            auto_mine=True,
            check_interval_minutes=30,
            check_every_games=5,
            auto_buy_compass=False,
            daily_buy_quantity=0,
            gem_floor=500,
        ),
    )
    return EngineRouter(
        team_engine=TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6
        ),
        daily_engine=DailyTaskEngine(controller=controller, settings=settings),
        settings=settings,
        coop_enabled=True,
        clock=clock,
    )


class 绕道途中Tests(unittest.TestCase):
    def test_从待机页退回框上要关掉而不是点回去(self):
        """队员路线的接缝是 `COOP_IDLE`。返回键若退回这个框，交给合作模式引擎的话
        它会点左侧合作模式——回到待机页、绕道再退一次、再落回框上，永远到不了矿。"""
        now = [0.0]
        router = _router(lambda: now[0])
        now[0] = 31 * 60  # 计时从构造那一刻起算，到点要在构造之后推
        self.assertEqual(ACTION_BACK_ARROW, router.step("COOP_IDLE", 0.95).action)
        self.assertTrue(router.detouring)

        intent = router.step("MODE_SELECT_COOP", 0.95)

        self.assertEqual(ACTION_CLOSE_MODE_SELECT, intent.action)

    def test_平时在框上照常进合作模式(self):
        router = _router(lambda: 0.0)

        intent = router.step("MODE_SELECT_COOP", 0.95)

        self.assertEqual(ACTION_PICK_COOP_MODE, intent.action)


class 没人管时也退得出去Tests(unittest.TestCase):
    """只开图腾洗炼时这两个框都是孤儿；关掉它就回到领地页了。"""

    def test_两个框都登记了退法(self):
        escapes = {**TEAM_ESCAPES, **DAILY_ESCAPES}
        for state in _MODE_STATES:
            with self.subTest(state=state):
                self.assertEqual(ACTION_CLOSE_MODE_SELECT, escapes.get(state))


if __name__ == "__main__":
    unittest.main()
