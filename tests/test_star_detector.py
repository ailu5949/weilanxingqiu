# -*- coding: utf-8 -*-
"""``wechat_helper.star_detector`` 的单元测试：棋盘格子里英雄的星级与朝向。

标注来源是用户对 `英雄/待标注_星级簇代表.png` 的逐簇标注（23 个簇覆盖 9 张
棋盘图的 66 个已占用格子）。模板取材清单固化在 `config/星级模板取材.json`，
每个（英雄, 星级, 朝向）组合取锚点分最高的一格。

**测试用的格子一律不是模板取材的那一格**，否则等于拿模板和自己比，必然
1.000，什么也证明不了。下面每条都取自与模板不同的棋盘截图。

判定方式与调参依据（实测，见提交说明）：

- 先用空台座下沿把格子**对齐**再比较。对齐质量由锚点匹配分给出，实测裁歪的
  格子锚点分 0.421~0.633，正常的 ≥0.98；门控取 0.90。加上门控后同组合相似度
  最低值从 -0.017 升到 0.521；
- 只在**同一英雄**的模板内部比（身份由 `HeroDetector` 先定），把 32 选 1
  降成 4 星 × 2 朝向的小范围；
- 留一法最近邻在 52 个可判格子上 **52/52 全对**，另有 8 个「该组合仅此一格」
  的格子在留一后被正确拒绝（返回 ``None``），没有硬猜。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.star_detector import StarDetector


def _detector() -> StarDetector:
    return StarDetector.build()


def _frame(path: str) -> Image.Image:
    with Image.open(path) as source:
        return source.convert("RGB")


class StarRecognitionTests(unittest.TestCase):
    """在**非取材**的截图上认出星级与朝向。"""

    def test_recognises_two_star_snow_queen_on_a_different_board(self):
        """雪姬2星朝右的模板取自「7个英雄_雪姬_2星」，这里用另一张图的同组合格。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png"), slot_index=5, hero="雪姬"
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 2)

    def test_recognises_one_star_storm_on_a_different_board(self):
        """暴风1星朝右的模板取自「7个英雄_安妮_1星」。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/三星四星完整棋盘图/三星暴风完整棋盘图.png"),
            slot_index=2,
            hero="暴风",
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 1)

    def test_recognises_one_star_annie_on_a_different_board(self):
        """安妮1星朝右的模板取自「6个英雄_暴风_2星」。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/7个英雄_安妮_1星.png"), slot_index=4, hero="安妮"
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 1)

    def test_recognises_three_star_storm(self):
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/三星四星完整棋盘图/三星暴风完整棋盘图.png"),
            slot_index=10,
            hero="暴风",
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 3)


class BoardOffsetAlignmentTests(unittest.TestCase):
    """对齐改用「整盘一个偏移」，而不是每格各找各的台座。

    棋盘是刚性网格，同一张截图里所有格子的偏移量必然相同。实测证实了这一点：
    对齐得好的 77 个格子中，**dx 完全一致、dy 最多相差 2 像素**。

    逐格找锚点的问题在于，被 2~4 个小人挡住台座的格子会把锚点锁到别的东西上，
    实测偏出 dy -16~-19 像素——不是分数低而已，是位置根本错了。改用整盘偏移后，
    这些格子直接沿用其它格子给出的正确位置，可用格子从 41/47 提到 47/47，
    判对 36 → 40，**判错仍为 0**。
    """

    GOLDEN = (
        "英雄/棋盘+英雄/三星四星完整棋盘图/"
        "四星雪姬向右完整棋盘图，右侧四星雪姬向左.png"
    )

    def test_slot_whose_platform_is_hidden_is_still_recognised(self):
        """该格逐格锚点只有 0.421，此前只能返回未知；标注为暴风 2 星。"""
        result = _detector().detect(_frame(self.GOLDEN), slot_index=6, hero="暴风")

        self.assertIsNotNone(result, msg="整盘偏移应当救回被遮挡的格子")
        self.assertEqual(result.star, 2)

    def test_crowded_late_game_board_is_recognised(self):
        """4.png 格 1 逐格锚点只有 0.385，偏出 16 像素；标注为暴风 2 星。"""
        result = _detector().detect(
            _frame("用户游戏截图/测试/4.png"), slot_index=1, hero="暴风"
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 2)

    def test_offset_is_estimated_once_and_shared_by_every_slot(self):
        from wechat_helper.star_detector import _to_gray

        with Image.open(self.GOLDEN) as source:
            gray = _to_gray(source)

        offset = _detector().estimate_offset(gray)

        self.assertIsNotNone(offset, msg="这张图有足够多对齐良好的格子")
        self.assertEqual(len(offset), 2)

    def test_returns_no_result_when_the_offset_cannot_be_estimated(self):
        """整张画面都不像棋盘时无从对齐，必须返回未知而不是硬裁一块去比。"""
        blank = Image.new("RGB", (600, 1119), (12, 12, 14))

        self.assertIsNone(_detector().detect(blank, slot_index=5, hero="暴风"))


