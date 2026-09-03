# -*- coding: utf-8 -*-
"""队员路线在状态机里的分支：主城 → 聊天窗 → 招募频道 → 抢队 → 等队长开局。

与队长路线的取舍在这里第二次分岔（第一次在 `policy/member_policy.py`）：

- **抢不到队伍不是异常。** 招募列表动态刷新、很多人抢，点空是常态。因此
  「这一帧没有可点的加入按钮」既不暂停也不报警，下一帧接着来；
- **难度筛选可以整段跳过。** 关卡打得少的账号根本没有那个控件，跳过它最坏
  是进到别的层的队伍，而暂停的代价是整条路线在这类账号上完全不可用；
- **但弹框已经打开却读不出内容，仍然暂停。** 那是自己点开的页面，读不出说明
  识别出了问题，与 `pause_battle_snapshot_missing` 一类同等对待。

队员永远不产生「挑战」意图——开局是队长的事。「退队」只有一种情形会点：
连着几下「准备」都没反应（队伍其实已经散了），见 `准备点不动就退队Tests`。
"""
from __future__ import annotations

import logging
import unittest

from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.member_policy import DifficultyRow, RecruitSnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_CLOSE_DIFFICULTY_PICKER,
    ACTION_ENTER_COOP_MODE,
    ACTION_JOIN_TEAM,
    ACTION_LEAVE_TEAM,
    ACTION_OPEN_CHAT,
    ACTION_OPEN_DIFFICULTY_PICKER,
    ACTION_PRESS_READY,
    ACTION_SCROLL_DIFFICULTY_LIST,
    ACTION_SWITCH_TO_RECRUIT_TAB,
    ACTION_TICK_DIFFICULTY_LAYER,
    ACTION_SUMMON,
    JOIN_RETRY_SECONDS,
    MAX_DIFFICULTY_SCROLLS,
    MAX_JOIN_ATTEMPTS,
    MAX_POINTLESS_SUMMONS,
    MAX_READY_ATTEMPTS,
    TeamWorkflowEngine,
)


def _engine(*, layers=("第10层", "第11层", "第12层"), clock=None) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        **({"clock": clock} if clock is not None else {}),
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        difficulty_layers=layers,
    )


def _rows(*pairs) -> tuple[DifficultyRow, ...]:
    """把「层名 + 勾没勾」摊成带坐标的可见行。坐标是弹框里第 i 行的复选框。"""
    return tuple(
        DifficultyRow(name, ticked, point=(420, 630 + index * 55))
        for index, (name, ticked) in enumerate(pairs)
    )


def _snapshot(**kwargs) -> RecruitSnapshot:
    base = dict(
        picker_present=True,
        join_point=(300, 700),
        visible_layers=(),
        scroll_from=(320, 650),
        scroll_to=(320, 850),
    )
    base.update(kwargs)
    return RecruitSnapshot(**base)


class MemberRouteEntryTests(unittest.TestCase):
    """从主城走到招募频道。"""

    def test_main_city_still_enters_coop_mode(self):
        """前半段与队长路线一样，没必要另起一套。"""
        intent = _engine().step("MAIN_CITY", 0.95)

        self.assertEqual(intent.action, ACTION_ENTER_COOP_MODE)

    def test_the_idle_page_opens_the_chat_window_instead_of_starting_a_challenge(self):
        """队长在这里点「开始挑战」自己开队；队员要去聊天窗找别人的队。"""
        intent = _engine().step("COOP_IDLE", 0.95)

        self.assertEqual(intent.action, ACTION_OPEN_CHAT)

    def test_a_wrong_chat_channel_switches_to_the_recruit_tab(self):
        """聊天窗默认停在上次看的频道，不切过去就永远等不到「加入」按钮。"""
        intent = _engine().step("CHAT_OTHER_CHANNEL", 0.95)

        self.assertEqual(intent.action, ACTION_SWITCH_TO_RECRUIT_TAB)


class DifficultyFilterBranchTests(unittest.TestCase):
    """要不要去动难度筛选。"""

    def test_opens_the_picker_when_the_control_is_there_and_layers_are_configured(self):
        intent = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertEqual(intent.action, ACTION_OPEN_DIFFICULTY_PICKER)

    def test_joins_straight_away_when_the_account_has_no_picker(self):
        """关卡打得少的账号没有这个控件——**跳过，别暂停**。

        使用者的原话：「这个时候选择的难度就可以不用管了……有队就进就行了」。
        配了层数也一样跳过：控件不存在时那份配置无处可用，不是错误。
        """
        engine = _engine(layers=("第10层",))

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(picker_present=False))

        self.assertEqual(intent.action, ACTION_JOIN_TEAM)

    def test_nothing_configured_means_the_picker_is_left_alone(self):
        """**一层都没配 = 不限难度，有队就进**，这是个合法配置而不是漏填。

        控件就在页面上、也认出来了，照样不点它——没有筛选条件时点开弹框只能
        原样关掉，白白多两次点击和一轮往返。
        """
        engine = _engine(layers=())

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertEqual(intent.action, ACTION_JOIN_TEAM)

    def test_no_layers_never_opens_the_picker_across_a_whole_round(self):
        """一帧对了不算数：这条盯的是**整轮都不会**去碰难度弹框。

        单帧断言挡不住「第一帧抢队、第二帧忽然想起来去筛一下」这类回归，而那种
        回归在实机上表现为抢队抢到一半弹框冒出来，日志里只看到两个正常动作。
        """
        engine = _engine(layers=())

        actions = [
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot()).action
            for _ in range(5)
        ]

        self.assertNotIn(ACTION_OPEN_DIFFICULTY_PICKER, actions)
        self.assertEqual(set(actions), {ACTION_JOIN_TEAM})

    def test_the_picker_is_not_reopened_once_this_round_is_filtered(self):
        """筛过一次就别再点了，否则一开一关永远抢不了队。"""
        engine = _engine()
        engine.session.difficulty_filtered = True

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertEqual(intent.action, ACTION_JOIN_TEAM)


