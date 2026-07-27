# -*- coding: utf-8 -*-
"""``wechat_helper.lobby_detector`` 的单元测试。

这是**第一个直接吃真实游戏截图**的视觉层测试：用 `用户游戏截图/` 下的
两张真实窗口截图作为输入，验证检测器能把画面变成
:class:`~wechat_helper.policy.team_policy.TeamLobbySnapshot`——

- `Windows图3_组队大厅.png`：空大厅，右侧是「＋邀请」占位，队友未加入；
- `Windows图5_匹配成功.png`：队友已加入，右侧是玩家卡片且出现「请离」按钮。

检测器只负责「画面 → 结构化数据」，是否能挑战仍由
`policy.team_policy.decide_challenge` 判断，两者的分工不在本测试中混淆。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config
from wechat_helper.lobby_detector import DEFAULT_SCREENSHOT_ROOT, TeamLobbyDetector
from wechat_helper.policy.team_policy import (
    ChallengeDecision,
    decide_challenge,
    is_teammate_joined,
)

EMPTY_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图3_组队大厅.png"
JOINED_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图5_匹配成功.png"


def _detector() -> TeamLobbyDetector:
    return TeamLobbyDetector.build(
        regions=load_regions_config(DEFAULT_REGIONS_CONFIG_PATH),
        screenshot_root=DEFAULT_SCREENSHOT_ROOT,
    )


class JoinedLobbyTests(unittest.TestCase):
    def test_detects_teammate_joined_on_real_screenshot(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertFalse(snapshot.invite_placeholder_visible)
        self.assertTrue(snapshot.teammate_card_visible)
        self.assertTrue(snapshot.kick_button_visible)
        self.assertTrue(is_teammate_joined(snapshot))


class EmptyLobbyTests(unittest.TestCase):
    def test_detects_empty_lobby_as_not_joined_on_real_screenshot(self):
        snapshot = _detector().detect(Image.open(EMPTY_LOBBY))

        self.assertTrue(snapshot.invite_placeholder_visible)
        self.assertFalse(snapshot.teammate_card_visible)
        self.assertFalse(snapshot.kick_button_visible)
        self.assertFalse(is_teammate_joined(snapshot))


class TicketRecognitionNotImplementedTests(unittest.TestCase):
    """票券数字尚未接入 OCR：必须如实返回「未识别」，不能猜一个数。

    `decide_challenge` 会因此暂停（`PAUSE_TICKET_UNKNOWN`），这是有意的——
    确认不了「票券大于零」就不许挑战，宁可停也不消耗挑战票。
    """

    def test_ticket_count_is_reported_as_unknown(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertIsNone(snapshot.challenge_tickets)

    def test_joined_lobby_still_pauses_because_ticket_is_unknown(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.PAUSE_TICKET_UNKNOWN)


class NicknameIndependenceTests(unittest.TestCase):
    """队友卡片检测不得依赖昵称与战力数字——换个队友必须照样认出来。

    因此模板取卡片左边缘的纯色窄条，而不是含文字的整块区域。这里用
    「把卡片中部的文字区域涂掉」来模拟换了一个昵称完全不同的队友。
    """

    def test_still_detects_card_when_nickname_area_is_overwritten(self):
        frame = Image.open(JOINED_LOBBY).convert("RGB")
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        card = regions["队友区域"]
        width, height = frame.size
        left, top, right, bottom = card.to_pixels(width, height)
        # 只涂掉中间 70%，保留左右边缘——模拟昵称/战力变化。
        inner_left = left + int((right - left) * 0.15)
        inner_right = right - int((right - left) * 0.15)
        frame.paste((120, 120, 120), (inner_left, top, inner_right, bottom))

        snapshot = _detector().detect(frame)

        self.assertTrue(snapshot.teammate_card_visible)


if __name__ == "__main__":
    unittest.main()