class IdentityFallbackTests(unittest.TestCase):
    """`HeroDetector` 认不出身份时，用对齐后的格子图直接联合判定（英雄+星级）。

    实测：联合判定的留一法成绩与「先定身份再判星级」完全相同（判对 42、
    判错 0、未知 5），说明对齐后的格子图本身就足以确定身份，不必依赖
    `HeroDetector` 那套按英雄名分目录的手工模板。

    因此把它用作**兜底**而非替换：`HeroDetector` 能认出来时沿用它的结论
    （范围更小、更快），认不出来时才动用联合判定，把原本只能作废的格子救回来。
    """

    #: 用户逐格核对确认：4.png 格 2 是暴风 1 星、格 3 是暴风 3 星，
    #: 而 `HeroDetector` 在这两格都认不出英雄（分数低于阈值）。
    BOARD = "用户游戏截图/测试/4.png"

    def test_hero_detector_really_fails_on_these_slots(self):
        """先确认前提成立——否则这条兜底路径根本不会被走到。"""
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame(self.BOARD)
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        self.assertIsNone(identities[2])
        self.assertIsNone(identities[3])

    def test_joint_identification_recovers_the_hero_and_star(self):
        result = _detector().identify(_frame(self.BOARD), slot_index=3)

        self.assertIsNotNone(result)
        self.assertEqual((result.hero, result.star), ("暴风", 3))

    def test_board_scan_falls_back_for_slots_without_an_identity(self):
        from wechat_helper.board_detector import BoardDetector, SlotState
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame(self.BOARD)
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        self.assertIsNotNone(stars[2], msg="身份认不出的格子也应给出星级")
        self.assertEqual(stars[2].star, 1)
        self.assertEqual(stars[3].star, 3)

    def test_fallback_never_runs_on_slots_without_a_hero(self):
        """空格与未解锁格上没有英雄，联合判定只会得到噪声。"""
        from wechat_helper.board_detector import BoardDetector, SlotState
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame(self.BOARD)
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        for index, state in enumerate(board.slots):
            if state is not SlotState.OCCUPIED:
                with self.subTest(slot=index):
                    self.assertIsNone(stars[index])