class JoinTeamTests(unittest.TestCase):
    """抢队伍本身。"""

    def test_the_join_click_carries_the_located_button_position(self):
        """列表在滚，最底部那个「加入」的位置每帧都不同，不能登记成固定点。"""
        engine = _engine(layers=())

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806)))

        self.assertEqual(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (312, 806))

    def test_no_join_button_this_frame_is_normal_and_never_pauses(self):
        """列表空着、或刚好滚到没有整按钮露出来——等下一帧就是了。

        这条与队长路线的「拿不准就暂停」刻意相反：抢队伍点空是常态，
        暂停会让整条路线每隔几秒就要人工按一次 F8。
        """
        engine = _engine(layers=())

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=None))

        self.assertIsNone(intent)
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_a_missing_snapshot_on_the_channel_does_not_pause_either(self):
        """频道页读不出来同样只是「这一帧没抢成」。"""
        engine = _engine(layers=())

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=None)

        self.assertIsNone(intent)
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001


class 抢队伍要有点击预算Tests(unittest.TestCase):
    """点了没反应就收手，别把同一颗按钮连点到底。

    实机 2026-08-06 16:56：`加入按钮` 在 17 秒里连点 11 次，每 1.5 秒一下，
    紧接着 `已暂停：找不到游戏窗口`——**游戏窗口没了**。程序这边的处理是对的
    （窗口一消失就暂停），但那 11 连点很可能就是诱因，至少是在对一个明显没有
    反馈的操作死缠。

    这一页原先一个预算都没有：只要这一帧看得见「加入」就点，页面没变化也照点。
    队伍已满、点空、按钮刚好滚出视野都会让页面停在原地，于是每 1.5 秒一下、
    永远不停。这与 `MAX_MINE_ACTIONS`、`MAX_ENTER_ATTEMPTS`、
    `MAX_DIFFICULTY_SCROLLS` 是同一类，理由也与邀请那条支路一字不差：
    「队伍已满／邀请过期时反复点同一个接受」。

    收手之后**不暂停而是歇一会儿**：招募列表自己在刷新，等一等就有新队伍，
    而暂停会让整条挂机路线断掉。
    """

    class _Clock:
        def __init__(self):
            self.now = 0.0

        def __call__(self):
            return self.now

    def _spam(self, engine, times):
        """连点 N 下「加入」，每下都回填成功。返回最后一次的意图。"""
        intent = None
        for _ in range(times):
            intent = engine.step(
                "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
            )
            if intent is not None:
                engine.notify_result(intent, ActionOutcome.EXECUTED)
        return intent

    def test_点满上限就收手(self):
        engine = _engine(layers=(), clock=self._Clock())

        self._spam(engine, MAX_JOIN_ATTEMPTS)
        after = engine.step(
            "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
        )

        self.assertIsNone(after, msg="点满预算之后这一帧不该再点")

    def test_收手时要说清楚为什么(self):
        """没有这句话，现场只看得到「突然不点了」。"""
        engine = _engine(layers=(), clock=self._Clock())

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._spam(engine, MAX_JOIN_ATTEMPTS + 1)

        self.assertTrue(
            any("加入" in line and "秒" in line for line in captured.output),
            msg=f"收手必须说明原因与歇多久，实际日志：{captured.output}",
        )

    def test_歇够了再来一轮(self):
        clock = self._Clock()
        engine = _engine(layers=(), clock=clock)
        self._spam(engine, MAX_JOIN_ATTEMPTS)

        clock.now += JOIN_RETRY_SECONDS + 1
        again = engine.step(
            "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
        )

        self.assertIsNotNone(again, msg="列表一直在刷新，歇够了要接着抢")

    def test_真的进队了就重新计数(self):
        """抢到队伍 = 这一轮成了，预算不该带进下一轮。"""
        clock = self._Clock()
        engine = _engine(layers=(), clock=clock)
        self._spam(engine, MAX_JOIN_ATTEMPTS - 1)

        engine.step("MEMBER_WAITING", 0.95)
        engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806)))
        again = engine.step(
            "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
        )

        self.assertIsNotNone(again)

    def test_被拒的那几下不吃预算(self):
        """门控拒绝说明那一下根本没发出去，与「点了没反应」是两回事。"""
        engine = _engine(layers=(), clock=self._Clock())
        for _ in range(MAX_JOIN_ATTEMPTS + 3):
            intent = engine.step(
                "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
            )
            self.assertIsNotNone(intent)
            engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)


