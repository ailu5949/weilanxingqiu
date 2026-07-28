# -*- coding: utf-8 -*-
"""``wechat_helper.upgrade_detector`` 的单元测试，用真实强化选择截图验证。

标注来源：`用户游戏截图/Windows图7_强化选择.png` 上三张卡自左至右分别是
剧毒旋风（暴风）、身强体壮（安妮）、风如刀刃（暴风）。

这张图同时是一个很好的策略验收样本：按 `技能/技能选择优先级.txt`，
风如刀刃排 02、剧毒旋风排 06、身强体壮不在列表，因此应当选**右侧**那张——
选出的卡与位置无关，只由优先级决定。
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import DEFAULT_SKILL_PRIORITY_PATH
from wechat_helper.policy.skill_policy import choose_skill, load_skill_priorities
from wechat_helper.runner import REFERENCE_CLIENT_SIZE
from wechat_helper.upgrade_detector import UpgradeCardDetector

UPGRADE_PAGE = "用户游戏截图/Windows图7_强化选择.png"


def _detect():
    return UpgradeCardDetector.build().detect(Image.open(UPGRADE_PAGE))


def _load(path: str) -> Image.Image:
    """按运行时的方式加载实机截图：不是参考尺度就等比缩放过去。"""
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class CardRecognitionTests(unittest.TestCase):
    def test_recognises_all_three_cards_left_to_right(self):
        cards = _detect()

        self.assertEqual(
            [(c.skill_name, c.hero_name) for c in cards],
            [("剧毒旋风", "暴风"), ("身强体壮", "安妮"), ("风如刀刃", "暴风")],
        )

    def test_card_index_is_zero_based_left_to_right(self):
        cards = _detect()

        self.assertEqual([c.card_index for c in cards], [0, 1, 2])


class PolicyIntegrationTests(unittest.TestCase):
    """识别 → 策略 全链路：选哪张只由优先级决定，与卡片位置无关。"""

    def test_picks_the_highest_priority_card_regardless_of_position(self):
        cards = _detect()
        priorities = load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        decision = choose_skill(cards, priorities, refresh_used=False)

        self.assertEqual(decision.action, "select")
        self.assertEqual(decision.card_index, 2, msg="风如刀刃排 02，应选右侧那张")

    def test_does_not_refresh_when_a_configured_skill_is_present(self):
        cards = _detect()
        priorities = load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        decision = choose_skill(cards, priorities, refresh_used=False)

        self.assertNotEqual(decision.action, "refresh")
        self.assertFalse(decision.refresh_used, msg="没刷新就不该把刷新标记置位")


class UnrecognisedCardTests(unittest.TestCase):
    def test_non_upgrade_page_yields_no_cards(self):
        """不是强化选择页时不得硬凑出三张卡——那会让策略对着幻觉做决策。"""
        frame = Image.open("用户游戏截图/Windows图1_主城合作模式入口.png")

        cards = UpgradeCardDetector.build().detect(frame)

        self.assertEqual(cards, [])


class PartialRecognitionTests(unittest.TestCase):
    """认不出一张卡时，**其余认得出的照样要交出来**。

    原实现是「任一张认不出就返回空列表」，理由是"缺一张就可能把本该选的高
    优先级技能漏掉"。这个担心本身成立，但代价被低估了：模板缺失是**永久**的，
    "等下一帧重试"永远等不到好结果——实机日志里连续三次弹出强化面板都毫无
    反应，就是这么来的。

    漏选一张次优技能，和整局再也不强化，不是一个量级的损失。
    """

    @staticmethod
    def _detector_without(skill_file: str) -> UpgradeCardDetector:
        """复制一份模板库、删掉指定技能，真实模拟"库里没有这张卡"。

        这正是实机上发生的事：「呼啸而至」当时不在 `技能/提取卡片/` 里，中间
        那格永远认不出。模板已经补上了，但**缺模板本身是常态**——游戏会出新
        技能，用户也可能只提取了一部分，所以这条容错路径必须一直有测试守着。
        """
        source = Path("技能/提取卡片")
        temp_root = Path(tempfile.mkdtemp())
        target = temp_root / "提取卡片"
        shutil.copytree(source, target)
        (target / skill_file).unlink()
        detector = UpgradeCardDetector.build(target)
        shutil.rmtree(temp_root, ignore_errors=True)
        return detector

    def test_returns_the_cards_it_does_recognise(self):
        """实机截图：模板库缺「呼啸而至」时，左右两张照样要交出来。"""
        frame = _load("用户游戏截图/测试/强化面板_呼啸而至.png")
        detector = self._detector_without("暴风/呼啸而至_暴风.png")

        cards = detector.detect(frame)

        self.assertEqual(
            [(c.card_index, c.skill_name) for c in cards],
            [(0, "身强体壮"), (2, "大力熊掌")],
        )

    def test_card_index_still_refers_to_the_real_position(self):
        """认出两张时，右卡的下标必须仍是 2 而不是 1——否则会点错位置。"""
        frame = _load("用户游戏截图/测试/强化面板_呼啸而至.png")
        detector = self._detector_without("暴风/呼啸而至_暴风.png")

        cards = detector.detect(frame)

        self.assertEqual(cards[-1].card_index, 2)

    def test_recognises_all_three_once_the_template_is_added(self):
        """模板补齐后三张都认得出——确认上面两条测的是缺模板，不是识别不准。"""
        frame = _load("用户游戏截图/测试/强化面板_呼啸而至.png")

        cards = UpgradeCardDetector.build().detect(frame)

        self.assertEqual(
            [(c.card_index, c.skill_name) for c in cards],
            [(0, "身强体壮"), (1, "呼啸而至"), (2, "大力熊掌")],
        )


class SimilarTitleTests(unittest.TestCase):
    """标题相近的技能不得靠微弱优势胜出。

    实机截图「无响应3」右卡是**冰核变大**，当时模板库里没有它，却被判成了
    **冰核增幅**——两者前两字相同、卡面背景一致，得分 0.764 只比阈值高
    0.014，比次高的 0.720 也只高 0.044。而正确匹配的余量实测都在 0.156 以上。

    单靠提高绝对阈值挡不住这种情况（0.764 已经过线），要看的是**最高分与
    次高分的差距**。认错技能比认不出更危险：认不出会走兜底选左一，认错则会
    按错误的身份去查优先级，选出一张本不该选的卡。
    """

    def test_does_not_confuse_two_skills_sharing_a_prefix(self):
        frame = _load("用户游戏截图/测试/满星额外技能_雪姬.png")

        cards = UpgradeCardDetector.build().detect(frame)

        right = [c for c in cards if c.card_index == 2]
        for card in right:
            self.assertNotEqual(
                card.skill_name, "冰核增幅", msg="这张卡是「冰核变大」，不是「冰核增幅」"
            )


if __name__ == "__main__":
    unittest.main()