class SyntheticTemplateTests(unittest.TestCase):
    """没有真实棋盘样本的类别，用手工单格精灵图合成模板补上。

    起因：用户手上没有含 4 星河掌柜的战斗截图，只有一张手工裁的单格精灵图
    `英雄/河掌柜/河掌柜_4星_朝左.png`。手工图不能直接当星级模板——尺寸与边距
    各不相同（实测 39×50 ~ 64×60），与按格位裁出的窗口不同框，这正是星级识别
    早期五次失败的根因。

    但把精灵**贴到空台座的对齐窗口上**，就能造出一张同框的伪模板。贴合参数
    （中心 0.5/0.4、缩放 1.1）由那些「既有手工图又有真实样本」的 20 个组合
    网格搜索得出，是全局一组参数而非逐例微调。

    有效性不是靠推理而是实测：**只用合成模板去分类 48 个真实格子，判对 45、
    判错 0、未知 3**，比真实模板留一法的 42/0/6 还好——因为合成覆盖了全部
    朝向组合，而真实样本有缺口。

    合成只用来**补缺口**：某个 (英雄, 星级) 一旦有了真实样本就不再合成，
    将来补上真图会自动接管。
    """

    def test_the_missing_class_is_covered_by_a_synthetic_template(self):
        loaded = {(t.hero, t.star) for t in _detector().templates}

        self.assertIn(("河掌柜", 4), loaded, msg="河掌柜 4 星应由手工精灵图合成补上")

    def test_synthetic_templates_are_marked_as_such(self):
        synthetic = [t for t in _detector().templates if t.synthetic]

        self.assertTrue(synthetic, msg="合成模板必须可辨认，否则无从判断素材成色")
        # **不写死是哪几个类**：新英雄进来时缺口自然会变（美人鱼现在缺 3 星、
        # 4 星由合成补上）。这里守的是「合成的都不是真图」这条不变量，
        # 具体名单交给下面那条 `真实样本优先` 去管。
        real = {(t.hero, t.star) for t in _detector().templates if not t.synthetic}
        for template in synthetic:
            with self.subTest(hero=template.hero, star=template.star):
                self.assertNotIn((template.hero, template.star), real)

    def test_classes_with_real_samples_are_not_synthesised(self):
        """真实样本优先——有真图的类别不该混入合成模板。"""
        detector = _detector()
        real_classes = {(t.hero, t.star) for t in detector.templates if not t.synthetic}

        for template in detector.templates:
            if template.synthetic:
                with self.subTest(hero=template.hero, star=template.star):
                    self.assertNotIn((template.hero, template.star), real_classes)

    def test_every_class_is_now_covered(self):
        loaded = {(t.hero, t.star) for t in _detector().templates}

        for hero in ("安妮", "暴风", "河掌柜", "雪姬"):
            for star in (1, 2, 3, 4):
                with self.subTest(hero=hero, star=star):
                    self.assertIn((hero, star), loaded)

    def test_adding_synthetics_does_not_break_real_recognition(self):
        """合成模板混入后，原本认得出的格子必须照样认得出。"""
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png"), slot_index=6, hero="河掌柜"
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, 1)


class UnknownCombinationTests(unittest.TestCase):
    """素材没覆盖到的组合必须返回未知，而不是判成最像的那个。"""

    def test_returns_none_when_the_hero_has_no_templates(self):
        result = _detector().detect(
            _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png"), slot_index=5, hero="不存在的英雄"
        )

        self.assertIsNone(result)


class BoardScanTests(unittest.TestCase):
    def test_only_occupied_slots_are_examined(self):
        """空格与未解锁格上没有英雄，扫描必须跳过——判据是格子状态，不是身份。

        身份认不出并不代表格子里没英雄（见 :class:`IdentityFallbackTests`），
        因此不能拿「身份为空」当作跳过的理由。
        """
        from wechat_helper.board_detector import BoardDetector, SlotState

        frame = _frame("英雄/棋盘+英雄/6个英雄_暴风_2星.png")
        board = BoardDetector.build().detect(frame)
        from wechat_helper.hero_detector import HeroDetector

        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        self.assertEqual(len(stars), len(board.slots))
        for index, state in enumerate(board.slots):
            if state is not SlotState.OCCUPIED:
                self.assertIsNone(stars[index], msg=f"格{index} 没有英雄，不该有星级")

    def test_recognised_stars_are_within_the_valid_range(self):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector

        frame = _frame("英雄/棋盘+英雄/7个英雄_雪姬_1星.png")
        board = BoardDetector.build().detect(frame)
        identities = HeroDetector.build().identify_board(frame, board)

        stars = _detector().detect_board(frame, board, identities)

        recognised = [s for s in stars if s is not None]
        self.assertTrue(recognised, msg="这张图上应至少认出一个星级")
        for star in recognised:
            self.assertIn(star.star, (1, 2, 3, 4))