class DifficultyPickerTests(unittest.TestCase):
    """弹框打开之后：勾选、拖动、关闭。

    列表自上而下难度递增，实机截图证实：**首次点开**第一可见行是「彩虹1层」，
    其下是彩虹2~5层；而第10~12层在它**上方**。所以要勾普通层得往回拖。
    """

    def test_an_unreadable_picker_pauses(self):
        """这是自己点开的页面，读不出说明识别出了问题，不能瞎点。"""
        engine = _engine()

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=None)

        self.assertIsNone(intent)
        self.assertEqual(engine._controller.state, RuntimeState.PAUSED)  # noqa: SLF001

    def test_ticks_a_visible_configured_layer_that_is_not_ticked_yet(self):
        engine = _engine()
        snapshot = _snapshot(
            visible_layers=_rows(("彩虹1层", False), ("第11层", False), ("第12层", False))
        )

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertEqual(intent.action, ACTION_TICK_DIFFICULTY_LAYER)
        self.assertIn("第11层", intent.reason)

    def test_an_already_ticked_layer_is_not_ticked_again(self):
        """再点一次就是取消勾选——比没勾还糟，因为看起来像已经处理过了。"""
        engine = _engine(layers=("第11层",))
        snapshot = _snapshot(visible_layers=_rows(("第11层", True), ("第12层", False)))

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertNotEqual(getattr(intent, "action", None), ACTION_TICK_DIFFICULTY_LAYER)

    def test_scrolls_when_no_configured_layer_is_in_view(self):
        engine = _engine()
        snapshot = _snapshot(
            visible_layers=_rows(("彩虹1层", False), ("彩虹2层", False), ("彩虹3层", False))
        )

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertEqual(intent.action, ACTION_SCROLL_DIFFICULTY_LIST)
        self.assertEqual(intent.kind, ActionKind.DRAG)

    def test_closes_the_picker_once_every_configured_layer_is_ticked(self):
        engine = _engine(layers=("第10层", "第11层"))
        snapshot = _snapshot(visible_layers=_rows(("第10层", True), ("第11层", True)))

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertEqual(intent.action, ACTION_CLOSE_DIFFICULTY_PICKER)

    def test_filtering_is_only_marked_done_after_the_close_actually_runs(self):
        """标记提前置位的话，关弹框那一下要是被门控拒了，就再也不会重试。"""
        engine = _engine(layers=("第10层",))
        snapshot = _snapshot(visible_layers=_rows(("第10层", True)))

        engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertFalse(engine.session.difficulty_filtered)


class MemberWaitingTests(unittest.TestCase):
    """加入队伍之后，等队长开局。"""

    def test_waiting_produces_no_action_and_does_not_pause(self):
        """这一页上唯一能点的是「退队」——点了就前功尽弃。"""
        engine = _engine()

        intent = engine.step("MEMBER_WAITING", 0.95)

        self.assertIsNone(intent)
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_the_member_never_produces_a_start_battle_intent(self):
        """开局是队长的事。队员点那个位置只会点到「等待队长进入挑战」。"""
        engine = _engine()

        intent = engine.step("TEAM_READY", 0.95)

        self.assertIsNone(intent)


class RouteIsolationTests(unittest.TestCase):
    """两条路线互不串味。"""

    def test_the_captain_route_ignores_the_member_only_states(self):
        """队长模式撞见招募频道说明流程跑飞了，不该顺手去抢别人的队。"""
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6
        )

        for state in ("RECRUIT_CHANNEL", "CHAT_OTHER_CHANNEL", "MEMBER_WAITING"):
            with self.subTest(状态=state):
                self.assertIsNone(engine.step(state, 0.95, recruit=_snapshot()))

    def test_the_member_route_handles_defeat_the_same_way_the_captain_does(self):
        """战斗、宝箱、结算三段两条路线完全一样，失败也一样：点「返回」接着打。

        队员这条路线尤其不能停——队员输了之后要重新回招募频道抢队，中间隔着
        好几个页面，停在失败页等于整条路线断在这里。
        """
        engine = _engine()

        intent = engine.step("FAILURE_RESULT", 0.95)

        self.assertEqual(intent.action, "返回按钮")
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001


class ScrollGestureTests(unittest.TestCase):
    """拖动难度列表的起止坐标。"""

    def test_the_scroll_intent_carries_both_endpoints(self):
        """`ActionKind.DRAG` 缺起止坐标时执行器会直接抛异常——不能只给个动作名。"""
        engine = _engine()
        snapshot = _snapshot(visible_layers=_rows(("彩虹1层", False), ("彩虹2层", False)))

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertIsNotNone(intent.drag_from)
        self.assertIsNotNone(intent.drag_to)

    def test_the_gesture_drags_downwards_to_reveal_the_rows_above(self):
        """方向记反了的表现是「一直勾不到」，而且看日志完全正常。

        实机截图证实首次点开时第一可见行是「彩虹1层」，第10~12层在它**上方**，
        所以要让内容往下走（终点 y 大于起点 y）。
        """
        engine = _engine()
        snapshot = _snapshot(visible_layers=_rows(("彩虹1层", False), ("彩虹2层", False)))

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertGreater(intent.drag_to[1], intent.drag_from[1])

    def test_no_endpoints_means_no_gesture_rather_than_a_blind_drag(self):
        engine = _engine()
        snapshot = _snapshot(
            visible_layers=_rows(("彩虹1层", False)), scroll_from=None, scroll_to=None
        )

        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)

        self.assertIsNone(intent)


