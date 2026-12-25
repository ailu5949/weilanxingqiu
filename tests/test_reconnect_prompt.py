# -*- coding: utf-8 -*-
"""战斗中掉线的「多次重连失败，是否继续重连？」提示框（实机 2026-12-25 12:33 因认不出而暂停）。"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_CONFIRM_RECONNECT,
    FINISH_IN_PLACE_STATES,
    TEAM_STATES,
    TeamWorkflowEngine,
)

_SHOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "断线重连" / "多次重连失败提示.png"


class 重连提示Tests(unittest.TestCase):
    def test_认得出且归合作引擎收尾(self) -> None:
        签名 = load_page_signatures()
        状态 = AnchorPageClassifier(签名, build_anchor_matcher(签名)).classify(Image.open(_SHOT).convert("RGB"))
        self.assertEqual(状态.state, "NETWORK_RECONNECT_PROMPT")
        self.assertIn("NETWORK_RECONNECT_PROMPT", TEAM_STATES)
        self.assertIn("NETWORK_RECONNECT_PROMPT", FINISH_IN_PLACE_STATES)

    def test_点确定继续重连(self) -> None:
        c = RuntimeController()
        c.start()
        for mode in (TeamMode.MEMBER_JOIN, TeamMode.CAPTAIN_RECRUIT):
            e = TeamWorkflowEngine(controller=c, team_mode=mode, min_confidence=0.6)
            intent = e.step("NETWORK_RECONNECT_PROMPT", 0.95)
            self.assertIsNotNone(intent)
            self.assertEqual(intent.action, ACTION_CONFIRM_RECONNECT)


if __name__ == "__main__":
    unittest.main()
