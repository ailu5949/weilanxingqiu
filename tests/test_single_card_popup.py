# -*- coding: utf-8 -*-
"""战斗中弹出的「单卡浮窗」：点一下才会消失。

孙悟空入库那批截图里第一次见到（2026-09-09）：选卡面板底下那几个紫色徽标
（`猴子猴孙(1/3)`、`定海神珍(2/3)`……）集满之后，屏幕正中弹出一张紫色标题条的
大卡，写着那个套装技能是什么。它**不是**强化选卡页——没有「请选择」、没有刷新、
只有一张卡。

使用者 2026-09-11 拍板：「那种单卡的需要点一下才会消失，不会自动消失」「反正你要
有个兜底策略，发现单卡的就先点一下再说」。

## 锚点只取卡的壳，不取卡的内容

标题（猴子猴孙／定海神珍……）、立绘、说明文字都随套装而变，**别的英雄的套装
浮窗**只会更不一样。所以三个锚点全取框自己：标题条左端的菱形饰纹、卡片下沿正中
那个小尖角、右下角。「兜底」的意思就是：没见过的套装卡也要认得出。

`min_anchor_hits` 取 2：浮窗四周带一圈金光，右端那块在「定海神珍」那张上只有
0.82——三个里掉一个是会发生的。三个锚点在其余全部截图上最高 0.634／0.728／0.549，
两两同时越过 0.88 的余地很大。

## 点卡片正中

「点一下」没说点哪儿；点卡片本身最稳——万一浮窗已经没了，那一下落在战斗页棋盘
上方的怪物通道里，什么都不会发生（战斗页那一片没有按钮）。

## 仍然算在战斗里

它盖在战斗页上，所以：邀请挂件不在这一页上检测（中途离开白赔一张票）；队员
不会因为「从等待页走到了一个陌生页面」被误判成被请离。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import TeamMode, load_regions_config
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.invite_policy import BLIND_STATES
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_DISMISS_SINGLE_CARD,
    MEMBER_IN_TEAM_STATES,
    TEAM_STATES,
    TeamWorkflowEngine,
)

STATE = "SINGLE_CARD_POPUP"
_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"
#: 三张浮窗：两种套装（猴子猴孙 ×2、定海神珍 ×1）、三种背景（Boss 关、第10层两波）。
_POPUPS = (
    "孙悟空/ScreenShot_2026-09-09_141354_780.png",
    "孙悟空/ScreenShot_2026-09-09_142946_782.png",
    "孙悟空/ScreenShot_2026-09-09_143228_997.png",
)
#: 2026-10-08 雷神的套装浮窗（雷暴降临、二次清算×2）：没参与锚点取材，是三张新的留出。
_POPUPS_雷神 = (
    "雷神/ScreenShot_2026-10-08_174416_650.png",
    "雷神/ScreenShot_2026-10-08_174929_387.png",
    "雷神/ScreenShot_2026-10-08_175727_306.png",
)
#: 锚点取材的那一张；另外两张是留出。
_SOURCE = "孙悟空/ScreenShot_2026-09-09_142946_782.png"


class 页面签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            cls.signatures, build_anchor_matcher(cls.signatures)
        )

    def _state(self, path: Path) -> str:
        with Image.open(path) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_三张浮窗都认得出(self):
        for relative in _POPUPS:
            with self.subTest(截图=relative):
                self.assertEqual(STATE, self._state(_SHOTS / relative))

    def test_雷神的套装浮窗也认得出(self):
        for relative in _POPUPS_雷神:
            with self.subTest(截图=relative):
                self.assertEqual(STATE, self._state(_SHOTS / relative))

    def test_锚点只从一张取材_另两张是留出(self):
        sources = {a.source_image for a in self.signatures[STATE].anchors}
        self.assertEqual({_SOURCE}, sources)

    def test_别的截图都不会被认成单卡浮窗(self):
        """认错的后果是在别的页面正中点一下——选卡页上那就是选了中间那张卡。"""
        popups = {(_SHOTS / r).resolve() for r in _POPUPS + _POPUPS_雷神}
        checked = 0
        for path in sorted(_SHOTS.rglob("*.png")):
            if path.resolve() in popups:
                continue
            checked += 1
            with self.subTest(截图=str(path.relative_to(_SHOTS))):
                self.assertNotEqual(STATE, self._state(path))
        self.assertGreater(checked, 100)

    def test_锚点不许取卡的内容(self):
        """标题、立绘、说明文字都随套装而变；取了就只认得见过的那几张。"""
        for anchor in self.signatures[STATE].anchors:
            with self.subTest(锚点=anchor.name):
                for 内容 in ("标题文字", "立绘", "说明", "猴子猴孙", "定海神珍"):
                    self.assertNotIn(内容, anchor.name)


class 点击坐标Tests(unittest.TestCase):
    def test_点在卡片正中(self):
        region = load_regions_config()[ACTION_DISMISS_SINGLE_CARD]
        x = region.x + region.width / 2
        y = region.y + region.height / 2
        # 卡片 x 0.32~0.69、y 0.26~0.65（598x1116 上量的）。
        self.assertTrue(0.40 < x < 0.60, x)
        self.assertTrue(0.35 < y < 0.55, y)


def _engine(mode):
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(controller=controller, team_mode=mode, min_confidence=0.6)


class 合作模式引擎Tests(unittest.TestCase):
    def test_归合作模式引擎管(self):
        self.assertIn(STATE, TEAM_STATES)

    def test_两条路线都点一下(self):
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            with self.subTest(mode=mode):
                intent = _engine(mode).step(STATE, 0.95)
                self.assertIsNotNone(intent)
                self.assertEqual(ACTION_DISMISS_SINGLE_CARD, intent.action)

    def test_还没消失就接着点(self):
        """「先点一下再说」——点完下一帧还在，就再点。"""
        engine = _engine(TeamMode.MEMBER_JOIN)
        engine.step(STATE, 0.95)

        intent = engine.step(STATE, 0.95)

        self.assertEqual(ACTION_DISMISS_SINGLE_CARD, intent.action)


class 仍然算在战斗里Tests(unittest.TestCase):
    def test_这一页不检测邀请挂件(self):
        self.assertIn(STATE, BLIND_STATES)

    def test_队员走到这一页不算被请离(self):
        self.assertIn(STATE, MEMBER_IN_TEAM_STATES)


if __name__ == "__main__":
    unittest.main()