class 一行都读不出来时不能干等Tests(unittest.TestCase):
    """**这一页唯一的出路是拖动，所以「读不出来就不动」等于永久卡死。**

    实机上就这么停住了：拖了一次之后那一屏五行一行都没读出来（多半是列表停在
    半行位置——行距 55 像素，行内搜索余量 19），于是不产生拖动意图；不拖，列表
    就永远停在那里，下一帧读到的还是同一屏。日志里只有一句
    「还差 …，但没量出拖动坐标，这一帧不拖」，`_log_wait_once` 之后连这句都不再
    出现，20 秒里一片空白，人只能按暂停。

    与「气泡没认出来就多等两帧」不同：那边等一等页面自己会画出来，这边**等不来
    任何变化**。所以读不出来时要接着拖（按上一次的方向），让 `MAX_DIFFICULTY_SCROLLS`
    那道预算去收尾，而不是原地不动。
    """

    def test_按上一次的方向接着拖(self):
        engine = _engine(layers=("第10层",))
        first = engine.step(
            "RECRUIT_DIFFICULTY_PICKER",
            0.95,
            recruit=_snapshot(visible_layers=_rows(("彩虹1层", False))),
        )
        engine.notify_result(first, ActionOutcome.EXECUTED)

        blind = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=_snapshot(visible_layers=())
        )

        self.assertEqual(blind.action, ACTION_SCROLL_DIFFICULTY_LIST)
        self.assertEqual(
            (blind.drag_from, blind.drag_to), (first.drag_from, first.drag_to)
        )

    def test_读不出来也不会一直拖下去(self):
        """预算照吃。否则「读不出来就接着拖」自己变成新的死循环。"""
        engine = _engine(layers=("第10层",))
        first = engine.step(
            "RECRUIT_DIFFICULTY_PICKER",
            0.95,
            recruit=_snapshot(visible_layers=_rows(("彩虹1层", False))),
        )
        engine.notify_result(first, ActionOutcome.EXECUTED)

        actions = []
        for _ in range(MAX_DIFFICULTY_SCROLLS + 1):
            intent = engine.step(
                "RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=_snapshot(visible_layers=())
            )
            actions.append(intent.action)
            engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(actions[-1], ACTION_CLOSE_DIFFICULTY_PICKER)

    def test_一上来就读不出来_放弃筛选去抢队(self):
        """还没拖过就读不出来，连「上一次的方向」都没有——拖哪边都是赌。

        这时按既定取舍办：放弃筛选去抢队。**进错层比整条路线卡死轻**，与
        「没有难度控件就整段跳过」是同一条。
        """
        engine = _engine(layers=("第10层",))

        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=_snapshot(visible_layers=())
        )

        self.assertEqual(intent.action, ACTION_CLOSE_DIFFICULTY_PICKER)

    def test_读不出来的那一屏不算做拖不动(self):
        """`_difficulty_stuck` 判的是「同一屏出现两次 = 列表没动」，而「读不出来」
        两次说明不了任何事情。把它算进去的话，日志会写「已经拖到顶了」——一个
        与事实无关的解释，而排查全靠这句话。
        """
        engine = _engine(layers=("第10层",))
        first = engine.step(
            "RECRUIT_DIFFICULTY_PICKER",
            0.95,
            recruit=_snapshot(visible_layers=_rows(("彩虹1层", False))),
        )
        engine.notify_result(first, ActionOutcome.EXECUTED)

        for _ in range(3):
            intent = engine.step(
                "RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=_snapshot(visible_layers=())
            )
            engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(intent.action, ACTION_SCROLL_DIFFICULTY_LIST)


class 拖动预算要够横穿整张表Tests(unittest.TestCase):
    """一次一行之后，`MAX_DIFFICULTY_SCROLLS` 必须够把整张表从头拖到尾。

    这个数是**按一次拖四行（整屏）定的**：8 次 × 4 行 = 32 行，横穿 25 层绰绰有余。
    改成一次一行之后它没跟着改，于是同一个 8 只够走 8 行——配一头一尾两层
    （例如「第1层」和「彩虹13层」，相隔 24 行）就永远够不着，最后报「拖了 8 次
    仍然找不到」然后放弃筛选。**参数的含义被另一处改动悄悄改掉了**，两处都还
    「对」，合起来才错。

    判据取「层数总数」而不是一个拍脑袋的数：游戏加层时这条会自己变红。
    """

    def test_预算不小于层数总数(self):
        from wechat_helper.difficulty_catalog import RECOGNIZABLE_LAYERS

        self.assertGreaterEqual(MAX_DIFFICULTY_SCROLLS, len(RECOGNIZABLE_LAYERS))


class 招募频道上永远不拖列表Tests(unittest.TestCase):
    """拖动手势现在**每一页都算得出来**（它本来就是纯几何），所以「别在招募频道上
    拖」这条得由状态机管住，而不再靠识别层不给坐标。

    识别层原先拿「行读得出」当「弹框开着」的信号，而那个信号会在列表停在半行位置
    时失效——最需要拖的那一刻反而不给坐标。
    """

    def test_招募频道不产生拖动意图(self):
        engine = _engine(layers=("第10层",))
        snapshot = _snapshot(visible_layers=_rows(("彩虹1层", False)))

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=snapshot)

        self.assertIsNot(intent.kind, ActionKind.DRAG)
        self.assertNotEqual(intent.action, ACTION_SCROLL_DIFFICULTY_LIST)


class SessionMemoryTests(unittest.TestCase):
    """勾过的层要记住——弹框一次只露 5 行。"""

    def test_a_confirmed_tick_is_remembered(self):
        """不记的话，拖走再拖回来会以为它没勾，再点一次就是**取消勾选**。"""
        engine = _engine()
        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第10层", False))),
        )

        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertIn("第10层", engine.session.difficulty_ticked)

    def test_a_rejected_tick_is_not_remembered(self):
        """被门控拒了就是没点上，记下来等于漏勾一层且无迹可寻。"""
        engine = _engine()
        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第10层", False))),
        )

        engine.notify_result(intent, ActionOutcome.REJECTED_COOLDOWN)

        self.assertNotIn("第10层", engine.session.difficulty_ticked)

    def test_filtering_is_marked_done_only_after_the_close_is_confirmed(self):
        engine = _engine(layers=("第10层",))
        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第10层", True))),
        )
        self.assertEqual(intent.action, ACTION_CLOSE_DIFFICULTY_PICKER)

        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertTrue(engine.session.difficulty_filtered)

    def test_看见它已经勾上了也要记住(self):
        """**「我勾的」和「本来就勾着的」一样算数。**

        原先只有 `ACTION_TICK_DIFFICULTY_LAYER` 执行成功那一下才记，屏幕上本来
        就打着勾的层（上一轮勾的、或使用者手工勾的）只在**当前可见**时才算数，
        一滚出视野就又变回「还差」。两层分处一屏的两端时就此拉锯：

            12:59:15 还差 第12层；这一屏看见 第8层✓、第9层✓、第10层✓、第11层✓
            12:59:20 还差 第8层； 这一屏看见 第10层✓、第11层✓、第12层✓
            12:59:23 还差 第12层；这一屏看见 第8层✓ …

        使用者看到的是「12 层明明选上了，程序一直说没选上」，而拖动预算就这么
        被烧光。这里模拟两屏没有交集的情形：先看见 第12层 已勾，再拖到只看得见
        第10、11层 的那一屏——此时不该再认为还差 第12层。
        """
        engine = _engine(layers=("第10层", "第11层", "第12层"))

        engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第12层", True), ("彩虹1层", False))),
        )
        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第10层", True), ("第11层", True))),
        )

        self.assertEqual(intent.action, ACTION_CLOSE_DIFFICULTY_PICKER)

    def test_a_new_round_forgets_the_previous_filtering(self):
        """上一局筛过不代表这一局筛过——回到主城就是新的一轮。"""
        engine = _engine()
        engine.session.difficulty_filtered = True
        engine.session.difficulty_ticked.add("第10层")

        engine.reset_session()

        self.assertFalse(engine.session.difficulty_filtered)
        self.assertEqual(engine.session.difficulty_ticked, set())