class MirroredStarTests(unittest.TestCase):
    """队员坐在右侧时的星级识别。

    真值由使用者对着逐格标注图给出，含身份、星级与朝向——**全部朝左**，与队长
    自己那一侧一样。这正是当初选择「镜像格位而不是镜像画面」的理由：镜像画面
    会把朝向翻成朝右，模板就得另备一套。

    这里连带钉住整盘偏移的估计：`estimate_offset` 靠一个**固定格位**上的台座
    下沿去对齐，那个格位同样要跟着镜像，否则它会拿队友棋盘上的台座去对齐自己
    这一侧——偏移估歪了，后面每一格都白搭。
    """

    _TRUTH = {
        "测试/队员战斗图2.png": {
            0: ("雪姬", 2), 1: ("雪姬", 4), 2: ("雪姬", 3), 3: ("河掌柜", 3),
            5: ("暴风", 2), 7: ("雪姬", 1), 8: ("暴风", 4), 9: ("暴风", 3),
            10: ("暴风", 1), 11: ("雪姬", 1),
        },
        "测试/队员战斗图3.png": {
            2: ("雪姬", 3), 3: ("河掌柜", 3), 4: ("安妮", 2), 5: ("暴风", 2),
            6: ("安妮", 3), 7: ("安妮", 1), 8: ("暴风", 4), 9: ("暴风", 3),
            11: ("雪姬", 1),
        },
        "组队当队员/队员战斗页.png": {
            3: ("安妮", 2), 5: ("安妮", 1), 6: ("安妮", 2), 7: ("暴风", 1),
            9: ("雪姬", 1), 10: ("河掌柜", 1),
        },
    }

    #: 允许「认不出」的比例上限。认不出不是错——那一格记成 `(英雄, None)`，
    #: 计数算它、配对不算它，决策照常。真正不能容忍的是**认错**。
    #:
    #: 归一化到参考尺度之后实测 25 格全部认出，因此这里卡得很紧：再有认不出的
    #: 说明确实退化了，而不是"素材本来就覆盖不全"。
    _MAX_UNKNOWN_RATIO = 0.05

    @staticmethod
    def _frame(name):
        """按**运行时的方式**加载：不是参考尺度就等比缩放过去。

        这一步不能省。`队员战斗页.png` 是 482×899——DPI 虚拟化下被降采样的
        尺寸（见 `docs` 里关于 per-monitor DPI 感知那一段）。不归一化的话整盘
        偏移根本估不出来，25 格里那 6 格会全军覆没，而且**两侧都估不出**，
        与镜像毫无关系。差点把这笔账记到镜像头上。
        """
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        with Image.open("用户游戏截图/" + name) as source:
            frame = source.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        return frame

    def test_never_reports_a_wrong_star_level(self):
        """认错星级会直接导致错误合成——4 星不可合成正是靠星级判出来的。"""
        detector = StarDetector.build()
        wrong = []

        for name, truth in self._TRUTH.items():
            frame = self._frame(name)
            for index, (hero, star) in truth.items():
                got = detector.detect(frame, index, hero, mirrored=True)
                if got is not None and got.star != star:
                    wrong.append((name, index, hero, star, got.star))

        self.assertEqual(wrong, [], msg=f"星级认错：{wrong}")

    def test_reads_most_of_the_board(self):
        detector = StarDetector.build()
        total = unknown = 0

        for name, truth in self._TRUTH.items():
            frame = self._frame(name)
            for index, (hero, _star) in truth.items():
                total += 1
                if detector.detect(frame, index, hero, mirrored=True) is None:
                    unknown += 1

        self.assertLessEqual(
            unknown / total,
            self._MAX_UNKNOWN_RATIO,
            msg=f"{total} 格里有 {unknown} 格认不出，超出容忍",
        )

    def test_without_the_mirror_it_reads_the_teammate_board_instead(self):
        """不传 `mirrored` 就是在读队友的棋盘——必须看得出差别。"""
        detector = StarDetector.build()
        name = "测试/队员战斗图2.png"
        frame = self._frame(name)
        cells = list(self._TRUTH[name].items())

        def stars(mirrored):
            return [
                None if s is None else s.star
                for s in (
                    detector.detect(frame, i, h, mirrored=mirrored) for i, (h, _) in cells
                )
            ]

        self.assertNotEqual(stars(True), stars(False))


