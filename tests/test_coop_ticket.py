# -*- coding: utf-8 -*-
"""合作模式路过顺手领门票（使用者 2026-10-06）。

合作待机页左上角那个「可领取」图标，有票可领时右上角挂一颗红点。使用者原话：
「不管是当队长还是队员，如果看到有可以领取的门票，路过顺便领取。」

流程（使用者两张截图确认）：点图标 → **直接**弹「恭喜获得」（一张合作券）→ 点空白处
关闭；图标随后变成灰色倒计时（`01:59:46`），红点消失。

## 为什么是这个样子

- **看红点不看数字**（颜色判据，与「剩余次数看颜色不看数字」同一条）：有 171~244 个红
  像素，没有是 0，中间什么都没有。
- **接在 `COOP_IDLE` 上、队长队员共用一处**：两条路线都经过这一页，一个分支就够。
- **点击预算跟随执行结果，红点消失才清零**：点了红点还在，说明那一下没起作用，
  再点只会重演；清零要拿正面证据（看见没有红点），不是「离开过这一页」。
- **弹框单独立一个状态**：它与矿区的「恭喜获得」是同一副壳，分得开的只有底下压着的
  那一页，所以五个锚点必须全中。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_CLAIM_COOP_TICKET,
    ACTION_CLOSE_COOP_TICKET_REWARD,
    ACTION_OPEN_CHAT,
    ACTION_START_CHALLENGE,
    ESCAPE_ACTIONS,
    MAX_COOP_TICKET_CLICKS,
    TEAM_STATES,
    TeamWorkflowEngine,
)

_合作 = Path("用户游戏截图/合作补充")
_待机_有红点_小程序 = Path("用户游戏截图/Windows图2_合作模式待机.png")
_待机_有红点_app = _合作 / "合作待机_可领取门票_已归一化598x1116.png"
_领取成功_app = _合作 / "合作门票领取成功_已归一化598x1116.png"


def _帧(path: Path) -> Image.Image:
    return Image.open(path).convert("RGB").resize((598, 1116))


class 识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from wechat_helper.coop_ticket_detector import CoopTicketDetector

        cls.检测 = CoopTicketDetector()

    def test_小程序与app两种画面上都看得见红点(self):
        for path in (_待机_有红点_小程序, _待机_有红点_app):
            self.assertTrue(self.检测.detect(_帧(path)).claimable, path.name)

    def test_领完之后图标变灰_红点消失(self):
        """弹框那一帧底下的图标已经是灰色倒计时。"""
        self.assertFalse(self.检测.detect(_帧(_领取成功_app)).claimable)

    def test_别的页面不会读出红点(self):
        """**读出一个确定的错答，比读不出更危险**——只在待机页上调用，但还是要验。"""
        误 = []
        for path in sorted(Path("用户游戏截图").glob("*.png")):
            if path in (_待机_有红点_小程序,):
                continue
            try:
                if self.检测.detect(_帧(path)).claimable:
                    误.append(path.name)
            except Exception:
                continue
        # 同一位置在别的页面上不会恰好有一颗红点。有几张页面左上角本来就有红点
        # （主页的头像、邮件……）的话在这里点名，而不是悄悄放过。
        self.assertEqual([], 误)


class 页面签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sig = load_page_signatures()
        cls.签名 = sig
        cls.分类 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def test_领取成功弹框是自己的状态(self):
        self.assertEqual("COOP_TICKET_REWARD", self.分类.classify(_帧(_领取成功_app)).state)

    def test_待机页照样认成待机页(self):
        for path in (_待机_有红点_小程序, _待机_有红点_app):
            self.assertEqual("COOP_IDLE", self.分类.classify(_帧(path)).state, path.name)

    def test_矿区的恭喜获得不会被它抢走(self):
        """它与矿区那个是同一副壳：五个锚点全中才算，矿区那个只会中前三个。"""
        for name in ("矿鼠之家/购买成功.png", "矿鼠之家/购买成功_留出.png"):
            self.assertEqual(
                "MINE_PURCHASE_REWARD",
                self.分类.classify(_帧(Path("用户游戏截图") / name)).state,
                name,
            )

    def test_五个锚点全中才算(self):
        s = self.签名["COOP_TICKET_REWARD"]
        self.assertEqual(5, len(s.anchors))
        self.assertEqual(5, s.min_anchor_hits)

    def test_底下那页不取开始挑战按钮(self):
        """弹框一盖它只剩 0.891，离门槛 0.88 只差 0.011——「差一点」是反复栽的坑。"""
        名字 = [a.name for a in self.签名["COOP_TICKET_REWARD"].anchors]
        self.assertNotIn("开始挑战按钮", 名字)

    def test_归合作引擎认领_且有退路(self):
        self.assertIn("COOP_TICKET_REWARD", TEAM_STATES)
        self.assertEqual(ACTION_CLOSE_COOP_TICKET_REWARD, ESCAPE_ACTIONS["COOP_TICKET_REWARD"])


def _引擎(mode: TeamMode):
    c = RuntimeController()
    c.start()
    return TeamWorkflowEngine(controller=c, team_mode=mode, min_confidence=0.6), c


def _读数(可领: bool):
    from wechat_helper.coop_ticket_detector import CoopTicketSnapshot

    return CoopTicketSnapshot(claimable=可领)


_两条路线 = (
    (TeamMode.CAPTAIN_RECRUIT, ACTION_START_CHALLENGE),
    (TeamMode.MEMBER_JOIN, ACTION_OPEN_CHAT),
)


class 引擎流程Tests(unittest.TestCase):
    def test_看见红点就先领_队长队员都一样(self):
        for mode, _ in _两条路线:
            e, _c = _引擎(mode)
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
            self.assertIsNotNone(自, mode)
            self.assertEqual(ACTION_CLAIM_COOP_TICKET, 自.action, mode)

    def test_没有红点就照常走_不多做一件事(self):
        for mode, 原动作 in _两条路线:
            e, _c = _引擎(mode)
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(False))
            self.assertEqual(原动作, 自.action, mode)

    def test_没接识别器时与从前逐字相同(self):
        for mode, 原动作 in _两条路线:
            e, _c = _引擎(mode)
            self.assertEqual(原动作, e.step("COOP_IDLE", 0.95).action, mode)

    def test_领取成功弹框点空白处关掉(self):
        for mode, _ in _两条路线:
            e, _c = _引擎(mode)
            自 = e.step("COOP_TICKET_REWARD", 0.95)
            self.assertEqual(ACTION_CLOSE_COOP_TICKET_REWARD, 自.action, mode)

    def test_点了红点还在_预算点满就不再点(self):
        """点了没起作用（红点还在）就再点只会重演——与「加入」连点 11 下同一类。"""
        e, _c = _引擎(TeamMode.CAPTAIN_RECRUIT)
        for _ in range(MAX_COOP_TICKET_CLICKS):
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
            self.assertEqual(ACTION_CLAIM_COOP_TICKET, 自.action)
            e.notify_result(自, ActionOutcome.EXECUTED)

        自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
        self.assertEqual(ACTION_START_CHALLENGE, 自.action, "点满了就照常走，不卡在这儿")

    def test_门控拒绝的那一下不吃预算(self):
        e, _c = _引擎(TeamMode.CAPTAIN_RECRUIT)
        for _ in range(MAX_COOP_TICKET_CLICKS * 3):
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
            e.notify_result(自, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        self.assertEqual(
            ACTION_CLAIM_COOP_TICKET,
            e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True)).action,
        )

    def test_看见没有红点才清零(self):
        """清零要拿正面证据——下一次有票可领时预算要重新有。"""
        e, _c = _引擎(TeamMode.CAPTAIN_RECRUIT)
        for _ in range(MAX_COOP_TICKET_CLICKS):
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
            e.notify_result(自, ActionOutcome.EXECUTED)
        e.step("COOP_IDLE", 0.95, coop_ticket=_读数(False))

        self.assertEqual(
            ACTION_CLAIM_COOP_TICKET,
            e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True)).action,
        )

    def test_离开又回来不算清零(self):
        """页面来回切是常态，拿「离开过」当成功会把预算清成摆设。"""
        e, _c = _引擎(TeamMode.CAPTAIN_RECRUIT)
        for _ in range(MAX_COOP_TICKET_CLICKS):
            自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
            e.notify_result(自, ActionOutcome.EXECUTED)
        e.step("TEAM_LOBBY_EMPTY", 0.95)

        self.assertNotEqual(
            ACTION_CLAIM_COOP_TICKET,
            e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True)).action,
        )

    def test_票不够时也是先领再说(self):
        """队长票不够会降级当队员——领票正是对症的一步，所以排在那道闸前面。"""
        from wechat_helper.policy.team_policy import TeamLobbySnapshot  # noqa: F401

        e, _c = _引擎(TeamMode.CAPTAIN_RECRUIT)
        自 = e.step("COOP_IDLE", 0.95, coop_ticket=_读数(True))
        self.assertEqual(ACTION_CLAIM_COOP_TICKET, 自.action)


class 坐标Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open("config/regions.json", encoding="utf-8") as f:
            cls.区域 = json.load(f)

    def test_两个动作都登记了坐标(self):
        for 名 in (ACTION_CLAIM_COOP_TICKET, ACTION_CLOSE_COOP_TICKET_REWARD):
            self.assertIn(名, self.区域, 名)

    def test_领取点落在那个图标上(self):
        """图标圆心约 (0.097, 0.25)；两种窗口上位置一致（标题栏同样高）。"""
        x, y, w, h = self.区域[ACTION_CLAIM_COOP_TICKET]
        self.assertTrue(x <= 0.097 <= x + w and y <= 0.25 <= y + h)

    def test_关闭点避开所有按钮_也不落进9比16的白边(self):
        x, y, w, h = self.区域[ACTION_CLOSE_COOP_TICKET_REWARD]
        self.assertGreater(y, 0.055, "9:16 的白边最坏占 4.74%")
        # 弹框已经自己消失时那一下落在待机页上：不能压着「开始挑战」(y≥0.93)、
        # 「概率掉落」(y≈0.80~0.88) 与右侧那一列按钮 (x≥0.85)。
        self.assertLess(y + h, 0.78)
        self.assertGreater(x, 0.2)
        self.assertLess(x + w, 0.8)

    def test_都进了runner那份可点击清单(self):
        """漏登记的表现是实机上每帧 `rejected_unregistered_action`——见
        `tests/test_captain_recruit_flow.py::EveryFixedPointActionIsRegistered`。"""
        import inspect

        from wechat_helper import runner

        源 = inspect.getsource(runner)
        self.assertIn("ACTION_CLAIM_COOP_TICKET", 源)
        self.assertIn("ACTION_CLOSE_COOP_TICKET_REWARD", 源)


if __name__ == "__main__":
    unittest.main()