class ScrollGiveUpTests(unittest.TestCase):
    """找不到就一直拖 —— 这个死循环必须有底。

    配置里写了一个认不出的层（例如第 6 层还没有字模），或者列表里根本没有那
    一层，`layers_still_to_tick` 永远非空，于是每一帧都产生一个拖动意图。表现
    是弹框里的列表被无休止地拖来拖去，程序**看起来在正常工作**，日志也没有
    任何异常，但这一轮永远进不了队。

    到点就放弃筛选、关掉弹框去抢队——与「没有难度控件就整段跳过」是同一个
    取舍：进错层比整条路线卡死轻得多。
    """

    #: 每拖一次换一屏，模拟**列表真的在动**。
    #:
    #: 原先每次都喂同一屏（彩虹1层、彩虹2层），那是「列表纹丝不动」——现在
    #: 引擎会据此判定「拖到头了」并提前收手，测不到「拖够次数才放弃」这条。
    #: 两件事该分开测：这个类测次数预算，`难度列表两个方向都能拖` 测拖不动。
    _屏 = (
        ("彩虹1层", "彩虹2层"),
        ("彩虹3层", "彩虹4层"),
        ("彩虹5层", "彩虹6层"),
        ("彩虹7层", "彩虹8层"),
        ("彩虹9层", "彩虹10层"),
        ("彩虹11层", "彩虹12层"),
        ("彩虹13层", "彩虹12层"),
        ("彩虹10层", "彩虹11层"),
        ("彩虹8层", "彩虹9层"),
        ("彩虹6层", "彩虹7层"),
    )

    def setUp(self) -> None:
        self._屏号 = 0

    def _scroll_once(self, engine):
        names = self._屏[self._屏号 % len(self._屏)]
        self._屏号 += 1
        snapshot = _snapshot(
            visible_layers=_rows(*((name, False) for name in names))
        )
        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snapshot)
        if intent is not None:
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        return intent

    def test_gives_up_after_a_bounded_number_of_scrolls(self):
        engine = _engine(layers=("第10层",))

        actions = [self._scroll_once(engine).action for _ in range(MAX_DIFFICULTY_SCROLLS + 1)]

        self.assertEqual(actions[-1], ACTION_CLOSE_DIFFICULTY_PICKER)
        self.assertEqual(set(actions[:-1]), {ACTION_SCROLL_DIFFICULTY_LIST})

    def test_finding_a_layer_resets_the_patience(self):
        """拖到东西了就说明方向没错，不该把这些拖动算进"白拖"的账里。"""
        engine = _engine(layers=("第10层", "第11层"))
        for _ in range(MAX_DIFFICULTY_SCROLLS - 1):
            self._scroll_once(engine)

        ticked = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=_snapshot(visible_layers=_rows(("第10层", False), ("彩虹1层", False))),
        )
        engine.notify_result(ticked, ActionOutcome.EXECUTED)

        self.assertEqual(self._scroll_once(engine).action, ACTION_SCROLL_DIFFICULTY_LIST)

    def test_a_new_round_starts_with_full_patience(self):
        engine = _engine(layers=("第10层",))
        for _ in range(MAX_DIFFICULTY_SCROLLS + 1):
            self._scroll_once(engine)

        engine.reset_session()

        self.assertEqual(self._scroll_once(engine).action, ACTION_SCROLL_DIFFICULTY_LIST)