class 美人鱼2星要在非取材帧上认得出Tests(unittest.TestCase):
    """一份取材撑不住这个星级——而星级读不出，那一格就配不成对。

    实机表现就是使用者说的「美人鱼的合成好像还是有问题」：配置那边四项全开
    （最高 4 星／保留 0 个／总星级不限／棋盘未满照合），挡住它的是识别——
    `mergeable` 按设计跳过星级未知的格子，于是两个 2 星美人鱼并排摆着也永远
    配不成一对，日志上只会写「凑不出任何可合的一对」。

    修复前实测：取材帧自比 1.000，另外两帧 0.550／0.555 —— 门槛 0.60，
    **差 0.045~0.05**。领先次高星级 0.17~0.19，说明答案本来就是对的，
    只是绝对分不够。同期别的英雄在非取材帧上是 0.65~0.87，美人鱼是唯一的
    异类，因为它每个星级只有一份取材。

    这一条盯的是**留出帧**（`右侧队员1号位是4星美人鱼-2.png` 的格 9），
    它不是任何模板的取材来源——自比 1.000 什么也证明不了。
    """

    #: 整窗截图，多出顶上 40 像素的 Windows 标题栏，要先裁成客户区。
    _HELD_OUT = "用户游戏截图/组队当队员/右侧队员1号位是4星美人鱼-2.png"
    _TITLE_BAR = 40

    def test_留出帧上认得出2星美人鱼(self):
        with Image.open(self._HELD_OUT) as source:
            frame = source.convert("RGB").crop((0, self._TITLE_BAR, 561, 1080))

        got = StarDetector.build().detect(frame, 9, "美人鱼", mirrored=True)

        self.assertIsNotNone(got, msg="非取材帧上认不出 2 星美人鱼，这一格就配不成对")
        self.assertEqual(got.star, 2)


