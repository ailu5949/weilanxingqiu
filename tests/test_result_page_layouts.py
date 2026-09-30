# -*- coding: utf-8 -*-
"""结算页有**两种版式**，两种都要认得出、都要点得中。

双倍奖励每天有次数（页面上写着「今日剩余次数：2/2」）。次数用完之后那颗按钮
**整个消失**，「返回」从右侧挪到正中并且变大：

    版式 A（还有次数）  [双倍奖励]        [返回]        返回按钮 x 0.565~0.870
    版式 B（次数用完）           [   返回   ]           返回按钮 x 0.348~0.652

原先的签名把「双倍奖励按钮」和右侧那个位置的「返回按钮」都当成必中锚点
（`min_anchor_hits` = 3），于是版式 B 只命中 1/3：

    战斗胜利文字 0.948 ✓ ／ 双倍奖励按钮 0.111 ✗ ／ 返回按钮 0.413 ✗

实机 2026-08-06 13:35 就此停在胜利页上，20 秒宽限过后 `pause_unknown_state`。
**一局打完了却卡在结算页**——票已经付了，人不在电脑前就一直停到发现为止。

两处都要改，而且第二处更隐蔽：

1. 锚点换成两种版式**都有**的东西（战斗胜利文字、左上角统计图标、右上角加好友
   图标）。它们在版式 B 上分别是 0.948／0.986／0.984。
2. 「返回」的**点击坐标**也得改：登记值的中心在 x≈0.725，而版式 B 的按钮
   只到 0.652——**认出来了也点不中**。两个区间的交集是 0.565~0.652，落点取中。

这条与 `MineEntryPointTests` 是同一路数：拿两张不同版式的截图互相验证，断言
那一下落在按钮里面。**它证明不了游戏会接受这一下**，只证明落点在按钮上。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.runner import REFERENCE_CLIENT_SIZE

_ROOT = Path(__file__).resolve().parents[1]
_SHOTS = _ROOT / "用户游戏截图"

#: 版式 A：双倍奖励还有次数，两颗按钮并排。签名字模就取自它。
_LAYOUT_A = _SHOTS / "Windows图9_胜利结算.png"
#: 版式 B：使用者 2026-08-06 13:53 的实拍（561×1040），次数用完、只剩居中的「返回」。
#: **留出集**——不做任何字模，只用来验。
_LAYOUT_B = _SHOTS / "胜利结算_双倍奖励用完.png"
#: 失败结算（版式 A）。它与胜利页共用同一套按钮布局，同样会碰上版式 B。
_FAILURE = _SHOTS / "战斗失败.png"
#: 彩虹层的胜利结算：头像下面多一个宝箱，**不先开箱直接点返回没有用**；
#: 而且这一页**没有右上角那个「加好友」图标**。
_RAINBOW = _SHOTS / "彩虹关卡胜利结算，需要先开宝箱.png"
#: 按钮里那张双倍券的图标会换（取材那张是深蓝色，这两张是紫色的「双倍」券）。
#: 两张都是实机留档：08-16 那张是使用者报的那一局，08-11 那张是翻留档时找到的
#: **同一个 bug 的更早一次**（整颗按钮当模板时只有 0.7991，比 08-16 那张还低）。
_PURPLE_TICKET = _SHOTS / "胜利结算_双倍奖励_紫色券.png"
_PURPLE_TICKET_2 = _SHOTS / "胜利结算_双倍奖励_紫色券2.png"
#: 彩虹层胜利结算的又一档版式：左上角「统计图标」整体上移了约 25 像素。
#: 这五张都是实机留档（从 `cache/未识别页面/` 搬来的，实机 2026-09-15~16
#: 一连 5 次判 UNKNOWN、20 秒宽限过后暂停）。统计图标在标称区域里只有
#: 0.789（差 0.011 过不了 0.80 的门槛），3 个锚点只中 2 个。**留出集**——
#: 不做字模、不改锚点区域，只用来验「给统计图标加宽搜索余量」够不够。
_SHIFTED_ICON_FRAMES = tuple(
    _SHOTS / f"胜利结算_统计图标上移_{n}.png" for n in range(1, 6)
)


def _frame(path: Path) -> Image.Image:
    """按运行时的方式加载：不是参考尺度就等比缩放过去。"""
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class 两种版式都要认得出Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures, screenshot_root=_SHOTS)
        )

    def test_双倍奖励用完的胜利页照样认得出(self):
        result = self.classifier.classify(_frame(_LAYOUT_B))

        self.assertEqual(result.state, "VICTORY_RESULT")
        self.assertGreaterEqual(result.confidence, 0.88)

    def test_有双倍奖励的胜利页不受影响(self):
        result = self.classifier.classify(_frame(_LAYOUT_A))

        self.assertEqual(result.state, "VICTORY_RESULT")

    def test_彩虹层的胜利页也认得出(self):
        """这一页**没有「加好友」图标**（实测 0.102），原先拿它当必中锚点，
        于是彩虹层每打赢一局都判 UNKNOWN、20 秒宽限过后暂停。

        换成「本层波次」那一行——三种版式都有（0.948~1.000）。
        """
        result = self.classifier.classify(_frame(_RAINBOW))

        self.assertEqual(result.state, "VICTORY_RESULT")

    def test_失败页不会被认成胜利页(self):
        """两页只差标题那几个字，别的地方一模一样——区分度全靠它。"""
        result = self.classifier.classify(_frame(_FAILURE))

        self.assertEqual(result.state, "FAILURE_RESULT")


class 统计图标上移的彩虹胜利页Tests(unittest.TestCase):
    """彩虹层胜利结算还有一档版式：左上角「统计图标」整体上移了约 25 像素。

    固定位置的锚点靠全局 `ANCHOR_SEARCH_PADDING`（0.02，598 宽画面上约 12
    像素）吸收缩放误差，够不着这个 25 像素的偏移——统计图标在标称区域里只有
    0.789，差 0.011 过不了 0.80 的门槛，3 个锚点只中 2 个，页面判成 UNKNOWN、
    20 秒宽限过后暂停。给「统计图标」这一个锚点单独加宽搜索余量（search_padding
    = 0.035）就够得着，而别的锚点不动——全局加宽会让锚点在画面里到处找相似
    图案，把平移容错变成误判来源。
    """

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures, screenshot_root=_SHOTS)
        )

    def test_统计图标上移的彩虹胜利页照样认得出(self):
        for path in _SHIFTED_ICON_FRAMES:
            with self.subTest(截图=path.name):
                result = self.classifier.classify(_frame(path))
                self.assertEqual(result.state, "VICTORY_RESULT")


class 返回按钮两种版式都要点得中Tests(unittest.TestCase):
    """落点必须同时落在两种版式的那颗黄按钮里。

    按钮是纯黄色的，直接按颜色量它的范围，不必再做一份模板。
    """

    @staticmethod
    def _is_button(frame: Image.Image, point: tuple[float, float]) -> bool:
        """落点是否落在某颗黄色按钮的**外接框**里。

        不能直接看落点那几个像素是不是黄的——按钮正中是「返回」两个字，
        那里是白的。所以先按颜色量出按钮的横向范围，再看落点在不在里面。
        """
        width, height = frame.size
        top, bottom = int(height * 0.90), int(height * 0.98)
        patch = np.asarray(frame.crop((0, top, width, bottom)), dtype=int)
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        yellow = (red > 190) & (green > 150) & (blue < 140) & (red > blue + 70)
        columns = np.where(yellow.mean(axis=0) > 0.25)[0]
        if columns.size == 0:
            return False
        # 把连续的列归成一颗颗按钮（列间断开超过 5 像素就算两颗）。
        spans, start, previous = [], columns[0], columns[0]
        for column in columns[1:]:
            if column - previous > 5:
                spans.append((start, previous))
                start = column
            previous = column
        spans.append((start, previous))

        x = point[0] * width
        y = point[1] * height
        if not (top <= y <= bottom):
            return False
        return any(left <= x <= right for left, right in spans if right - left > 30)

    @staticmethod
    def _click_point() -> tuple[float, float]:
        regions = json.loads(
            (_ROOT / "config" / "regions.json").read_text(encoding="utf-8")
        )
        regions = regions.get("regions", regions)
        x, y, width, height = regions["返回按钮"]
        return (x + width / 2, y + height / 2)

    def test_落点在两种版式的按钮上(self):
        point = self._click_point()

        for name, path in (("版式A 双倍奖励还在", _LAYOUT_A), ("版式B 次数用完", _LAYOUT_B)):
            with self.subTest(版式=name):
                self.assertTrue(
                    self._is_button(_frame(path), point),
                    msg=f"「返回」的落点 {point} 没落在{name}的按钮上",
                )

    def test_失败页的返回按钮也点得中(self):
        self.assertTrue(self._is_button(_frame(_FAILURE), self._click_point()))


class 宝箱要先开Tests(unittest.TestCase):
    """彩虹层打赢后头像下面会有一个宝箱，**不先开箱直接点返回没有用**。

    使用者实测：点了宝箱、等 5 秒动画，再点返回才回得到匹配页。原先程序只会
    一个劲点「返回」——而这个动作没有点击预算，会一直点下去。

    左右两个位置都要给出来：己方在左还是在右取决于当队长还是当队员，识别层
    分不清哪一侧才是自己的，索性两个几何落点都给，两个都点一遍。
    """

    @classmethod
    def setUpClass(cls):
        from wechat_helper.result_detector import ResultDetector

        cls.detector = ResultDetector()

    def test_有宝箱时给出左右两个位置(self):
        snapshot = self.detector.detect(_frame(_RAINBOW))

        self.assertIsNotNone(snapshot.chest_point_left)
        self.assertIsNotNone(snapshot.chest_point_right)
        self.assertNotEqual(
            snapshot.chest_point_left, snapshot.chest_point_right,
            msg="不能把两个点做成同一个点点两次",
        )

    def test_没宝箱的胜利页不会误报(self):
        """误报的后果是点在队友头像那一带，那里什么都没有——白点一次。"""
        for name, path in (("有双倍奖励", _LAYOUT_A), ("次数用完", _LAYOUT_B)):
            with self.subTest(版式=name):
                snapshot = self.detector.detect(_frame(path))
                self.assertIsNone(snapshot.chest_point_left)
                self.assertIsNone(snapshot.chest_point_right)

    def test_失败页不会误报(self):
        snapshot = self.detector.detect(_frame(_FAILURE))
        self.assertIsNone(snapshot.chest_point_left)
        self.assertIsNone(snapshot.chest_point_right)


class 结算页识别器Tests(unittest.TestCase):
    """量出「双倍奖励在不在」与「返回在哪」。

    「返回」认的是**两个字**不是整颗按钮：两种版式的按钮尺寸不一样（B 更宽
    更大），整颗按钮当模板会因尺寸差掉分，而字本身是一样的。
    """

    @classmethod
    def setUpClass(cls):
        from wechat_helper.result_detector import ResultDetector

        cls.detector = ResultDetector()

    def _relative(self, path: Path):
        frame = _frame(path)
        snapshot = self.detector.detect(frame)
        width, height = frame.size
        to_rel = lambda p: None if p is None else (p[0] / width, p[1] / height)  # noqa: E731
        return to_rel(snapshot.double_reward_point), to_rel(snapshot.back_point)

    def test_双倍奖励还在时找得到它(self):
        double, back = self._relative(_LAYOUT_A)

        self.assertIsNotNone(double)
        # **落点是那四个字的中心，不是按钮的正中心**（按钮 x 0.138~0.447，
        # 正中心 0.291）——模板改成只取字之后必然如此，而字本来就在按钮里。
        # 这里断言的是「落在按钮上」而不是某个具体坐标：具体坐标会随裁框微调
        # 而变，而真正要保证的一直是这一条。
        self.assertTrue(0.138 < double[0] < 0.447, f"落点 {double[0]:.3f} 跑到按钮外面了")
        self.assertTrue(0.915 < double[1] < 0.966, f"落点 {double[1]:.3f} 跑到按钮外面了")
        self.assertAlmostEqual(back[0], 0.729, delta=0.02)

    def test_次数用完时报告它不在(self):
        """**这不是识别失败，是正常状态**——所以只报 None，不记警告。"""
        double, back = self._relative(_LAYOUT_B)

        self.assertIsNone(double)
        self.assertAlmostEqual(back[0], 0.512, delta=0.02, msg="「返回」挪到了正中")

    def test_失败页两样都找得到(self):
        double, back = self._relative(_FAILURE)

        self.assertIsNotNone(double)
        self.assertAlmostEqual(back[0], 0.726, delta=0.02)

    def test_换了一张双倍券图标照样找得到(self):
        """实机 2026-08-16 14:27：彩虹1层打赢了，双倍奖励按钮**明明在画面上**，
        程序却直接点了「返回」。

        按钮里那张券的图标会变（取材那张是深蓝色，这两张是紫色的「双倍」券），
        而模板取的是**整颗按钮、连图标一起**：分数从 1.000 掉到 **0.7997**，
        而门槛正好是 0.80——差 **0.0003**。翻遍 282 张实机结算留档，有按钮的
        219 张里最低 0.7991，**已经低于自己的门槛**，也就是说这不是第一次漏，
        只是以前没人对着日志查。

        与「返回」认两个字不认整颗按钮是同一条：**认那四个不会变的字**。
        改完之后有按钮的 219 张最低 0.8447、没按钮的 63 张最高 0.3680。
        """
        for path in (_PURPLE_TICKET, _PURPLE_TICKET_2):
            with self.subTest(截图=path.name):
                double, _back = self._relative(path)
                self.assertIsNotNone(double, "看得见却认不出＝这一局的双倍白丢")
                self.assertAlmostEqual(double[0], 0.291, delta=0.06)
                self.assertAlmostEqual(double[1], 0.941, delta=0.02)


class 宝箱排在最前Tests(unittest.TestCase):
    """有箱子就先开箱——**它排在双倍奖励和返回之前**。

    不先开箱，点「返回」没有任何反应（使用者实测）。而「返回」这个动作没有
    点击预算，漏掉这一步就是一个劲点返回、永远回不去匹配页。

    左右两个位置各开一次——己方在左还是在右取决于当队长还是当队员，
    识别层分不清哪一侧才是自己的，索性两个都点一遍（点到队友那边没有
    任何副作用）。**先左后右**，某一侧已经开过就跳过它。
    """

    @staticmethod
    def _decide(*, chest, switch_on=False, left_opened=False, right_opened=False):
        from wechat_helper.policy.result_policy import (
            ResultSnapshot,
            next_result_action,
        )

        return next_result_action(
            claim_double_reward=switch_on,
            already_claimed=False,
            snapshot=ResultSnapshot(
                double_reward_point=(174, 1048),
                back_point=(306, 1048),
                chest_point_left=(180, 560) if chest else None,
                chest_point_right=(420, 560) if chest else None,
            ),
            chest_opened_left=left_opened,
            chest_opened_right=right_opened,
        )

    def test_有箱子就先开左边箱子(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(self._decide(chest=True), ResultAction.OPEN_CHEST_LEFT)

    def test_左边开完了才开右边(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(
            self._decide(chest=True, left_opened=True), ResultAction.OPEN_CHEST_RIGHT
        )

    def test_两边都开完了才轮到别的(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(
            self._decide(chest=True, left_opened=True, right_opened=True),
            ResultAction.RETURN,
        )

    def test_开箱排在双倍奖励之前(self):
        """双倍奖励也点不动——那一页要先把箱子开了。"""
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(
            self._decide(chest=True, switch_on=True), ResultAction.OPEN_CHEST_LEFT
        )

    def test_没箱子就照旧(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(self._decide(chest=False), ResultAction.RETURN)


class 结算页三条规则Tests(unittest.TestCase):
    """使用者拍板（2026-08-06）：开了双倍且看得见 → 领；其余一律直接返回。"""

    @staticmethod
    def _decide(*, switch_on: bool, visible: bool, claimed: bool = False):
        from wechat_helper.policy.result_policy import (
            ResultSnapshot,
            next_result_action,
        )

        return next_result_action(
            claim_double_reward=switch_on,
            already_claimed=claimed,
            snapshot=ResultSnapshot(
                double_reward_point=(174, 1048) if visible else None,
                back_point=(306, 1048),
            ),
        )

    def test_开了双倍且看得见就领(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(
            self._decide(switch_on=True, visible=True), ResultAction.CLAIM_DOUBLE
        )

    def test_开了双倍但看不见就直接返回(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(self._decide(switch_on=True, visible=False), ResultAction.RETURN)

    def test_没开双倍就直接返回(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(self._decide(switch_on=False, visible=True), ResultAction.RETURN)

    def test_本局已经领过就直接返回(self):
        from wechat_helper.policy.result_policy import ResultAction

        self.assertIs(
            self._decide(switch_on=True, visible=True, claimed=True), ResultAction.RETURN
        )

    def test_快照缺失时不领双倍(self):
        """没接识别器时宁可少领一次，也不往不知道在哪的位置点。"""
        from wechat_helper.policy.result_policy import ResultAction, next_result_action

        action = next_result_action(
            claim_double_reward=True, already_claimed=False, snapshot=None
        )

        self.assertIs(action, ResultAction.RETURN)