class KickedOutTests(unittest.TestCase):
    """被队长请离。

    使用者说明：队长嫌你战力不够会把你请离，而**请离回到的是「当初打开匹配
    对话框时所在的那个历史页面」，不是某个固定页面**——对我们这条流程来说通常
    是招募频道，但也可能是合作待机页甚至领地页，取决于当时是从哪儿进的队。

    因此判据是「从等待页离开，且不是去战斗」，而不是「到达了某个特定页面」。
    写死目标页面的话，最常见的那条路径（回到招募频道接着抢）反而识别不出来。

    这是队员路线的常态事件，不是异常：
    - **不暂停**，回到哪儿就从哪儿接着找队；
    - **不计入每日局数**——连战斗都没开始；
    - **本轮会话变量清掉**，尤其是「难度已筛选」。这一条不是因为筛选一定失效
      （回到招募频道时筛选很可能还在），而是因为**重新确认一次几乎不花钱**：
      弹框打开后检测器读得到每一行的勾选状态，还勾着就立刻关掉，被清掉了就
      补勾。留着标记去赌它还在，赌错了就是整轮都在抢别的层的队伍。
    """

    _BACK_OUT_STATES = ("RECRUIT_CHANNEL", "COOP_IDLE", "MAIN_CITY", "HOME")

    def test_leaving_the_waiting_page_for_anywhere_but_battle_is_a_kick(self):
        for state in self._BACK_OUT_STATES:
            with self.subTest(回到=state):
                engine = _engine()
                engine.step("MEMBER_WAITING", 0.95)

                with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
                    engine.step(state, 0.95, recruit=_snapshot())

                self.assertTrue(
                    any("请离" in line for line in caught.output),
                    msg=f"回到 {state} 没被认出是请离：{caught.output}",
                )

    def test_a_transient_unknown_frame_does_not_hide_the_kick(self):
        """页面切换本来就会经过认不出的画面——中间隔一帧就漏判的话，

        最常见的那条路径反而永远识别不出来。
        """
        engine = _engine()
        engine.step("MEMBER_WAITING", 0.95)
        engine.step(UNKNOWN_STATE, 0.95)

        with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertTrue(any("请离" in line for line in caught.output))

    def test_starting_the_battle_is_not_a_kick(self):
        """队长真的开局了才是正常路径，这里说「被请离」就是在误导。"""
        engine = _engine()
        engine.step("MEMBER_WAITING", 0.95)

        with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
            engine.step("BATTLE", 0.95)
            logging.getLogger("wechat_helper.team_workflow").info("占位")

        self.assertFalse(any("请离" in line for line in caught.output))

    def test_the_log_says_where_it_actually_landed(self):
        """回到哪儿是变的。写死一个页面名，看日志的人会照着去找错地方。"""
        engine = _engine()
        engine.step("MEMBER_WAITING", 0.95)

        with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertTrue(any("RECRUIT_CHANNEL" in line for line in caught.output))

    def test_the_route_carries_on_from_wherever_it_landed(self):
        engine = _engine(layers=())

        engine.step("MEMBER_WAITING", 0.95)
        intent = engine.step(
            "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(300, 700))
        )

        self.assertEqual(intent.action, ACTION_JOIN_TEAM)
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_a_kicked_round_does_not_burn_a_daily_battle(self):
        class _Progress:
            reached_limit = False

            def __init__(self):
                self.completed = 0

            def record_completed(self):
                self.completed += 1

            def describe(self):
                return f"{self.completed}"

        progress = _Progress()
        engine = _engine()
        engine.daily_progress = progress
        engine.step("MEMBER_WAITING", 0.95)

        engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertEqual(progress.completed, 0)

    def test_the_difficulty_filter_is_verified_again(self):
        """回到招募频道时筛选**很可能还在**，但重新确认一次几乎不花钱：

        弹框打开后能读到每一行的勾选状态，还勾着就立刻关掉。留着标记去赌它
        还在，赌错了就是整轮都在抢别的层的队伍。
        """
        engine = _engine()
        engine.session.difficulty_filtered = True
        engine.session.difficulty_ticked.add("第10层")
        engine.step("MEMBER_WAITING", 0.95)

        engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertFalse(engine.session.difficulty_filtered)
        self.assertEqual(engine.session.difficulty_ticked, set())

    def test_the_captain_route_does_not_report_being_kicked(self):
        """队长不会被请离——在那边说这句话只会误导。"""
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6
        )
        engine.step("TEAM_READY", 0.95)

        with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
            engine.step("MAIN_CITY", 0.95)
            logging.getLogger("wechat_helper.team_workflow").info("占位")

        self.assertFalse(any("请离" in line for line in caught.output))


if __name__ == "__main__":
    unittest.main()


class PointlessSummonGuardTests(unittest.TestCase):
    """棋盘明明满了却一直点召唤——这个死循环必须有底。

    实机撞上的：队员棋盘上有一格（格 1）锁着却被读成空的，于是程序永远认为
    还有空位，一帧接一帧地点「召唤」。点下去什么也不会发生（真的没位置），
    棋盘状态一成不变，于是下一帧继续点。日志里全是
    「动作『召唤按钮』结果：executed」，看起来一切正常。

    根因在视觉层（格 0/1 锁着时判不准，见 `docs/待解决问题.md` 七），短期修不掉；
    但**不该让一个识别缺陷变成无限循环**。这里的判据不依赖任何规则推算，只看
    观测事实：召唤了几次而场上英雄数一点没涨，那这个「空位」就是假的。

    停的只是召唤。强化、合成照常——真有可合成的对子仍然会合，合掉之后腾出位置，
    英雄数一变这个计数就清零，召唤自然恢复。
    """

    def _battle(self, *, occupied, unlocked=9, merge_pair=None):
        from wechat_helper.policy.battle_policy import BattleSnapshot

        return BattleSnapshot(
            hero_count=occupied,
            unlocked_slots=unlocked,
            occupied_slots=occupied,
            merge_pair=merge_pair,
            can_afford_summon=True,
            can_afford_upgrade=False,
            summon_cost=110,
            upgrade_cost=900,
        )

    def _summon_round(self, engine, occupied, unlocked=9):
        intent = engine.step(
            "BATTLE", 0.95, battle=self._battle(occupied=occupied, unlocked=unlocked)
        )
        if intent is not None:
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        return intent

    def test_stops_summoning_once_it_is_clearly_going_nowhere(self):
        engine = _engine()

        actions = [self._summon_round(engine, 8) for _ in range(MAX_POINTLESS_SUMMONS + 2)]

        self.assertEqual(actions[0].action, ACTION_SUMMON)
        self.assertIsNone(actions[-1], msg=f"仍在召唤：{[getattr(a, 'action', None) for a in actions]}")

    def test_it_never_pauses_the_run(self):
        """停的只是召唤这一个动作，不是整条流程——战斗还得打下去。"""
        engine = _engine()

        for _ in range(MAX_POINTLESS_SUMMONS + 2):
            self._summon_round(engine, 8)

        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_a_summon_that_actually_lands_resets_the_patience(self):
        """真的召出来了就说明位置是真的，先前那些不算白点。"""
        engine = _engine()
        for _ in range(MAX_POINTLESS_SUMMONS - 1):
            self._summon_round(engine, 8)

        # 用 10 格：占用 9 时仍有空位，否则"棋盘满了"本来就不该召唤，
        # 测的就成了另一回事。
        self._summon_round(engine, 9, unlocked=10)

        self.assertEqual(self._summon_round(engine, 9, unlocked=10).action, ACTION_SUMMON)

    def test_merging_still_happens_after_summoning_is_given_up(self):
        """合成不受影响——合掉一对腾出位置，正是走出这个局面的唯一出路。"""
        from wechat_helper.team_workflow import ACTION_MERGE

        engine = _engine()
        engine._slot_point = lambda index: (100 + index, 200)  # noqa: SLF001
        for _ in range(MAX_POINTLESS_SUMMONS + 2):
            self._summon_round(engine, 8)

        intent = engine.step("BATTLE", 0.95, battle=self._battle(occupied=8, merge_pair=(2, 5)))

        self.assertEqual(intent.action, ACTION_MERGE)

    def test_a_new_battle_starts_with_full_patience(self):
        engine = _engine()
        for _ in range(MAX_POINTLESS_SUMMONS + 2):
            self._summon_round(engine, 8)

        engine.reset_session()

        self.assertEqual(self._summon_round(engine, 8).action, ACTION_SUMMON)