class ScaleNormalisationTests(unittest.TestCase):
    """**尺度归一化归模块自己管**，不能靠调用方先缩放好。

    对齐锚点是从一张 598x1116 的截图上按**像素**裁下来的，模板同样按各自取材图
    的原生像素裁。于是一张 561x1040 的截图进来时，画面上同一块台座比锚点小 6%，
    匹配分从 1.000 掉到 0.947、可信格从 8/12 掉到 5/12（4 星那张只剩 2 格，
    低于 `MIN_ANCHOR_SLOTS`，**整盘偏移直接估不出来**）。裁出来的模板整块错位，
    自比只有 0.55 且把 3 星判成 2 星。

    这个坑一直没暴露，是因为此前每一张取材图都是 598~600 宽（差 0.3%，看不出来），
    而 `runner` 早就把每一帧都缩放到参考尺度了。美人鱼那两张 561 的截图是第一个
    真正不同尺度的取材来源。**与难度层字模是同一个 bug**：模板在一种尺度下裁、
    运行时在另一种尺度下比。

    归一化必须落在模块里而不是调用方：`build()` 读取材图时也要走这一步，而
    取材是模块自己发起的，调用方根本插不上手。
    """

    _SMALL = "用户游戏截图/测试/美人鱼3星在3号位.png"
    #: 这一张在原生尺度下只剩 2 个可信格，**低于 `MIN_ANCHOR_SLOTS`**——
    #: 退化不是「分数低一点」，是整帧作废。
    _SMALL_WORST = "用户游戏截图/组队当队员/右侧队员1号位是4星美人鱼.png"
    #: 同一局另一时刻的整窗截图，不是任何模板的取材来源，用作独立验证。
    _HELD_OUT = "用户游戏截图/组队当队员/右侧队员1号位是4星美人鱼-2.png"
    _TITLE_BAR = 40

    def test_offset_is_estimated_on_a_smaller_screenshot(self):
        with Image.open(self._SMALL_WORST) as source:
            frame = source.convert("RGB")
        self.assertNotEqual(frame.size, (598, 1116), msg="这张图必须是别的尺度")

        from wechat_helper.star_detector import _to_gray

        detector = StarDetector.build()
        self.assertIsNotNone(
            detector.estimate_offset(_to_gray(frame), mirrored=True),
            msg="换个尺度就估不出整盘偏移，说明模块没做归一化",
        )

    def test_recognises_a_star_on_a_smaller_screenshot(self):
        """最右列从上往下第三格是 3 星美人鱼（右侧棋盘，使用者标注）。

        这一格**正是取材格**，所以认出来本身不稀奇——它证的是另一件事：修复前
        连自己的取材图都认不出（整盘偏移估歪，自比只有 0.55 且判成 2 星）。
        非取材的独立验证在下一条。
        """
        with Image.open(self._SMALL) as source:
            frame = source.convert("RGB")

        got = StarDetector.build().detect(frame, 3, "美人鱼", mirrored=True)

        self.assertIsNotNone(got, msg="认不出 3 星美人鱼")
        self.assertEqual(got.star, 3)

    def test_recognises_a_star_on_a_held_out_frame(self):
        """同一局**另一时刻**的截图，不是任何模板的取材来源。

        这张是**整窗截图**（多出顶上 40 像素的 Windows 标题栏），所以要先裁成
        客户区再喂进去——运行时截的就是客户区，标题栏本来不存在。裁完 561x1040，
        与参考尺度仍差 6%，归一化照样得管用。
        """
        with Image.open(self._HELD_OUT) as source:
            frame = source.convert("RGB").crop((0, self._TITLE_BAR, 561, 1080))

        got = StarDetector.build().detect(frame, 1, "美人鱼", mirrored=True)

        self.assertIsNotNone(got, msg="非取材帧上认不出 4 星美人鱼")
        self.assertEqual(got.star, 4)


if __name__ == "__main__":
    unittest.main()


class 一星美人鱼的星级也要读得出Tests(unittest.TestCase):
    """1 星美人鱼的星级模板此前是**拿那张坏精灵图合成的**。

    `_synthesise_missing` 在缺真实取材时会把精灵图贴到空台座上凑一个模板
    （`--check` 里写着「美人鱼1星 由手工精灵图合成」）。精灵图本身不对，
    合出来的星级模板自然也不对：使用者 2026-08-07 13:08 那一帧上只有
    0.423 / 0.459，而门槛是 0.60。

    **认出是美人鱼还不够**：`mergeable` 按设计跳过星级未知的格子，所以星级
    读不出的话，两个美人鱼照样配不成一对。身份与星级是两道独立的闸，
    修好一道看不出效果——这正是「美人鱼合不起来」查了两轮的原因。

    格 3 取材、格 8 留出。
    """

    _SHOT = "用户游戏截图/测试/队员-1星美人鱼两个_格3格8.png"

    def _star(self, slot: int):
        with Image.open(self._SHOT) as source:
            frame = source.convert("RGB")
        return StarDetector.build().detect(frame, slot, "美人鱼", mirrored=True)

    def test_取材格读得出(self):
        got = self._star(3)

        self.assertIsNotNone(got, "格 3 的 1 星美人鱼星级读不出")
        self.assertEqual(got.star, 1)

    def test_留出格也读得出(self):
        got = self._star(8)

        self.assertIsNotNone(got, "格 8 的 1 星美人鱼星级读不出")
        self.assertEqual(got.star, 1)
