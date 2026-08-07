# -*- coding: utf-8 -*-
"""``wechat_helper.board_detector`` 的单元测试，全部用真实战斗截图验证。

两张截图构成互补的验证集：

- `状态/召唤前_未召唤英雄.png`：开局 7 格全空，其余 5 个候选位未解锁；
- `状态/召唤后_7格占满且在底部生成新的空格子.png`：开局 7 格占满，底部
  随机解锁出第 8 格且为空。

这两张图覆盖了三种格子状态各自的典型样子，也覆盖了「解锁位置随机」这条
规则的实际表现（第 8 格出现在开局 7 格之外）。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.board_detector import (
    CANDIDATE_SLOTS,
    BoardDetector,
    SlotState,
)
from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config

BOARD_DIR = "英雄/棋盘+英雄"
HIGH_STAR_DIR = f"{BOARD_DIR}/三星四星完整棋盘图"

EMPTY_BOARD = "状态/召唤前_未召唤英雄.png"
FULL_BOARD = "状态/召唤后_7格占满且在底部生成新的空格子.png"


def _detector() -> BoardDetector:
    return BoardDetector.build()


class EmptyBoardTests(unittest.TestCase):
    def test_initial_board_has_seven_empty_slots_and_five_locked(self):
        snapshot = _detector().detect(Image.open(EMPTY_BOARD))

        self.assertEqual(snapshot.empty_count, 7)
        self.assertEqual(snapshot.occupied_count, 0)
        self.assertEqual(snapshot.locked_count, 5)
        self.assertEqual(snapshot.unlocked_count, 7)


class FullBoardTests(unittest.TestCase):
    def test_seven_occupied_plus_one_randomly_unlocked_empty_slot(self):
        snapshot = _detector().detect(Image.open(FULL_BOARD))

        self.assertEqual(snapshot.occupied_count, 7)
        self.assertEqual(snapshot.empty_count, 1)
        self.assertEqual(snapshot.locked_count, 4)
        self.assertEqual(snapshot.unlocked_count, 8)

    def test_newly_unlocked_slot_is_outside_the_initial_seven(self):
        """第 8 格解锁在开局 7 格之外，正是「解锁位置随机」的实际表现。"""
        snapshot = _detector().detect(Image.open(FULL_BOARD))

        empty_indexes = [i for i, state in enumerate(snapshot.slots) if state is SlotState.EMPTY]

        self.assertEqual(len(empty_indexes), 1)
        self.assertNotIn(empty_indexes[0], BoardDetector.INITIAL_SLOT_INDEXES)


class CrossValidationTests(unittest.TestCase):
    """用未参与调参的棋盘截图交叉验证，文件名里的英雄数即为标注。

    `6个英雄_暴风_2星` 曾暴露过一个真实缺陷：2 星英雄是并排两个小人，会盖住
    台座左边框，只看左边沿会把该格误判为未解锁（漏掉一个英雄）。因此改为
    下沿与左边沿取较高者。这条用例把该场景固定下来。
    """

    def test_board_with_six_heroes_reports_six_occupied(self):
        snapshot = _detector().detect(Image.open("英雄/棋盘+英雄/6个英雄_暴风_2星.png"))

        self.assertEqual(snapshot.occupied_count, 6)

    def test_board_with_seven_heroes_reports_seven_occupied(self):
        snapshot = _detector().detect(Image.open("英雄/棋盘+英雄/7个英雄_雪姬_1星.png"))

        self.assertEqual(snapshot.occupied_count, 7)


class LabelledBoardTests(unittest.TestCase):
    """唯一一张有**逐格标注**的棋盘，标注由用户给出，是本模块的黄金验证集。

    标注内容（左侧为己方棋盘，共 6 行 12 格）：

    ===  ====  ======================================
    行    格数  内容
    ===  ====  ======================================
    1    1     空
    2    2     四星安妮朝右、二星雪姬朝右
    3    2     一星河掌柜朝右、三星雪姬朝右
    4    3     一星雪姬朝左、二星暴风朝右、四星雪姬朝右
    5    3     一星暴风朝右、三星安妮朝右、二星安妮朝右
    6    1     一星雪姬朝左
    ===  ====  ======================================

    即：12 格全部解锁，第 1 行为空、其余 11 格均有英雄。

    **第 1 行那一格是本模块最难的一格**，它逼出了「空 / 未解锁」判据的第二次
    改进。它是空台座，但台座下沿被**下面一格安妮顶上来的耳朵**挡住，只看下沿
    只有 +0.126，会被判成未解锁。此前发现的遮挡是「格子里的英雄挡住自己的
    台座」，这里是**下面那格的高个子英雄挡住上面那格**，同一问题的另一种形式。

    改用整格与空台座模板比对后，该格得 +0.255——高于全部 13 个确认未解锁的
    格子（最高 +0.119），只是够不到空台座的常规区间（最低 +0.600）。
    """

    BOARD = f"{HIGH_STAR_DIR}/四星雪姬向右完整棋盘图，右侧四星雪姬向左.png"

    def test_matches_the_per_cell_labels(self):
        snapshot = _detector().detect(Image.open(self.BOARD))

        self.assertEqual(snapshot.unlocked_count, 12, msg="标注为 12 格全部解锁")
        self.assertEqual(snapshot.occupied_count, 11, msg="标注为 11 格有英雄")
        self.assertEqual(snapshot.locked_count, 0)

    def test_an_empty_slot_shadowed_by_the_hero_below_is_still_unlocked(self):
        """空台座被下方英雄挡住下沿时仍须判为「空」，不能算未解锁。"""
        snapshot = _detector().detect(Image.open(self.BOARD))

        self.assertIs(snapshot.slots[0], SlotState.EMPTY)

    def test_no_slot_other_than_the_first_row_is_free(self):
        snapshot = _detector().detect(Image.open(self.BOARD))

        for index in range(1, 12):
            with self.subTest(slot=index):
                self.assertIs(snapshot.slots[index], SlotState.OCCUPIED)


class UserLabelledBoardTests(unittest.TestCase):
    """用户逐格标注的 4 张实测截图，48 格全部真值——本模块最强的验证集。

    这批标注一次性暴露了旧判定的两类失败，且两类方向相反：

    - `4.png` 格 1、格 7 站着 2~3 个小人却被判成**未解锁**：小人把台座挡住，
      下沿匹配只剩 0.089；
    - `1.png`/`3.png` 格 1 是水面（未解锁）却被判成**空**：水面纹理恰好让
      下沿拿到 0.330。

    根因是旧算法把最不可靠的信号放在第一步——「有英雄」时台座必然被遮挡，
    此时台座分横跨 0.089~0.945，整个区间都覆盖到了，不可能分开。

    新顺序反过来：先用纹理判「有没有英雄」（英雄只能站在已解锁格上，所以
    认出英雄就等于认出已解锁，台座被挡与否都不影响结论），剩下的低纹理格子
    再用台座下沿分「空 / 未解锁」。两个信号在这 48 格上的间隔分别是 +0.074
    与 +0.433，而旧的融合信号是 **重叠 -0.241**。
    """

    #: 逐格真值：未列出的下标即为「有英雄」。
    TRUTH = {
        "用户游戏截图/测试/1.png": (frozenset({0, 1, 3}), frozenset({2, 4, 8, 9})),
        "用户游戏截图/测试/2.png": (frozenset({0}), frozenset({5, 8})),
        "用户游戏截图/测试/3.png": (frozenset({0, 1, 2}), frozenset({8, 11})),
        "用户游戏截图/测试/4.png": (frozenset({0}), frozenset({5})),
    }

    def test_every_labelled_slot_is_classified_correctly(self):
        detector = _detector()
        for path, (locked, empty) in self.TRUTH.items():
            snapshot = detector.detect(Image.open(path))
            for index, state in enumerate(snapshot.slots):
                expected = (
                    SlotState.LOCKED if index in locked
                    else SlotState.EMPTY if index in empty
                    else SlotState.OCCUPIED
                )
                with self.subTest(path=path, slot=index):
                    self.assertIs(state, expected)

    def test_heroes_are_never_hidden_by_an_occluded_platform(self):
        """有英雄的格子绝不能被判成未解锁——否则这些英雄对程序根本不存在。"""
        detector = _detector()
        for path, (locked, empty) in self.TRUTH.items():
            occupied = set(range(12)) - locked - empty
            snapshot = detector.detect(Image.open(path))
            for index in sorted(occupied):
                with self.subTest(path=path, slot=index):
                    self.assertIs(snapshot.slots[index], SlotState.OCCUPIED)


class BoardShapeTests(unittest.TestCase):
    """棋盘是 6 行菱形，每行格数 1/2/2/3/3/1。"""

    def test_rows_have_the_labelled_slot_counts(self):
        counts: dict[int, int] = {}
        for row, _column in CANDIDATE_SLOTS:
            counts[row] = counts.get(row, 0) + 1

        self.assertEqual([counts[r] for r in sorted(counts)], [1, 2, 2, 3, 3, 1])


class GridConsistencyTests(unittest.TestCase):
    def test_derived_initial_slots_match_calibrated_regions(self):
        """推断出的网格必须与 `regions.json` 中实测标定的开局 7 格吻合。

        12 个候选位里只有 7 个是在截图上逐个画框验证过的，另外 5 个由网格
        外推得到。这条测试把外推锁在实测值上：一旦网格常数被改动到与标定
        坐标不符，立刻失败。
        """
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = _detector()

        for order, index in enumerate(BoardDetector.INITIAL_SLOT_INDEXES, start=1):
            with self.subTest(slot=order):
                derived = detector.slot_region(index)
                calibrated = regions[f"英雄格子_{order:02d}"]
                self.assertAlmostEqual(derived.x, calibrated.x, places=3)
                self.assertAlmostEqual(derived.y, calibrated.y, places=3)

    def test_candidate_positions_are_exactly_twelve(self):
        """候选格位恰好 12 个，与「最多解锁 12 格」的规则一致。

        棋盘是 6 行菱形，每行格数 1/2/2/3/3/1，由用户的逐格标注确定。
        """
        self.assertEqual(len(CANDIDATE_SLOTS), 12)


class HighStarBoardTests(unittest.TestCase):
    """三星/四星棋盘：解锁格更多，且英雄以多个并排小人的形态出现。

    其中一张有逐格标注，已由 :class:`LabelledBoardTests` 精确验证；其余三张
    没有标注，这里只断言规则不变量（解锁格数 7~12，且多于开局的 7 格）。
    """

    BOARDS = (
        "英雄/棋盘+英雄/三星四星完整棋盘图/三星暴风完整棋盘图.png",
        "英雄/棋盘+英雄/三星四星完整棋盘图/四星雪姬向右完整棋盘图，右侧四星雪姬向左.png",
        "英雄/棋盘+英雄/三星四星完整棋盘图/四星暴风向右完整棋盘图，右侧三星暴风向左.png",
        "英雄/棋盘+英雄/三星四星完整棋盘图/四星暴风向左完整棋盘图.png",
    )

    def test_unlocked_count_stays_within_the_rule_bounds(self):
        """解锁格数必须落在 7~12 之间——开局 7 格，最多 12 格。"""
        detector = _detector()
        for path in self.BOARDS:
            with self.subTest(path=path):
                snapshot = detector.detect(Image.open(path))

                self.assertGreaterEqual(snapshot.unlocked_count, 7)
                self.assertLessEqual(snapshot.unlocked_count, 12)

    def test_high_star_boards_unlock_more_than_the_initial_seven(self):
        """三星/四星意味着已经召唤过很多次，解锁格必然多于开局的 7 格。"""
        detector = _detector()
        for path in self.BOARDS:
            with self.subTest(path=path):
                self.assertGreater(detector.detect(Image.open(path)).unlocked_count, 7)


class SlotUnlockRuleTests(unittest.TestCase):
    """`slot_unlocked = min(7 + summon_count // 5, 12)` 与画面实测的对照。"""

    def test_detected_unlocked_count_never_below_seven(self):
        for path in (EMPTY_BOARD, FULL_BOARD):
            with self.subTest(path=path):
                snapshot = _detector().detect(Image.open(path))

                self.assertGreaterEqual(snapshot.unlocked_count, 7)
                self.assertLessEqual(snapshot.unlocked_count, 12)


if __name__ == "__main__":
    unittest.main()


class MirroredBoardTests(unittest.TestCase):
    """队员坐在右侧，棋盘与队长完全镜像。

    真值由使用者对着逐格编号的标注图给出（`用户游戏截图/测试/队员棋盘标注_*.png`）：

    - `队员战斗页.png`：未解锁 0、1、2、11；空 4、8；其余站人
      （3=2星安妮、5=1星安妮、6=2星安妮、7=1星暴风、9=1星雪姬、10=1星河掌柜，
      **全部朝左**）；
    - 两张波次 1 的：未解锁 0、1、2、3、11；空 4~10。

    **镜像的是格位，不是画面。** 两种做法在几何上等价（实测命中数逐张相同），
    但镜像画面会把英雄的朝向一起翻过来——使用者确认这些英雄都朝左，翻完就成了
    朝右，身份识别得改用另一套模板。镜像格位则什么都不动。
    """

    #: 逐格真值。前三张由使用者对着标注图确认；后两张（`队员战斗图2/3`）是
    #: 目前**唯一**能看到格 0、1、2 解锁形态的样本，尚待使用者复核。
    _TRUTH = {
        "队员战斗页.png": (
            "locked locked locked occupied empty occupied occupied occupied "
            "empty occupied occupied locked"
        ),
        "进入战斗页，当前用户作为队员在右侧格子，跟左侧完全镜像.png": (
            "locked locked locked locked empty empty empty empty empty empty empty locked"
        ),
        "进入战斗页，机关激活动画，等待2秒即可.png": (
            "locked locked locked locked empty empty empty empty empty empty empty locked"
        ),
        # 12 格全解锁——终于有了格 0、1、2 站着人的样子。
        "../测试/队员战斗图2.png": (
            "occupied occupied occupied occupied empty occupied empty occupied "
            "occupied occupied occupied occupied"
        ),
        # 同一局更早：格 0 还锁着，格 1、10 空。
        "../测试/队员战斗图3.png": (
            "locked empty occupied occupied occupied occupied occupied occupied "
            "occupied occupied empty occupied"
        ),
    }


    @staticmethod
    def _frame(name):
        with Image.open("用户游戏截图/组队当队员/" + name) as source:
            return source.convert("RGB")

    def _expected(self, name):
        return [SlotState(word) for word in self._TRUTH[name].split()]

    def test_the_mirrored_slot_region_is_the_left_one_reflected(self):
        detector = BoardDetector.build()

        for index in range(12):
            with self.subTest(格位=index):
                left = detector.slot_region(index)
                right = detector.slot_region(index, mirrored=True)

                self.assertAlmostEqual(right.x, 1.0 - left.x - left.width, places=6)
                self.assertEqual((right.y, right.width, right.height),
                                 (left.y, left.width, left.height))

    def test_reads_every_cell_of_the_member_board(self):
        """五张实机截图 60 格全对，**格 0、格 1 也在内**。

        这两格曾经长期判不准（见 `MirroredSceneryIsNotAHeroTests`）：格 0 在镜像
        位置上压着蓝色机关塔，纹理与真英雄的区间重叠，当时的结论是「不是调阈值
        能解决的」，于是它们被排除在断言之外。加了饱和度这一步之后不必再排除——
        **不排除本身就是这条修复的验收标准**。
        """
        detector = BoardDetector.build()

        for name in self._TRUTH:
            with self.subTest(截图=name):
                got = detector.detect(self._frame(name), mirrored=True).slots
                want = self._expected(name)

                for index in range(12):
                    with self.subTest(格位=index):
                        self.assertIs(got[index], want[index])

    def test_the_only_mistake_is_calling_a_locked_cell_unlocked(self):
        """错的方向只有一个，而这个方向恰好是安全的那个。

        把锁着的格子读成已解锁，会让「已解锁格数」偏大，于是「棋盘坐满」更难
        成立、**僵局强制合成更不容易被触发**——僵局是唯一一条会让所有合成限制
        统统让路的规则，宁可它少触发。

        反过来（把解锁的读成锁着）才是危险方向：那正是当初误合出两个 4 星安妮
        的那条路径。这条测试就是防止哪天改动把错误方向翻过来。
        """
        detector = BoardDetector.build()

        for name in self._TRUTH:
            got = detector.detect(self._frame(name), mirrored=True).slots
            want = self._expected(name)
            for index in range(12):
                if got[index] is want[index]:
                    continue
                with self.subTest(截图=name, 格位=index):
                    self.assertIs(
                        want[index],
                        SlotState.LOCKED,
                        msg="出现了「把已解锁的格子读成锁着」——这是危险方向",
                    )

    def test_the_left_side_reading_is_untouched(self):
        """默认仍读左侧：队长路线一个字都不该受影响。"""
        detector = BoardDetector.build()
        frame = self._frame("队员战斗页.png")

        self.assertNotEqual(
            list(detector.detect(frame).slots),
            list(detector.detect(frame, mirrored=True).slots),
        )


class 空格被下方英雄顶住时仍要判成空Tests(unittest.TestCase):
    """空台座的图案会被**下面那一格**的英雄顶上来挡住，而挡住不等于没解锁。

    实机 2026-08-07 11:14（`ScreenShot_2026-08-07_111452_127.png`，队员那半边）：
    格 6 是一个空着的已解锁格，它下面的格 9 站着两只 2 星安妮，熊头伸进格 6 的
    下半格，把台座图案盖掉了——整格匹配只剩 **0.105**，门槛 0.20，判成「未解锁」。

    后果不是「少一个空位」这么轻：**已解锁格数被低报正是僵局强制合成的触发
    条件**（`board_full` 成立、已解锁 < 12）。于是那一帧明明能召唤，程序却宣布
    僵局并强行合成——僵局通道会让所有合成限制统统让路，正是当初误合出两个
    4 星安妮的那条路。使用者看到的就是「中间明明有个空，为什么不召唤」。

    方向上的不对称决定了怎么改：**拿不准时宁可判「空」**。误判成空只是去点一下
    召唤、什么也不会发生，而那条「连着召唤场上英雄数一点没涨就停手」的闸接得住；
    误判成未解锁却会假僵局，代价是一次不可逆的错误合成。
    """

    _SHOT = "用户游戏截图/ScreenShot_2026-08-07_111452_127.png"
    #: 使用者那一帧的逐格真值（队员，右侧棋盘）。
    _LOCKED = frozenset({0, 1, 2, 11})
    _EMPTY = frozenset({6})

    def test_被顶住的空格判成空(self):
        snapshot = BoardDetector.build().detect(Image.open(self._SHOT), mirrored=True)

        self.assertIs(snapshot.slots[6], SlotState.EMPTY)

    def test_这一帧十二格全部判对(self):
        snapshot = BoardDetector.build().detect(Image.open(self._SHOT), mirrored=True)

        for index, state in enumerate(snapshot.slots):
            expected = (
                SlotState.LOCKED if index in self._LOCKED
                else SlotState.EMPTY if index in self._EMPTY
                else SlotState.OCCUPIED
            )
            with self.subTest(格=index):
                self.assertIs(state, expected)

    def test_这一帧不算坐满(self):
        """`board_full` 成立正是僵局的前一半，这一条盯的是使用者看得见的结论。"""
        snapshot = BoardDetector.build().detect(Image.open(self._SHOT), mirrored=True)

        self.assertIn(SlotState.EMPTY, snapshot.slots, msg="没有空位，程序就会宣布僵局")


class MirroredSceneryIsNotAHeroTests(unittest.TestCase):
    """队员那半边：**还没解锁的格子直接露出布景，不能算成有英雄**。

    合作模式与个人模式在这里不一样：个人模式的未解锁格盖着一块深色板，而合作
    模式里那些格子干脆什么都不画，露出背后的水面与蓝色机关塔。分类器的第一步是
    「纹理够高就是有英雄」，而塔楼的纹理 0.143~0.145 恰好落在真英雄的
    0.129~0.168 里面——**调阈值分不开**，模块说明里早就写着这句。

    实机后果是 `hero_count` 每帧偏大 1：使用者配了「场上英雄数下限 5」，实际
    只召唤到 **4 个**就转去强化了（日志印的是「场上 5/9 格」）。合成那边同样受
    影响——多出来的这一个会让「坐满」提前成立。

    分开它们的是**饱和度**：台座是灰的、英雄顶多把整格拉到 79，而水面与塔楼是
    96 以上。72 个有标注的格子上两组完全不重叠，中间留着 17.6 的空当。
    """

    #: (截图, 未解锁格, 空格, 是否镜像)。其余格位即「有英雄」。
    TRUTH = {
        "用户游戏截图/测试/剑仙技能相关图/剑仙/队员-剑仙1234星都有.png": (
            frozenset({0, 1}),
            frozenset({6, 8}),
        ),
        "用户游戏截图/测试/剑仙技能相关图/剑仙/队员-剑仙124星.png": (
            frozenset({0, 1}),
            frozenset({6, 8}),
        ),
    }

    def test_露出布景的格子判成未解锁(self):
        detector = _detector()
        for path, (locked, empty) in self.TRUTH.items():
            snapshot = detector.detect(Image.open(path), mirrored=True)
            for index, state in enumerate(snapshot.slots):
                expected = (
                    SlotState.LOCKED if index in locked
                    else SlotState.EMPTY if index in empty
                    else SlotState.OCCUPIED
                )
                with self.subTest(path=path[-16:], slot=index):
                    self.assertIs(state, expected)

    def test_英雄数不再多算(self):
        """这一条才是使用者看得见的那个数：8 个英雄就该数出 8 个。"""
        detector = _detector()
        for path in self.TRUTH:
            with self.subTest(path[-16:]):
                snapshot = detector.detect(Image.open(path), mirrored=True)

                self.assertEqual(snapshot.occupied_count, 8)

    def test_顶格解锁但空着时不算英雄也不算未解锁(self):
        """使用者专门补的那张：右侧最顶上那格**已经解锁、但没站人**。

        这一格是这条判据的关键反例——它同样没有英雄，却必须判成「空」而不是
        「未解锁」，否则「已解锁格数」会被低报，而低报正是僵局强制合成的触发条件。
        """
        path = "用户游戏截图/测试/剑仙技能相关图/ScreenShot_2026-08-05_203358_290.png"

        snapshot = _detector().detect(Image.open(path), mirrored=True)

        self.assertIs(snapshot.slots[0], SlotState.EMPTY)
        self.assertEqual(snapshot.occupied_count, 11)
        self.assertEqual(snapshot.unlocked_count, 12)
