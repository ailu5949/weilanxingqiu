# -*- coding: utf-8 -*-
"""招募频道底部新多出来的「合作模式 / 保卫宠物」切换条（游戏 2026-09 更新）。

使用者 2026-09-12 报：「这个招募频道的页面底下的按钮位置也变了一下，底下多了个
合作模式/保卫宠物」。切到保卫宠物时列表里是**别的玩法**的队伍，抢进去就是去打
保卫宠物——所以抢队之前必须确认亮着的是「合作模式」。

## 判据：哪一半是亮的（黄色）

选中的那一半是金黄底，另一半是灰底。量两半各自的黄色占比：

- 新版截图（合作模式选中）：左 0.883 / 右 0.000；
- 新版截图（保卫宠物选中，使用者 2026-09-12 01:04 实拍）：左 0.000 / 右 0.867；
- 旧版招募频道（没有这条切换）：两半都 ≤ 0.027——那块地方原先是米色的「选择难度」
  控件，饱和度不够，进不了黄色掩码。

所以三种结论：合作模式亮（照常抢队）、保卫宠物亮（先点合作模式）、两半都不亮
（旧版界面，没有这条，照旧）。

两张新版截图各有一种选中状态，两种都是实机取材。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionKind
from wechat_helper.config import TeamMode, load_regions_config
from wechat_helper.policy.member_policy import RecruitSnapshot
from wechat_helper.recruit_detector import RecruitDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_JOIN_TEAM,
    ACTION_SELECT_COOP_TAB,
    TeamWorkflowEngine,
)
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图" / "组队当队员"
_NEW = "招募频道_新版底栏_合作模式保卫宠物.png"
_NEW_PET = "招募频道_新版底栏_保卫宠物亮着.png"
_OLD = (
    "聊天窗_招募频道.png",
    "聊天窗_招募频道_新版侧栏.png",
    "招募频道_过滤后的其他人员发起的组队.png",
    "无难度选择的账号招募频道截图.png",
)


def _frame(name: str) -> Image.Image:
    with Image.open(_SHOTS / name) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


class 识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = RecruitDetector.build()

    def test_新版截图上合作模式亮着(self):
        self.assertIs(True, self.detector.detect(_frame(_NEW)).coop_tab_selected)

    def test_保卫宠物亮着时如实报出来(self):
        self.assertIs(False, self.detector.detect(_frame(_NEW_PET)).coop_tab_selected)

    def test_旧版界面没有这条切换(self):
        for name in _OLD:
            with self.subTest(截图=name):
                self.assertIsNone(self.detector.detect(_frame(name)).coop_tab_selected)


def _engine() -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        difficulty_layers=(),
    )


class 抢队之前先确认是合作模式Tests(unittest.TestCase):
    def test_保卫宠物亮着就先点合作模式_不点加入(self):
        recruit = RecruitSnapshot(
            picker_present=False, join_point=(365, 845), coop_tab_selected=False
        )

        intent = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_SELECT_COOP_TAB, intent.action)
        self.assertEqual(ActionKind.CLICK, intent.kind)

    def test_合作模式亮着照常抢队(self):
        recruit = RecruitSnapshot(
            picker_present=False, join_point=(365, 845), coop_tab_selected=True
        )

        intent = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_JOIN_TEAM, intent.action)

    def test_旧版界面照旧抢队(self):
        recruit = RecruitSnapshot(picker_present=False, join_point=(365, 845))

        intent = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_JOIN_TEAM, intent.action)


def _engine_with_layers() -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        difficulty_layers=("彩虹1层", "彩虹2层", "彩虹3层", "彩虹4层"),
    )


class 新版界面上认不出选择难度就不抢Tests(unittest.TestCase):
    """实机 2026-09-12 01:39：配了彩虹1~4层，程序却直接连点「加入」。

    游戏更新把「选择难度」往上挪了，识别层在新位置上认不出它（0.22），于是走了
    「账号没有难度控件 → 不限难度」那条路——那条路是给**真的没有这个控件**的
    低等级账号准备的。新版界面上它其实在，只是程序看不见；把「看不见」当成
    「没有」，结果就是抢进使用者明确不要的层。

    **临时的刹车**，直到新版的难度弹框有了截图、能真正去勾：新版界面（底部有
    合作模式/保卫宠物切换条）上配了难度层却认不出控件，**不抢队**。代价是这段
    时间一局都不打；使用者的原话是「我选的彩虹1-4层，你没有选就直接点加入按钮了」。
    """

    def test_新版界面配了层却认不出控件_不点加入(self):
        recruit = RecruitSnapshot(
            picker_present=False, join_point=(365, 845), coop_tab_selected=True
        )

        intent = _engine_with_layers().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertIsNone(intent)

    def test_要说清楚为什么不抢(self):
        recruit = RecruitSnapshot(
            picker_present=False, join_point=(365, 845), coop_tab_selected=True
        )
        with self.assertLogs("wechat_helper", level="INFO") as logs:
            _engine_with_layers().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertTrue(any("选择难度" in line and "不抢" in line for line in logs.output))

    def test_新版界面没配层照常抢队(self):
        recruit = RecruitSnapshot(
            picker_present=False, join_point=(365, 845), coop_tab_selected=True
        )

        intent = _engine().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_JOIN_TEAM, intent.action)

    def test_旧版界面没有控件仍按不限难度抢队(self):
        """低等级账号真的没有这个控件（旧版界面、没有切换条），行为不变。"""
        recruit = RecruitSnapshot(picker_present=False, join_point=(365, 845))

        intent = _engine_with_layers().step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_JOIN_TEAM, intent.action)


class 点击坐标Tests(unittest.TestCase):
    def test_点在合作模式那一半(self):
        region = load_regions_config()[ACTION_SELECT_COOP_TAB]
        x = region.x + region.width / 2
        y = region.y + region.height / 2
        # 598x1116 上量的：黄色那一半 x 0.229~0.560、y 0.872~0.907。
        self.assertTrue(0.25 < x < 0.54, x)
        self.assertTrue(0.875 < y < 0.905, y)


if __name__ == "__main__":
    unittest.main()
