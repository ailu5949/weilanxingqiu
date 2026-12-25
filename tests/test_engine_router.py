# -*- coding: utf-8 -*-
"""合作模式与日常任务共用一个窗口、一个主循环，谁来跑由这里分派。

## 接缝为什么只能是那两页

合作模式的循环**从不经过主城**（`VICTORY_RESULT → 点返回 → TEAM_LOBBY_EMPTY`
直接开下一局），所以「顺手看一眼气泡」不存在，必须是一次有意的绕道。

绕道只能从「这一局还没投入任何东西」的地方走：

- 队长路线是 `TEAM_LOBBY_EMPTY`——再往下一步就是发布招募；
- 队员路线是 `COOP_IDLE`——再往下一步就是进聊天窗抢队。

等队友、战斗中、结算页一律不走：挑战票**在开局时就扣掉了**，中途离开等于白赔
一张。这条不是保守，是算过账的。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import DailyTaskSettings, MineSettings, TeamMode
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    ACTION_CLOSE_PURCHASE_REWARD,
    ACTION_ENTER_MINE,
    DailyTaskEngine,
)
from wechat_helper.engine_router import EngineRouter
from wechat_helper.policy.mine_policy import MineAction, MineBadge, MineSnapshot
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_ENTER_COOP_MODE,
    ACTION_OPEN_CHAT,
    ACTION_OPEN_INVITE_LIST,
    TeamWorkflowEngine,
)


def _settings(*, enabled=True, startup_first=False, **kwargs) -> DailyTaskSettings:
    mine = dict(
        auto_mine=True,
        check_interval_minutes=30,
        check_every_games=5,
        auto_buy_compass=False,
        daily_buy_quantity=0,
        gem_floor=500,
    )
    mine.update(kwargs)
    return DailyTaskSettings(
        enabled=enabled, startup_first=startup_first, mine=MineSettings(**mine)
    )


class _Clock:
    """手推的时钟。绕道判定看的是「过了多久」，用真实时间没法测。"""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class StartupRoundTests(unittest.TestCase):
    """「启动时先做一遍日常任务」：开着就先把日常做完，再去打副本。

    没有这一项时，绕道要等「距上次检查够久」或「打够几局」，而两个计时器都是从
    **启动那一刻**起算的——于是刚开机反而一定不去看矿，非要先打满一个间隔。使用者
    要的是反过来：开机先把矿收了、坑雇上，再开始打。

    只管**开机第一趟**。做完就交还给常规的时间/局数判定，不然它会一直霸着绕道，
    副本一局也打不成。
    """

    def test_开着就在第一个接缝上立刻绕道(self):
        router, _clock = _router(startup_first=True)

        intent = router.step("TEAM_LOBBY_EMPTY", 0.9)

        self.assertTrue(router.detouring)
        self.assertIsNotNone(intent)

    def test_关着时照旧要等到点(self):
        """默认行为一个字都不能变——这一项是新加的，旧配置里没有它。"""
        router, _clock = _router(startup_first=False)

        router.step("TEAM_LOBBY_EMPTY", 0.9)

        self.assertFalse(router.detouring)

    def test_做完一趟就交回常规判定(self):
        """否则它会一直成立，程序永远在绕道、一局副本都打不成。"""
        router, _clock = _router(startup_first=True)
        router.step("TEAM_LOBBY_EMPTY", 0.9)

        router._end_detour()

        self.assertFalse(router._detour_due())

    def test_绕道那一下说清楚是启动先做一遍(self):
        """常规绕道那句写的是「距上次 N 分钟、打了 N 局」，开机这一趟两个数都是 0,
        照原样印出来是「距上次 0 分钟、打了 0 局」——看着像个 bug，而不像「按你配的
        先做一遍」。"""
        router, _clock = _router(startup_first=True)

        with self.assertLogs("wechat_helper.engine_router", level="INFO") as logs:
            router.step("COOP_IDLE", 0.93)

        self.assertIn("启动先做一遍", "\n".join(logs.output))

    def test_这一趟做完了要说一句(self):
        """**没有这一句就没法判断功能到底跑没跑。**

        矿上没气泡时这一趟什么都不用做，`_end_detour` 一声不响就结束了——从日志上
        看就是「绕了一下、马上回去打副本」，与「这个开关压根没生效」长得一模一样。
        使用者据此报过一次「勾了也没进去做任务」，而那两种情况要采取的行动完全相反。
        """
        router, _clock = _router(startup_first=True)
        router.step("COOP_IDLE", 0.93)

        with self.assertLogs("wechat_helper.engine_router", level="INFO") as logs:
            router._end_detour()

        self.assertIn("启动先做一遍", "\n".join(logs.output))

    def test_后面几趟不再说那句(self):
        """说完一次就够了。每轮都印会让人以为它一直在重做。"""
        router, clock = _router(startup_first=True)
        router.step("COOP_IDLE", 0.93)
        router._end_detour()
        clock.now = 31 * 60

        with self.assertLogs("wechat_helper.engine_router", level="INFO") as logs:
            router.step("COOP_IDLE", 0.93)

        self.assertNotIn("启动先做一遍", "\n".join(logs.output))

    def test_日常任务整块关掉时它不起作用(self):
        """这一项是日常任务的一部分，整块关掉就该完全不存在。"""
        router, _clock = _router(startup_first=True, enabled=False)

        router.step("TEAM_LOBBY_EMPTY", 0.9)

        self.assertFalse(router.detouring)


class IntentMatchesReportedStateTests(unittest.TestCase):
    """router 交出的意图，必须与它**同一帧**对外报的状态版本对得上。

    这是 runner 的固定动作，顺序写死在 `runner.py` 里：

        intent = engine.step(...)
        executor.confirm_state(engine.current_state, engine.state_version)
        executor.execute(intent)

    `ActionExecutor` 会把两者不一致的意图判成 `rejected_stale_intent` 扔掉。于是
    router 一旦在 `step` 里**换了引擎**再交意图，就会出现：意图是合作模式引擎打的
    标签（`COOP_IDLE@1`），而 `current_state`/`state_version` 已经改报日常任务引擎
    的（`@0`）——永远对不上，那一下永远发不出去。

    实机症状是死循环刷屏，而且**每一帧都重来一次**：拒绝不改变任何状态，下一帧
    照样绕道、照样被拒。日志里就是一整屏
    `动作「左下返回箭头」被拒绝：rejected_stale_intent`。

    这条不针对某一个动作，而是对 router 交出的**任何**意图都成立——所以在这里
    一次性守住，别等下一个换引擎的地方再踩一遍。
    """

    def _assert_consistent(self, router, intent):
        self.assertIsNotNone(intent)
        self.assertEqual(
            (intent.state, intent.state_version),
            (router.current_state, router.state_version),
        )

    def test_启动先做一遍那一下(self):
        router, _clock = _router(startup_first=True)

        self._assert_consistent(router, router.step("COOP_IDLE", 0.93))

    def test_到点绕道那一下(self):
        router, clock = _router()
        clock.now = 31 * 60

        self._assert_consistent(router, router.step("TEAM_LOBBY_EMPTY", 0.95))

    def test_绕道途中路过接缝页那一下(self):
        """已经在绕道、又回到接缝页（比如返回箭头点了一下还没退出去）。"""
        router, clock = _router()
        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)

        self._assert_consistent(router, router.step("TEAM_LOBBY_EMPTY", 0.95))

    def test_平时打副本那一下(self):
        """没有换引擎的路径本来就是对的，一起守住，免得改坏。"""
        router, _clock = _router()

        self._assert_consistent(router, router.step("TEAM_LOBBY_EMPTY", 0.95))

    # ---------------------------------------------------------- 邀请那条支路
    #
    # 上面那句「别等下一个换引擎的地方再踩一遍」正是后来发生的事：邀请引擎
    # 是**第三台**引擎，而 `_active` 只在合作模式与日常任务之间选，永远轮不到它。
    # 实机 2026-08-06 12:30：挂件点开之后页面变成 BATTLE_INVITE_DIALOG，意图带着
    # `BATTLE_INVITE_DIALOG@5`，router 却一直报队伍引擎那份冻住的
    # `RECRUIT_DIFFICULTY_PICKER@4`（邀请短路在前，队伍引擎根本没再走过），
    # 于是「接受邀请」被拒了 20 多次直到人按暂停。
    #
    # 更难查的是**挂件那一下曾经发得出去**：两台引擎的版本号各数各的，邀请引擎
    # 数到 4 时碰巧撞上队伍引擎的 4，那一帧就过了——「有时能过」比「一定过不去」
    # 难查得多。

    def _invite_router(self):
        from wechat_helper.invite_workflow import InviteEngine

        controller = RuntimeController()
        controller.start()
        settings = _settings()
        return EngineRouter(
            team_engine=TeamWorkflowEngine(
                controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6
            ),
            daily_engine=DailyTaskEngine(controller=controller, settings=settings),
            settings=settings,
            coop_enabled=True,
            clock=_Clock(),
            invite_engine=InviteEngine(clock=lambda: 1000.0),
            accept_battle_invite=True,
            play_as_captain=False,
        )

    @staticmethod
    def _invite_snapshot(*, rows=()):
        from wechat_helper.policy.invite_policy import InviteSnapshot

        return InviteSnapshot(
            widget_present=True, widget_point=(460, 660), accept_points=tuple(rows)
        )

    def test_点开邀请挂件那一下(self):
        router = self._invite_router()

        self._assert_consistent(
            router, router.step("MAIN_CITY", 0.95, invite=self._invite_snapshot())
        )

    def test_接受邀请那一下(self):
        """弹框已经开着——这正是实机上被拒 20 多次的那一帧。"""
        router = self._invite_router()

        self._assert_consistent(
            router,
            router.step(
                "BATTLE_INVITE_DIALOG",
                0.93,
                invite=self._invite_snapshot(rows=((300, 500),)),
            ),
        )

    def test_队伍引擎走过之后再接邀请(self):
        """先让队伍引擎把版本号推上去，两边的计数器就此错开。

        版本号撞车是概率事件：只测「一上来就接邀请」的话，两个计数器都还是
        0/1，碰巧相等，这条用例会在**有 bug 的代码上照样绿**。
        """
        router = self._invite_router()
        for _ in range(3):
            router.step("RECRUIT_DIFFICULTY_PICKER", 0.95)

        self._assert_consistent(
            router,
            router.step(
                "BATTLE_INVITE_DIALOG",
                0.93,
                invite=self._invite_snapshot(rows=((300, 500),)),
            ),
        )


def _router(*, coop_enabled=True, team_mode=TeamMode.CAPTAIN_RECRUIT, clock=None, **kwargs):
    controller = RuntimeController()
    controller.start()
    settings = _settings(**kwargs)
    clock = clock or _Clock()
    return EngineRouter(
        team_engine=TeamWorkflowEngine(
            controller=controller, team_mode=team_mode, min_confidence=0.6
        ),
        daily_engine=DailyTaskEngine(controller=controller, settings=settings),
        settings=settings,
        coop_enabled=coop_enabled,
        clock=clock,
    ), clock


def _mine(button: MineAction | None) -> MineSnapshot:
    return MineSnapshot(button=button, button_point=(280, 890) if button else None)


class 归谁管这份名单只能有一处Tests(unittest.TestCase):
    """**router 手抄了一份「哪些页面归日常任务引擎管」，抄漏了就是静默卡死。**

    实机上：一键收矿之后弹出「恭喜获得」，页面**认出来了**（`MINE_PURCHASE_REWARD`
    0.855），日常引擎也认得这个状态、也会产生关闭意图——但 router 的
    `_DAILY_STATES` 里没有它，于是那一帧被交给了合作模式引擎，而它不认识这个状态，
    返回 `None`。**没有任何日志**：状态是认出来的（不走未知页面宽限），动作压根没
    产生（没有被拒记录）。人看到的就是停在弹框上一动不动。

    与 `tests/test_page_signatures.py` 那份 `_EXPECTED_STATE_FILES` 是同一类：
    加一个页面要在好几处登记，漏一处的表现各不相同、且都不报错。这份改成从引擎
    自己那份推导，就再也不存在「抄漏」这件事了。
    """

    def test_router_不再自己维护一份(self):
        from wechat_helper.daily_workflow import DAILY_STATES
        from wechat_helper.engine_router import _DAILY_STATES

        self.assertIs(_DAILY_STATES, DAILY_STATES)

    def test_每个矿区页面都归日常任务引擎管(self):
        """判据是「凡是 `MINE_` 开头的页面」，不是照着名单再抄一遍。

        新加一个矿区页面而忘了让引擎认它，会在这里红。
        """
        from wechat_helper.daily_workflow import DAILY_STATES
        from wechat_helper.page_signatures import load_page_signatures

        矿区页 = {state for state in load_page_signatures() if state.startswith("MINE_")}

        self.assertTrue(矿区页, "一个矿区页面都没有，判据本身失效了")
        self.assertEqual(矿区页 - DAILY_STATES, set())

    def test_收矿完那个弹框交给日常引擎(self):
        router, _clock = _router(startup_first=True)
        router.step("COOP_IDLE", 0.93)

        intent = router.step("MINE_PURCHASE_REWARD", 0.95)

        self.assertIsNotNone(intent, "又被交给合作模式引擎了，那边不认识这个状态")
        self.assertEqual(intent.action, ACTION_CLOSE_PURCHASE_REWARD)


class TransparentWhenDailyIsOffTests(unittest.TestCase):
    """日常任务没开时，router 必须完全等于原来的合作模式引擎。"""

    def test_整节关掉时是透明的(self):
        router, clock = _router(enabled=False)
        clock.now = 99999.0

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)

    def test_自动采矿关掉时是透明的(self):
        router, clock = _router(auto_mine=False)
        clock.now = 99999.0

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)


class OnlyDailyTests(unittest.TestCase):
    """合作模式关掉、只跑采矿。"""

    def test_合作模式关掉时恒走日常任务(self):
        router, _clock = _router(coop_enabled=False)

        intent = router.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_一轮做完后到点会再开一轮(self):
        """只跑采矿时程序常驻主城，靠间隔反复来看。做完就不再开的话它会停死。"""
        router, clock = _router(coop_enabled=False)
        router.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)  # 没气泡，这一轮结束

        clock.now = 31 * 60
        intent = router.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)


class DetourSeamTests(unittest.TestCase):
    """两个都开着时，只在安全接缝上绕道。"""

    def test_不到点就照常打副本(self):
        router, clock = _router()
        clock.now = 60.0

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)

    def test_到点了在组队大厅才绕道(self):
        router, clock = _router()
        clock.now = 31 * 60

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_队员路线的接缝是合作模式待机页(self):
        """队员不经过组队大厅——它从待机页直接进聊天窗抢队。"""
        router, clock = _router(team_mode=TeamMode.MEMBER_JOIN)
        clock.now = 31 * 60

        intent = router.step("COOP_IDLE", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_等队友时绝不绕道(self):
        """票在开局时就扣掉了，中途离开等于白赔一张。"""
        router, clock = _router()
        clock.now = 99999.0

        intent = router.step("TEAM_READY", 0.95, lobby=None)

        self.assertNotEqual(intent.action if intent else "", ACTION_BACK_ARROW)

    def test_战斗中绝不绕道(self):
        router, clock = _router()
        clock.now = 99999.0

        router.step("BATTLE", 0.95, battle=None)

        self.assertFalse(router.detouring)

    def test_结算页绝不绕道(self):
        router, clock = _router()
        clock.now = 99999.0

        router.step("VICTORY_RESULT", 0.95)

        self.assertFalse(router.detouring)


class DetourLifecycleTests(unittest.TestCase):
    """绕出去，做完，回来。"""

    def test_绕道途中主城交给日常任务(self):
        router, clock = _router()
        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)

        intent = router.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_做完自动切回合作模式(self):
        """回程不用写：矿区返回落在主城，而主城正是合作模式的起点。"""
        router, clock = _router()
        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        intent = router.step("MINE_HOME", 0.95, mine=_mine(None))
        router.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertFalse(router.detouring)
        self.assertEqual(
            router.step("MAIN_CITY", 0.95, badge=MineBadge.NONE).action,
            ACTION_ENTER_COOP_MODE,
        )

    def test_做完之后计时重新起算(self):
        """不重置的话，回到大厅立刻又满足条件，会在「进副本」和「去矿区」之间
        来回横跳，一局也打不成。"""
        router, clock = _router()
        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        intent = router.step("MINE_HOME", 0.95, mine=_mine(None))
        router.notify_result(intent, ActionOutcome.EXECUTED)

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)

    def test_常规绕道没气泡就不进矿区(self):
        """使用者 2026-12-19：领地页有气泡，没气泡不白进（开机第一趟除外）。"""
        router, clock = _router()
        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        self.assertTrue(router.detouring)

        for _ in range(5):
            intent = router.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)
            self.assertTrue(intent is None or intent.action != ACTION_ENTER_MINE)


class GameCountTriggerTests(unittest.TestCase):
    """按局数触发：局数从既有的每日进度里读，不另数一遍。"""

    def test_打够局数也会绕道(self):
        router, clock = _router()
        clock.now = 60.0
        for _ in range(5):
            router.record_game_finished()

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_局数在绕道之后清零(self):
        router, clock = _router()
        clock.now = 60.0
        for _ in range(5):
            router.record_game_finished()
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        intent = router.step("MINE_HOME", 0.95, mine=_mine(None))
        router.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(
            router.step("TEAM_LOBBY_EMPTY", 0.95).action, ACTION_OPEN_INVITE_LIST
        )

    def test_按局数填零时只看时间(self):
        router, clock = _router(check_every_games=0)
        clock.now = 60.0
        for _ in range(50):
            router.record_game_finished()

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)


class ForwardedInterfaceTests(unittest.TestCase):
    """runner 只认一套引擎接口，router 必须把该转的都转过去。"""

    def test_组队路线转发给合作模式引擎(self):
        """棋盘镜像判据靠它——转丢了会把英雄拖到队友的棋盘上。"""
        router, _clock = _router(team_mode=TeamMode.MEMBER_JOIN)

        self.assertIs(router.team_mode, TeamMode.MEMBER_JOIN)

    def test_页面状态与版本跟着当前引擎走(self):
        """执行器拿它判过期意图。转错了会把好意图当成过期的丢掉。"""
        router, clock = _router()
        router.step("COOP_IDLE", 0.95)

        self.assertEqual(router.current_state, "COOP_IDLE")

        clock.now = 31 * 60
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        router.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(router.current_state, "MAIN_CITY")

    def test_队员路线绕道时不会误认成被请离(self):
        """队员路线靠「从等待页掉出来」判断被队长请离。绕道是自己走的，
        不能算被踢——算了的话会白白重跑一遍难度筛选。"""
        router, clock = _router(team_mode=TeamMode.MEMBER_JOIN)
        clock.now = 31 * 60

        intent = router.step("COOP_IDLE", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertNotEqual(intent.action, ACTION_OPEN_CHAT)


if __name__ == "__main__":
    unittest.main()


class WiringTests(unittest.TestCase):
    """装配层真的把两条流水线接上了吗。

    这类「接缝」测试在本项目救过好几次场：技能优先级读错文件、队员路线的动作名
    没登记进点击点表——两者都是单测全绿、实机才炸的那种。
    """

    @classmethod
    def setUpClass(cls):
        from wechat_helper.runner import AutomationRunner

        controller = RuntimeController()
        controller.start()
        cls.runner = AutomationRunner.build(controller)

    def test_装出来的引擎是分派器(self):
        from wechat_helper.engine_router import EngineRouter

        self.assertIsInstance(self.runner._engine, EngineRouter)  # noqa: SLF001

    def test_矿区与气泡识别器都装上了(self):
        """漏一个的表现是那一半永远拿不到快照：矿区认不出按钮就直接走人、
        主城气泡恒为「无」就永远不进去。两种都不报错。"""
        self.assertIsNotNone(self.runner._mine_detector)  # noqa: SLF001
        self.assertIsNotNone(self.runner._badge_detector)  # noqa: SLF001

    def test_三个固定坐标的动作都登记了点击点(self):
        """漏登记的表现是实机上每帧 `rejected_unregistered_action` 刷屏。"""
        from wechat_helper.daily_workflow import (
            ACTION_CONFIRM_HIRE,
            ACTION_ENTER_MINE,
        )

        points = self.runner._executor._click_points  # noqa: SLF001
        for action in (ACTION_ENTER_MINE, ACTION_CONFIRM_HIRE, ACTION_BACK_ARROW):
            with self.subTest(动作=action):
                self.assertIn(action, points)

    def test_合作模式引擎仍然拿得到(self):
        """棋盘坐标、难度层这些接缝的核对要靠它。"""
        self.assertIsNotNone(self.runner._engine.team_engine)  # noqa: SLF001


class 邀请支路优先级Tests(unittest.TestCase):
    """接受战斗邀请抢在采矿与队员抢队之前。

    优先级由使用者拍板：**当队长开着时完全不看邀请**；否则 邀请 > 队员抢队 >
    采矿。理由是邀请限时且当场就有队，而抢队可能空转很久、矿的计时器 1~5 小时。
    """

    def _snapshot(self):
        from wechat_helper.policy.invite_policy import InviteSnapshot

        return InviteSnapshot(widget_present=True, widget_point=(460, 660))

    def _router(
        self, *, coop_enabled=True, accept_battle_invite=True, play_as_captain=False
    ):
        from wechat_helper.invite_workflow import InviteEngine

        controller = RuntimeController()
        controller.start()
        settings = _settings()
        return EngineRouter(
            team_engine=TeamWorkflowEngine(
                controller=controller,
                team_mode=TeamMode.MEMBER_JOIN,
                min_confidence=0.6,
            ),
            daily_engine=DailyTaskEngine(controller=controller, settings=settings),
            settings=settings,
            coop_enabled=coop_enabled,
            clock=_Clock(),
            invite_engine=InviteEngine(clock=lambda: 1000.0),
            accept_battle_invite=accept_battle_invite,
            play_as_captain=play_as_captain,
        )

    def test_有邀请时抢在合作模式之前(self):
        from wechat_helper.invite_workflow import ACTION_OPEN_BATTLE_INVITE

        router = self._router()

        intent = router.step("MAIN_CITY", 0.95, invite=self._snapshot())

        self.assertEqual(intent.action, ACTION_OPEN_BATTLE_INVITE)

    def test_有邀请时抢在采矿绕道之前(self):
        from wechat_helper.invite_workflow import ACTION_OPEN_BATTLE_INVITE

        router = self._router()
        router._last_check_at = -10_000  # noqa: SLF001 - 让采矿立刻到点

        intent = router.step("TEAM_LOBBY_EMPTY", 0.95, invite=self._snapshot())

        self.assertEqual(intent.action, ACTION_OPEN_BATTLE_INVITE)

    def test_当队长开着时完全不看邀请(self):
        router = self._router(play_as_captain=True)

        intent = router.step("MAIN_CITY", 0.95, invite=self._snapshot())

        self.assertNotEqual(getattr(intent, "action", None), "邀请挂件")

    def test_开关关着时完全不看邀请(self):
        router = self._router(accept_battle_invite=False)

        intent = router.step("MAIN_CITY", 0.95, invite=self._snapshot())

        self.assertNotEqual(getattr(intent, "action", None), "邀请挂件")

    def test_合作模式整块关掉时不看邀请(self):
        """接了就是在打合作副本，那与「关掉合作模式」矛盾。"""
        router = self._router(coop_enabled=False)

        intent = router.step("MAIN_CITY", 0.95, invite=self._snapshot())

        self.assertNotEqual(getattr(intent, "action", None), "邀请挂件")

    def test_没有邀请时一切照旧(self):
        from wechat_helper.policy.invite_policy import InviteSnapshot

        router = self._router()

        intent = router.step("MAIN_CITY", 0.95, invite=InviteSnapshot())

        self.assertEqual(intent.action, "主城合作模式入口")

    def test_执行结果回填给邀请引擎(self):
        """次数只能按执行结果计，否则窗口失焦几秒就把重试次数耗光。"""
        from wechat_helper.actions import ActionOutcome

        router = self._router()
        intent = router.step("MAIN_CITY", 0.95, invite=self._snapshot())

        router.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(router.invite_engine.attempts, 1)


class 收工回首页停靠Tests(unittest.TestCase):
    """使用者 2026-10-10：只跑日常任务时，收工后回首页等；合作模式开着时不这么做。"""

    def test_只跑日常时打开停靠开关_合作开着时关闭(self):
        for coop, 期望 in ((False, True), (True, False)):
            with self.subTest(coop=coop):
                router, _ = _router(coop_enabled=coop)
                router.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)
                self.assertEqual(期望, router._daily.park_when_finished)