class 彩虹层要先点准备Tests(unittest.TestCase):
    """从彩虹1层起，队员进去不是干等，而是**要先点「准备」**队长才开得了局。

    非彩虹层那颗按钮写「等待队长进入挑战」，是纯提示；彩虹层换成「准备」/
    「取消准备」。三张脸由 `MemberWaitingDetector` 分辨，这里只验分派：

    - 只有「准备」产生点击意图，且用视觉层现场给的坐标（`CLICK_AT`）；
    - 「取消准备」**绝不能**产生意图——点了就退回未准备，下一帧再点，无限 toggle；
    - 认不出（`None`）也不点：这一页的两个方向不对称，不点只是干等，点错是死循环。
    """

    def _snapshot(self, button):
        from wechat_helper.policy.member_policy import MemberWaitingSnapshot

        return MemberWaitingSnapshot(button=button, button_point=(280, 940))

    def test_未准备时点准备(self):
        from wechat_helper.policy.member_policy import ReadyButton

        engine = _engine()

        intent = engine.step(
            "MEMBER_WAITING", 0.95, member_waiting=self._snapshot(ReadyButton.READY)
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (280, 940))

    def test_已准备时什么都不点(self):
        from wechat_helper.policy.member_policy import ReadyButton

        engine = _engine()

        intent = engine.step(
            "MEMBER_WAITING",
            0.95,
            member_waiting=self._snapshot(ReadyButton.CANCEL_READY),
        )

        self.assertIsNone(intent)

    def test_非彩虹层什么都不点(self):
        from wechat_helper.policy.member_policy import ReadyButton

        engine = _engine()

        intent = engine.step(
            "MEMBER_WAITING",
            0.95,
            member_waiting=self._snapshot(ReadyButton.WAITING_CAPTAIN),
        )

        self.assertIsNone(intent)

    def test_认不出按钮时什么都不点(self):
        from wechat_helper.policy.member_policy import MemberWaitingSnapshot

        engine = _engine()

        for snapshot in (None, MemberWaitingSnapshot()):
            with self.subTest(快照=snapshot):
                self.assertIsNone(
                    engine.step("MEMBER_WAITING", 0.95, member_waiting=snapshot)
                )

    def test_队长路线不碰这一页(self):
        """队长在彩虹层看到的仍是「挑战」，这一页不属于他。"""
        from wechat_helper.policy.member_policy import ReadyButton

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6
        )

        intent = engine.step(
            "MEMBER_WAITING", 0.95, member_waiting=self._snapshot(ReadyButton.READY)
        )

        self.assertIsNone(intent)


