# -*- coding: utf-8 -*-
"""队员路线在状态机里的分支：主城 → 聊天窗 → 招募频道 → 抢队 → 等队长开局。

与队长路线的取舍在这里第二次分岔（第一次在 `policy/member_policy.py`）：

- **抢不到队伍不是异常。** 招募列表动态刷新、很多人抢，点空是常态。因此
  「这一帧没有可点的加入按钮」既不暂停也不报警，下一帧接着来；
- **难度筛选可以整段跳过。** 关卡打得少的账号根本没有那个控件，跳过它最坏
  是进到别的层的队伍，而暂停的代价是整条路线在这类账号上完全不可用；
- **但弹框已经打开却读不出内容，仍然暂停。** 那是自己点开的页面，读不出说明
  识别出了问题，与 `pause_battle_snapshot_missing` 一类同等对待。

队员**永远不点**「退队」，也永远不产生「挑战」意图——开局是队长的事。
"""
from __future__ import annotations

import logging
import unittest

from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.policy.member_policy import DifficultyRow, RecruitSnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_CLOSE_DIFFICULTY_PICKER,
    ACTION_ENTER_COOP_MODE,
    ACTION_JOIN_TEAM,
    ACTION_OPEN_CHAT,
    ACTION_OPEN_DIFFICULTY_PICKER,
    ACTION_SCROLL_DIFFICULTY_LIST,
    ACTION_SWITCH_TO_RECRUIT_TAB,
    ACTION_TICK_DIFFICULTY_LAYER,
    MAX_DIFFICULTY_SCROLLS,
    TeamWorkflowEngine,
)


def _engine(*, layers=("第10层", "第11层", "第12层")) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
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
        engine = _engine(layers=())

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot())

        self.assertEqual(intent.action, ACTION_JOIN_TEAM)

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

    def test_the_member_route_still_fights_and_still_stops_on_defeat(self):
        """战斗、宝箱、结算三段两条路线完全一样，尤其是失败要暂停。"""
        engine = _engine()

        intent = engine.step("FAILURE_RESULT", 0.95)

        self.assertIsNone(intent)
        self.assertEqual(engine._controller.state, RuntimeState.PAUSED)  # noqa: SLF001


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

    def _scroll_once(self, engine):
        snapshot = _snapshot(visible_layers=_rows(("彩虹1层", False), ("彩虹2层", False)))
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

    使用者说明：队长嫌你战力不够会把你请离，**请离会直接退回领地页**，得重新
    走一遍找队流程。

    这是队员路线特有的常态事件，不是异常：
    - **不暂停。** 被请离只是这一轮白跑了，重新去抢队就是了；
    - **不计入每日局数。** 那个额度是给打完的局用的，连战斗都没开始；
    - **本轮的会话变量必须清掉**，尤其是「难度已筛选」——新一轮要重新筛，
      否则弹框永远不会再打开，等于第一次之后再也没有难度筛选。

    这三条里前两条本来就成立（回到主城会重置会话、局数只在离开胜利结算时记），
    真正加的是**把它说出来**：日志里只看到「主城 → 合作模式」的话，人会以为
    流程正常推进，而实际是被踢了一脚又从头开始。
    """

    def _kick(self, engine):
        engine.step("MEMBER_WAITING", 0.95)
        return engine.step("MAIN_CITY", 0.95)

    def test_the_route_restarts_instead_of_pausing(self):
        engine = _engine()

        intent = self._kick(engine)

        self.assertEqual(intent.action, ACTION_ENTER_COOP_MODE)
        self.assertEqual(engine._controller.state, RuntimeState.RUNNING)  # noqa: SLF001

    def test_being_kicked_is_said_out_loud(self):
        engine = _engine()

        with self.assertLogs("wechat_helper.team_workflow", level="INFO") as caught:
            self._kick(engine)

        self.assertTrue(
            any("请离" in line for line in caught.output),
            msg=f"被请离没有记录，日志里只有：{caught.output}",
        )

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

        self._kick(engine)

        self.assertEqual(progress.completed, 0)

    def test_the_new_round_filters_difficulty_again(self):
        """不清这个标记的话，第一轮之后就再也不会打开难度筛选了。"""
        engine = _engine()
        engine.session.difficulty_filtered = True
        engine.session.difficulty_ticked.add("第10层")

        self._kick(engine)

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
