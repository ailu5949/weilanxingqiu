# -*- coding: utf-8 -*-
"""队长招募路线（`TeamMode.CAPTAIN_RECRUIT`）的端到端整合测试。

各部件的单元测试已分别覆盖各自职责，本文件专门验证**它们能接在一起**——
这类「接缝」问题（动作名与区域名对不上、状态版本号没同步、执行结果没回填）
恰恰是分头单测各自通过、合起来却跑不通的典型来源。

链路：真实截图 → `TeamLobbyDetector` → `TeamLobbySnapshot`
     → `TeamWorkflowEngine`（产生意图）→ `ActionExecutor`（安全门控）
     → `notify_result` 回填 → 幂等标记置位。

票券数字仍待 Task 7 的数字识别接入，本测试在链路中显式补上票券数量，
以便验证「票券充足」这条主路径；「票券未识别导致暂停」由
`tests/test_team_ready.py` 覆盖。
"""
from __future__ import annotations

from dataclasses import replace
import unittest

from PIL import Image

from wechat_helper.actions import ActionExecutor, ActionOutcome
from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config
from wechat_helper.lobby_detector import DEFAULT_SCREENSHOT_ROOT, TeamLobbyDetector
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_BULK_INVITE,
    ACTION_ENTER_COOP_MODE,
    ACTION_OPEN_INVITE_LIST,
    ACTION_CLOSE_CHEST,
    ACTION_PUBLISH_RECRUIT,
    ACTION_RETURN_TO_LOBBY,
    ACTION_RETURN_TO_TERRITORY,
    ACTION_START_BATTLE,
    ACTION_START_CHALLENGE,
    TeamWorkflowEngine,
)
from wechat_helper.vision import Region

JOINED_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图5_匹配成功.png"

#: 队长招募路线会产生的全部点击动作。
CAPTAIN_RECRUIT_ACTIONS = (
    ACTION_RETURN_TO_TERRITORY,
    ACTION_ENTER_COOP_MODE,
    ACTION_START_CHALLENGE,
    ACTION_OPEN_INVITE_LIST,
    ACTION_PUBLISH_RECRUIT,
    ACTION_BULK_INVITE,
    ACTION_START_BATTLE,
    ACTION_CLOSE_CHEST,
    ACTION_RETURN_TO_LOBBY,
)


def _center(region: Region, width: int, height: int) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(width, height)
    return (left + right) // 2, (top + bottom) // 2


def _click_points(regions: dict[str, Region], size: tuple[int, int]) -> dict[str, tuple[int, int]]:
    """按动作名从区域配置生成点击点——动作名与区域名必须一一对应。"""
    return {action: _center(regions[action], *size) for action in CAPTAIN_RECRUIT_ACTIONS}


class ActionNamingConsistencyTests(unittest.TestCase):
    def test_every_captain_recruit_action_has_a_matching_region(self):
        """引擎产生的动作名必须都能在区域配置里找到同名区域。

        两者对不上时，动作会在执行器的「未登记坐标」门控处被拒——流程看起来
        在跑却什么也点不动，且单测各自都是绿的。
        """
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)

        missing = [action for action in CAPTAIN_RECRUIT_ACTIONS if action not in regions]

        self.assertEqual(missing, [], msg=f"这些动作在 config/regions.json 中没有同名区域：{missing}")


class TeamReadyToChallengeTests(unittest.TestCase):
    def test_real_screenshot_drives_challenge_click_through_executor(self):
        frame = Image.open(JOINED_LOBBY)
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = TeamLobbyDetector.build(
            regions=regions, screenshot_root=DEFAULT_SCREENSHOT_ROOT
        )
        # 票券数字待 Task 7 接入，这里显式补齐以验证「票券充足」主路径。
        lobby = replace(detector.detect(frame), challenge_tickets=3)

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(controller=controller, min_confidence=0.88)
        clicks: list[tuple[int, int, int]] = []
        executor = ActionExecutor(
            controller=controller,
            click_points=_click_points(regions, frame.size),
            window_title="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: clicks.append((hwnd, x, y)),
            dry_run=False,
            min_confidence=0.88,
        )

        intent = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)
        self.assertIsNotNone(intent, msg="队友已加入且票券充足时应产生挑战意图")

        executor.confirm_state(engine.current_state, engine.state_version)
        outcome = executor.execute(intent)
        engine.notify_result(intent, outcome)

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(len(clicks), 1)
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertTrue(engine.session.challenge_started)

    def test_second_tick_does_not_click_challenge_again(self):
        """挑战成功后再来一帧 TEAM_READY，不得重复点击（一局只挑战一次）。"""
        frame = Image.open(JOINED_LOBBY)
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = TeamLobbyDetector.build(
            regions=regions, screenshot_root=DEFAULT_SCREENSHOT_ROOT
        )
        lobby = replace(detector.detect(frame), challenge_tickets=3)

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(controller=controller, min_confidence=0.88)
        clicks: list[tuple[int, int, int]] = []
        executor = ActionExecutor(
            controller=controller,
            click_points=_click_points(regions, frame.size),
            window_title="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: clicks.append((hwnd, x, y)),
            dry_run=False,
            min_confidence=0.88,
        )

        first = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)
        executor.confirm_state(engine.current_state, engine.state_version)
        engine.notify_result(first, executor.execute(first))

        second = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        self.assertIsNone(second)
        self.assertEqual(len(clicks), 1)


if __name__ == "__main__":
    unittest.main()
