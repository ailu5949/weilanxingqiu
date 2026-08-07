# -*- coding: utf-8 -*-
"""``wechat_helper.upgrade_detector`` 的单元测试，用真实强化选择截图验证。

标注来源：`用户游戏截图/Windows图7_强化选择.png` 上三张卡自左至右分别是
剧毒旋风（暴风）、身强体壮（安妮）、风如刀刃（暴风）。

这张图同时是一个很好的策略验收样本：给一份「风如刀刃排 02、剧毒旋风排 06、
身强体壮不在列表」的优先级表，就应当选**右侧**那张——选出的卡与位置无关，
只由优先级决定。那份表**写在测试里**，不读使用者的实时配置（见 `_PRIORITIES`）。
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import load_runtime_config
from wechat_helper.policy.skill_policy import SkillPriority, choose_skill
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


#: 这一组测试用的优先级表**写在测试里**，不读使用者的实时配置。
#:
#: 原先它读 `load_runtime_config().roles["队长"].skill_priorities`，于是使用者
#: 换一次当前方案、或往表里加一个技能，这几条就会变红——而那既不是回归也不是
#: 配置错误。**测试挂在使用者的选择上，真正的回归就会淹在噪声里**：实机 2026-08-07
#: 换成「剑仙穿透主攻」之后一次红了 6 条，全是这一类。
#:
#: 这里要证的是「选哪张只由优先级决定，与卡片位置无关」，与谁在用什么方案无关。
_PRIORITIES = (
    SkillPriority(rank=2, skill_name="风如刀刃", hero_name="暴风"),
    SkillPriority(rank=6, skill_name="剧毒旋风", hero_name="暴风"),
)


class PolicyIntegrationTests(unittest.TestCase):
    """识别 → 策略 全链路：选哪张只由优先级决定，与卡片位置无关。"""

    def test_picks_the_highest_priority_card_regardless_of_position(self):
        cards = _detect()

        decision = choose_skill(cards, _PRIORITIES, refresh_used=False)

        self.assertEqual(decision.action, "select")
        self.assertEqual(decision.card_index, 2, msg="风如刀刃排 02，应选右侧那张")

    def test_does_not_refresh_when_a_configured_skill_is_present(self):
        cards = _detect()

        decision = choose_skill(cards, _PRIORITIES, refresh_used=False)

        self.assertNotEqual(decision.action, "refresh")
        self.assertFalse(decision.refresh_used, msg="没刷新就不该把刷新标记置位")


class HighConfidenceBypassesTheMarginTests(unittest.TestCase):
    """接近满分时不再看「领先次高分」。

    领先幅度这道闸挡的是「库里根本没有这张卡，却和某个名字相近的技能有点像」。
    可库里技能一多，**近亲就成了常态**：金光剑↔紫云剑、闪电强化↔闪电分化、
    圣泉延伸↔圣泉强化——标题字数相同、共用汉字、卡面美术图还一样。实测这四张
    自比 1.000 却只领先 0.063~0.095，全被拦下，等于「补了图也用不了」。

    分界线取 0.98 的依据是两组实测数据之间那道干净的间隔：

    - 当初那次真·误配（「冰核变大」没有模板时匹配上「冰核增幅」）只有 **0.764**；
    - 而真正匹配上的卡，自比 1.000、跨卡位留出也有 **0.994**。

    所以「几乎逐像素吻合」这件事本身就足以排除「这是个库里没有的新技能」——
    没有模板的卡不可能拿到 0.98。绝对阈值与领先幅度都保留，只是多一条并列出口。
    """

    def test_近亲技能补了模板就要认得出(self):
        frame = _load("用户游戏截图/测试/剑仙技能相关图/ScreenShot_2026-08-05_205439_502.png")

        cards = UpgradeCardDetector.build().detect(frame)

        self.assertEqual(
            [(c.card_index, c.skill_name) for c in cards],
            [(0, "闪电强化"), (1, "圣泉强化"), (2, "大哥带带")],
        )

    def test_低分的相近卡仍然认不出(self):
        """0.764 那种「有点像」必须照旧被拒——放宽的只是接近满分的那一端。"""
        detector = UpgradeCardDetector.build()

        self.assertLess(0.764, detector._high_confidence)  # noqa: SLF001 - 断言分界线
        self.assertGreater(detector._high_confidence, detector._threshold)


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
        temp_root = Path(tempfile.mkdtemp())
        target = temp_root / "提取卡片"
        variants = temp_root / "提取卡片变体"
        shutil.copytree(Path("技能/提取卡片"), target)
        shutil.copytree(Path("技能/提取卡片变体"), variants)
        (target / skill_file).unlink()
        # **变体目录里同一技能的样本也要删掉**，否则「库里没有这张卡」根本没成立。
        #
        # 一开始图省事写成 `variant_root=None`，那样确实排除了变体，但也把**别的
        # 技能**的变体一起排除了——检测器退回到「每技能只有一张模板」的状态，而
        # 那个状态下名字相近的技能会互相挤掉领先幅度（实测 78 张卡认不出 22 张），
        # 于是这条用例连「大力熊掌」都认不出来，红的原因跟被测的东西完全无关。
        skill = Path(skill_file).stem.rsplit("_", 1)[0]
        for path in variants.rglob(f"{skill}_*.png"):
            path.unlink()
        detector = UpgradeCardDetector.build(target, variant_root=variants)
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



class 实机技能卡全集Tests(unittest.TestCase):
    """26 张实机强化面板、78 张卡的真值表。

    这套语料是「同一技能补多张模板」那次改动的由来。识别要求最高分**领先次高分
    0.10**（挡住名字相近的技能），技能一多这个间隔就塌了——补完美人鱼那 7 个
    「圣泉」系与「冰核爆炸」「熊怒爆发」之后，实测 78 张里有 22 张认不出，全都是
    「正确答案赢了但领先不够」，例如 冰核变大 0.959 对 冰核爆炸 0.861，只差 0.098。

    修法不是放宽门槛（那会让认错变可能，而认错比认不出危险得多），而是给每个技能
    多几张样本：**同一技能的多张模板互不竞争**，补样本只抬高正确答案那一侧。

    留一法实测（每次把待测截图自己的样本全部剔掉）：认不出 22 → 5，**认错仍为 0**。
    这条用例守的是最终状态：78 张全部认出、且一张都不认错。
    """

    #: 逐张人工核对过的真值：`截图时间戳 → [左, 中, 右]`。
    真值 = {
        "213231_398": ["熊熊烈火", "风如刀刃", "身强体壮"],
        "213236_145": ["风起云涌", "熊熊烈火", "风如刀刃"],
        "213348_689": ["冰霜核心", "风刃摧城", "终焉风狱"],
        "213422_291": ["装甲巨熊", "剧毒旋风", "冰雪凤鸣"],
        "214327_150": ["冰雪凤鸣", "风刃摧城", "分裂河豚"],
        "214422_078": ["熊熊烈火", "装甲巨熊", "终焉风狱"],
        "220434_108": ["冰核增幅", "冰箭增加", "装甲巨熊"],
        "005701_654": ["身强体壮", "呼啸而至", "大力熊掌"],
        "005749_587": ["冰霜核心", "冰雪凤鸣", "冰核变大"],
        "005825_079": ["装甲巨熊", "大力熊掌", "熊熊烈火"],
        "015247_037": ["圣泉制裁", "风刃发", "易伤延长"],
        "015408_673": ["冰核变大", "冰霜核心", "冰雪凤鸣"],
        "015538_290": ["冰箭增加", "大哥带带", "风刃啸空"],
        "015619_891": ["圣泉冷却", "冰核变大", "冰核爆炸"],
        "015710_941": ["终点冰封", "职业控制", "十字圣泉"],
        "015732_391": ["大哥带带", "冰箭增加", "大力熊掌"],
        "020847_619": ["圣泉强化", "冰雪凤鸣", "千刃横飞"],
        "020946_035": ["呼啸而至", "装甲巨熊", "风刃摧城"],
        "021103_079": ["装甲巨熊", "易伤延长", "冰核增幅"],
        "021122_684": ["冰箭增加", "冰雪凤鸣", "冰核爆炸"],
        "021137_463": ["冰核变大", "冰核增幅", "身强体壮"],
        "021339_742": ["终焉风狱", "风起云涌", "呼啸而至"],
        "021427_399": ["熊熊烈火", "熊怒爆发", "冰核爆炸"],
        "021435_785": ["冰霜核心", "熊怒爆发", "冰核增幅"],
        "021522_932": ["偏心圣泉", "终焉风狱", "风刃发"],
        "021544_088": ["终焉风狱", "呼啸而至", "圣泉强化"],
    }

    @classmethod
    def setUpClass(cls):
        import glob
        import re

        cls.detector = UpgradeCardDetector.build()
        cls.frames = {}
        for path in glob.glob("用户游戏截图/技能选择截图/*.png"):
            key = re.search(r"(\d{6}_\d{3})\.png$", path).group(1)
            cls.frames[key] = _load(path)

    def test_二十六张截图都在(self):
        """语料缺图时这条先红，而不是让识别率莫名其妙地掉。"""
        self.assertEqual(sorted(self.frames), sorted(self.真值))

    def test_七十八张卡一张都不认错(self):
        """认错比认不出危险得多：认错会拿着错误的技能名去查优先级、选错卡。"""
        for key, expected in self.真值.items():
            cards = {c.card_index: c.skill_name for c in self.detector.detect(self.frames[key])}
            for index, skill in enumerate(expected):
                got = cards.get(index)
                if got is not None:
                    with self.subTest(截图=key, 第几张=index):
                        self.assertEqual(got, skill)

    def test_七十八张卡全部认得出(self):
        missing = []
        for key, expected in self.真值.items():
            cards = {c.card_index for c in self.detector.detect(self.frames[key])}
            missing += [(key, i, s) for i, s in enumerate(expected) if i not in cards]

        self.assertEqual(missing, [], msg=f"这些卡认不出：{missing}")


if __name__ == "__main__":
    unittest.main()
