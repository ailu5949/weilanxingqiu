# -*- coding: utf-8 -*-
"""游戏 2026-09 更新后招募频道的「选择难度」：按钮往上挪了，弹框没挪。

实机 2026-09-12 01:39：配了彩虹1~4层，程序却直接连点「加入」。使用者：「还是没有选
难度，你看看是不是哪个难度选择按钮的位置动了之后，你点错位置了」。

查下来**不是点错了，是压根没点**：

- **按钮往上挪了整 60 像素**（参考尺度 598x1116，即 0.054）。原位置现在是
  「合作模式 / 保卫宠物」切换条，模板在那里只有 0.22，于是 `picker_present`
  判成 False，走了「账号没有难度控件 → 不限难度」那条路。
- **弹框的位置一个像素都没变**（上沿 0.574、下沿 0.852、右沿 0.805，新旧两版量出来
  一样），行名与勾选都读得出来。但它的页面签名本来就脆：「难度弹框右边缘」那块框
  到了弹框外面 0.805~0.81 那一条，而弹框外面是**底下压着的列表**，每一帧都不一样
  ——新版截图上只有 0.732，旧版有勾选的几张也掉到 0.667~0.724，于是弹框开着也被
  认成普通招募频道。只是以前按钮在、点了还能碰巧过，这次两个问题叠在一起才露馅。

所以两处都改：按钮在新旧两个位置都找、**点在找到的地方**；弹框右边那个锚点收进
框里（x 0.782~0.802，只剩边框本身）——12 张开着弹框的截图最低 0.983，其余全部
截图最高 0.427。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionKind
from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.member_policy import RecruitSnapshot
from wechat_helper.recruit_detector import RecruitDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import ACTION_OPEN_DIFFICULTY_PICKER, TeamWorkflowEngine
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"
_MEMBER = _ROOT / "组队当队员"
_NEW_CLOSED = ("招募频道_新版底栏_合作模式保卫宠物.png", "招募频道_新版底栏_保卫宠物亮着.png")
_OLD_CLOSED = ("聊天窗_招募频道.png", "聊天窗_招募频道_新版侧栏.png")

#: 难度弹框开着的全部截图：新版 1 张 + 旧版 11 张（含勾了层的、滚到半行的）。
_PICKER_OPEN = (
    _MEMBER / "招募频道_新版_选择难度弹框_勾了彩虹1到4层.png",
    _MEMBER / "初始进入的难度选择.png",
    _MEMBER / "招募频道_选择难度.png",
    _MEMBER / "招募频道_选择难度_勾选上已经配置的难度层数.png",
    _MEMBER / "招募频道_根据配置的层数，往下拖动到对应层数位置.png",
    _ROOT / "测试" / "ScreenShot_2026-08-06_123124_455.png",
    *sorted((_ROOT / "难度关卡选择").glob("ScreenShot_2026-08-04_18*.png")),
)

#: 「战斗邀请」弹框盖在开着的难度弹框上面——那一页归邀请，不许被认成难度弹框。
_INVITE_OVER_PICKER = (
    _ROOT / "测试" / "ScreenShot_2026-08-06_123112_430.png",
    _ROOT / "接受组队邀请" / "难度层" / "20260808_033332_战斗邀请.png",
    _ROOT / "接受组队邀请" / "难度层" / "20260808_020527_战斗邀请.png",
)


def _frame(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


class 找得到挪了位置的按钮Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = RecruitDetector.build()

    def test_新版界面上认得出选择难度(self):
        for name in _NEW_CLOSED:
            with self.subTest(截图=name):
                snap = self.detector.detect(_frame(_MEMBER / name))
                self.assertTrue(snap.picker_present)
                self.assertIsNotNone(snap.picker_point)

    def test_新版点在挪上去之后的按钮上_不点切换条(self):
        """按钮 y 905~949（参考尺度），切换条从 y 972 起。"""
        for name in _NEW_CLOSED:
            with self.subTest(截图=name):
                x, y = self.detector.detect(_frame(_MEMBER / name)).picker_point
                self.assertTrue(230 < x < 470, x)
                self.assertTrue(905 <= y <= 949, y)

    def test_旧版界面照旧点原来的位置(self):
        for name in _OLD_CLOSED:
            with self.subTest(截图=name):
                snap = self.detector.detect(_frame(_MEMBER / name))
                self.assertTrue(snap.picker_present)
                _x, y = snap.picker_point
                self.assertTrue(965 <= y <= 1009, y)


class 弹框开着要认得出Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_十二张开着弹框的截图都认成难度弹框(self):
        """原先只认得出其中 7 张——有勾选、滚到半行、新版的都掉成普通招募频道。"""
        self.assertEqual(12, len(_PICKER_OPEN))
        for path in _PICKER_OPEN:
            with self.subTest(截图=path.name):
                self.assertEqual(
                    "RECRUIT_DIFFICULTY_PICKER", self.classifier.classify(_frame(path)).state
                )

    def test_战斗邀请盖在上面时归邀请(self):
        for path in _INVITE_OVER_PICKER:
            with self.subTest(截图=path.name):
                self.assertNotEqual(
                    "RECRUIT_DIFFICULTY_PICKER", self.classifier.classify(_frame(path)).state
                )

    def test_关着的招募频道不会被认成难度弹框(self):
        for name in (*_NEW_CLOSED, *_OLD_CLOSED):
            with self.subTest(截图=name):
                self.assertEqual(
                    "RECRUIT_CHANNEL", self.classifier.classify(_frame(_MEMBER / name)).state
                )


class 点在量出来的位置Tests(unittest.TestCase):
    def test_有坐标就点坐标(self):
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller,
            team_mode=TeamMode.MEMBER_JOIN,
            min_confidence=0.6,
            difficulty_layers=("彩虹1层", "彩虹2层", "彩虹3层", "彩虹4层"),
        )
        recruit = RecruitSnapshot(
            picker_present=True,
            picker_point=(346, 927),
            join_point=(365, 845),
            coop_tab_selected=True,
        )

        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=recruit)

        self.assertEqual(ACTION_OPEN_DIFFICULTY_PICKER, intent.action)
        self.assertEqual(ActionKind.CLICK_AT, intent.kind)
        self.assertEqual((346, 927), intent.point)


class 量出来的坐标要换算回实际客户区Tests(unittest.TestCase):
    """识别在 598x1116 上做，点击按**实际**客户区算——量出来的坐标都得换算。

    这个坑本项目犯过三次（招募频道「加入」、彩虹层宝箱、矿区「一键收矿」），每次
    都是**后加的那个字段**被漏掉。`picker_point` 正是后加的：不换算的话，使用者
    这台 583x1079 的窗口上那一下会偏上 30 多像素。
    """

    def test_招募快照里每一个坐标都换算(self):
        from types import SimpleNamespace

        from wechat_helper.policy.member_policy import DifficultyRow
        from wechat_helper.runner import AutomationRunner

        fake = SimpleNamespace(_client_size=(583, 1079))
        raw = RecruitSnapshot(
            picker_present=True,
            picker_point=(346, 927),
            join_point=(365, 845),
            scroll_from=(296, 679),
            scroll_to=(296, 738),
            visible_layers=(DifficultyRow(name="彩虹1层", ticked=True, point=(447, 669)),),
            coop_tab_selected=True,
        )

        scaled = AutomationRunner._to_client_pixels(fake, raw)

        sx, sy = 583 / 598, 1079 / 1116
        want = lambda p: (round(p[0] * sx), round(p[1] * sy))  # noqa: E731
        self.assertEqual(want((346, 927)), scaled.picker_point)
        self.assertEqual(want((365, 845)), scaled.join_point)
        self.assertEqual(want((296, 679)), scaled.scroll_from)
        self.assertEqual(want((447, 669)), scaled.visible_layers[0].point)


    def test_加入候选的坐标也要换算回实际客户区(self) -> None:
        """2.10.51 起引擎点的是 `join_candidates[i].point` 而不是 `join_point`；
        候选里的坐标漏了换算，666 宽的窗口上「加入」全部点在卡片之间（实机 2026-12-24）。"""
        from types import SimpleNamespace

        from wechat_helper.policy.member_policy import JoinCandidate, RecruitSnapshot
        from wechat_helper.runner import AutomationRunner

        fake = SimpleNamespace(_client_size=(666, 1240))
        raw = RecruitSnapshot(
            picker_present=False,
            join_point=(406, 855),
            join_candidates=(JoinCandidate((406, 855), "a"), JoinCandidate((406, 612), "b")),
        )

        scaled = AutomationRunner._to_client_pixels(fake, raw)

        sx, sy = 666 / 598, 1240 / 1116
        want = lambda p: (round(p[0] * sx), round(p[1] * sy))  # noqa: E731
        self.assertEqual(want((406, 855)), scaled.join_point)
        self.assertEqual(
            [want((406, 855)), want((406, 612))], [c.point for c in scaled.join_candidates]
        )
        self.assertEqual(["a", "b"], [c.name_crop for c in scaled.join_candidates])


if __name__ == "__main__":
    unittest.main()