class 准备点不动就退队Tests(unittest.TestCase):
    """队伍已经没了、游戏却没把你踢出队时，「准备」点下去毫无反应。

    使用者报的实机现象（2026-08-31）：卡在等待页，怎么点都不动，而队伍其实
    早就散了。这一页原先**一份点击预算都没有**——只要按钮还写着「准备」就每帧
    点一次，于是会永远点下去，与「加入按钮连点 11 下」是同一类，只是那边后来
    补了预算、这边没有。

    判据与别处一致：**数「真的点出去了」的次数，不数帧、也不数意图。** 门控
    拒绝（窗口失焦、冷却未到）那一下根本没发出去，下一帧就可能过，算进去这道
    闸会变成摆设。

    清零只认**正面证据**——按钮变成「取消准备」说明这一下生效了。不拿「离开
    这一页」当清零：页面来回切是常态，那样会把预算清成摆设。
    """

    def _snapshot(self, button, point=(280, 940)):
        from wechat_helper.policy.member_policy import MemberWaitingSnapshot

        return MemberWaitingSnapshot(button=button, button_point=point)

    def _press(self, engine, outcome=ActionOutcome.EXECUTED):
        """走一帧「按钮还写着准备」，把结果回填给引擎。"""
        from wechat_helper.policy.member_policy import ReadyButton

        intent = engine.step(
            "MEMBER_WAITING", 0.95, member_waiting=self._snapshot(ReadyButton.READY)
        )
        if intent is not None:
            engine.notify_result(intent, outcome)
        return intent

    def test_点满预算之前照常点准备(self):
        engine = _engine()

        for 第几下 in range(1, MAX_READY_ATTEMPTS):
            with self.subTest(第几下=第几下):
                intent = self._press(engine)
                self.assertEqual(intent.action, ACTION_PRESS_READY)

    def test_点满预算就改点退队(self):
        engine = _engine()
        for _ in range(MAX_READY_ATTEMPTS):
            self._press(engine)

        from wechat_helper.policy.member_policy import ReadyButton

        intent = engine.step(
            "MEMBER_WAITING", 0.95, member_waiting=self._snapshot(ReadyButton.READY)
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_LEAVE_TEAM)

    def test_准备生效就清零并且绝不退队(self):
        """按钮变成「取消准备」= 这一下真的生效了，正常等队长开局。"""
        from wechat_helper.policy.member_policy import ReadyButton

        engine = _engine()
        for _ in range(MAX_READY_ATTEMPTS):
            self._press(engine)

        已准备 = engine.step(
            "MEMBER_WAITING",
            0.95,
            member_waiting=self._snapshot(ReadyButton.CANCEL_READY),
        )
        self.assertIsNone(已准备, "已准备时这一页不该产生任何动作")

        # 计数清零之后，再回到「准备」要重新数满才退队。
        self.assertEqual(self._press(engine).action, ACTION_PRESS_READY)

    def test_被门控拒绝的那几下不吃预算(self):
        """那一下根本没发出去，与「点了没反应」是两回事。"""
        engine = _engine()

        for _ in range(MAX_READY_ATTEMPTS + 3):
            intent = self._press(engine, ActionOutcome.REJECTED_COOLDOWN)
            self.assertEqual(intent.action, ACTION_PRESS_READY)

    def test_新的一轮重新给满预算(self):
        engine = _engine()
        for _ in range(MAX_READY_ATTEMPTS):
            self._press(engine)

        engine.reset_session()

        self.assertEqual(self._press(engine).action, ACTION_PRESS_READY)

    def test_认不出按钮时既不点准备也不点退队(self):
        """不点只是干等；点退队则是拿一个没读懂的页面去做有后果的事。"""
        from wechat_helper.policy.member_policy import MemberWaitingSnapshot

        engine = _engine()
        for _ in range(MAX_READY_ATTEMPTS):
            self._press(engine)

        for snapshot in (None, MemberWaitingSnapshot()):
            with self.subTest(快照=snapshot):
                self.assertIsNone(
                    engine.step("MEMBER_WAITING", 0.95, member_waiting=snapshot)
                )

    def test_非彩虹层不受这道闸影响(self):
        """那颗按钮是纯提示，压根点不动，也就无所谓「点了没反应」。"""
        from wechat_helper.policy.member_policy import ReadyButton

        engine = _engine()
        for _ in range(MAX_READY_ATTEMPTS + 2):
            self.assertIsNone(
                engine.step(
                    "MEMBER_WAITING",
                    0.95,
                    member_waiting=self._snapshot(ReadyButton.WAITING_CAPTAIN),
                )
            )


class 难度列表两个方向都能拖Tests(unittest.TestCase):
    """修的是使用者实机看到的「滑到第一层，然后还一直往上拖」。"""

    def _snapshot(self, names, **kw):
        rows = tuple(DifficultyRow(name=n, ticked=False, point=(100, 200)) for n in names)
        return _snapshot(
            visible_layers=rows, scroll_from=(296, 679), scroll_to=(296, 915), **kw
        )

    def _engine_for(self, layers):
        controller = RuntimeController()
        controller.start()
        return TeamWorkflowEngine(
            controller=controller,
            team_mode=TeamMode.MEMBER_JOIN,
            min_confidence=0.6,
            difficulty_layers=layers,
        )

    def test_目标在上面时往上翻(self):
        engine = self._engine_for(("第10层",))

        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=self._snapshot(("彩虹1层", "彩虹2层", "彩虹3层")),
        )

        self.assertEqual(intent.kind, ActionKind.DRAG)
        self.assertLess(intent.drag_from[1], intent.drag_to[1], msg="内容往下走 = 视野往上")

    def test_目标在下面时往下翻(self):
        """这一支原先不存在：方向写死，配彩虹高层就一路翻到第1层再也回不来。"""
        engine = self._engine_for(("彩虹8层",))

        intent = engine.step(
            "RECRUIT_DIFFICULTY_PICKER", 0.95,
            recruit=self._snapshot(("彩虹1层", "彩虹2层", "彩虹3层")),
        )

        self.assertEqual(intent.kind, ActionKind.DRAG)
        self.assertGreater(
            intent.drag_from[1], intent.drag_to[1], msg="内容往上走 = 视野往下"
        )

    def test_列表拖不动了就不再往同一边拖(self):
        """到顶/到底之后继续拖是纯浪费——使用者看到的就是这一段。

        判定要求**连续三帧完全一样**，不是两帧：拖动之后画面未必立刻刷新（惯性
        滚动、点击后等待恰好落在动画中间），一帧相同就收手会把正常滚动误判成
        卡住、提前放弃筛选。这里照那个容差喂满。
        """
        engine = self._engine_for(("第10层",))
        top = self._snapshot(("第1层", "第2层", "第3层", "第4层", "第5层"))

        intents = []
        for _ in range(3):
            intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=top)
            intents.append(intent)
            if intent is not None:
                engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(intents[0].kind, ActionKind.DRAG, msg="第一次当然要拖")
        self.assertNotEqual(
            getattr(intents[-1], "kind", None),
            ActionKind.DRAG,
            msg="同一屏连着三帧一样，说明列表没动，不该再往同一边拖",
        )
        self.assertEqual(intents[-1].action, ACTION_CLOSE_DIFFICULTY_PICKER)
