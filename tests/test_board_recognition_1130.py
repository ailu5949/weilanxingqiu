# -*- coding: utf-8 -*-
"""11 月 30 日实机：右侧两只 2 星死亡骑士一直不合。

三层原因，分别钉住：
1. 蓝色死骑整格被当成「未解锁」，根本不参与合成。解锁过的格子不会再锁上。
2. 第二张图整盘对齐算成横向 -8 像素：本侧几个低分锚点恰好一起偏了，而另一侧的高分
   锚点是对的。偏移错了，整盘星级都读不出。
3. 绿圈姿态的星级分 0.54~0.59，差一点过不了 0.60。

星级取材：第一张图的格 3（1 星）、6、8（2 星），第二张图的格 5（2 星）。
**留出验证只有第二张图的格 8（2 星）**：只靠第一张图的取材时它读出 0.642。同图格 5
当时 0.578、格 4（1 星）0.56，差一点过不了 0.60——格 5 补进了取材（于是它是自比），
**格 4 这个姿态的 1 星仍然读不出**，没有靠放宽门槛去凑。格位从 0 起，右侧棋盘。
"""
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import BoardDetector, BoardSnapshot, SlotState
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.runner import AutomationRunner
from wechat_helper.star_detector import StarDetector, _to_gray

_DIR = Path("用户游戏截图/识别补充1130")
SOURCE = _DIR / "ScreenShot_2026-11-30_143458_188.png"
HOLDOUT = _DIR / "ScreenShot_2026-11-30_143130_629.png"

L, E, O = SlotState.LOCKED, SlotState.EMPTY, SlotState.OCCUPIED


def _frame(path):
    with Image.open(path) as source:
        return source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)


class _Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.star = StarDetector.build()
        cls.hero = HeroDetector.build()
        cls.board = BoardDetector.build()

    def _runner(self, confirmed=()):
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._board_detector = self.board
        runner._hero_detector = self.hero
        runner._star_detector = self.star
        runner._slot_identities = {}
        runner._joint_observations = {}
        runner._confirmed_unlocked = set(confirmed)
        runner._empty_streak = {}
        runner._known_streak = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        return runner

    def _read(self, path, confirmed):
        frame = _frame(path)
        runner = self._runner(confirmed)
        board = runner._keep_unlocked(
            frame, self.board.detect(frame, mirrored=True), mirrored=True)
        return board, runner._board_slots(frame, board, mirrored=True)


class 对齐Tests(_Shared):
    def test_本侧低分锚点一起偏掉时用对侧高分锚点(self):
        for path in (SOURCE, HOLDOUT):
            with self.subTest(path=path.name):
                dx, dy = self.star.estimate_offset(_to_gray(_frame(path)), mirrored=True)
                self.assertLessEqual(abs(dx), 2)
                self.assertLessEqual(abs(dy), 3)


class 死骑Tests(_Shared):
    def test_取材图两只二星进入合成(self):
        board, slots = self._read(SOURCE, confirmed={3, 6, 8})
        for index in (3, 6, 8):
            self.assertIs(O, board.slots[index])
        self.assertEqual(("死亡骑士", 2), slots[6])
        self.assertEqual(("死亡骑士", 2), slots[8])
        self.assertEqual(("死亡骑士", 1), slots[3])
        decision = decide_merge(
            slots, MergeRules(heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
                              merge_priority=("死亡骑士",)),
            heroes_on_board=7, unlocked_slots=8)
        self.assertEqual((6, 8), tuple(sorted(decision.pair)))

    def test_第二张图两只二星进入合成(self):
        board, slots = self._read(HOLDOUT, confirmed={4, 5, 8})
        self.assertEqual(("死亡骑士", 2), slots[5])
        self.assertEqual(("死亡骑士", 2), slots[8])  # 格 8 没参与取材
        decision = decide_merge(
            slots, MergeRules(heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
                              merge_priority=("死亡骑士",)),
            heroes_on_board=8, unlocked_slots=9)
        self.assertEqual((5, 8), tuple(sorted(decision.pair)))

    def test_没解锁过的水面照旧是未解锁(self):
        board, _slots = self._read(SOURCE, confirmed={3, 6, 8})
        for index in (0, 1, 2, 11):
            self.assertIs(L, board.slots[index])


#: 同一天 15:10 的第三帧：两只 1 星死骑（格 5、8）没合。格 8 原本就读得出（0.61，
#: **没参与取材**）；格 5 被判成未解锁，按解锁记忆算占用后星级也只有 0.592。
#: 格 5 补进了取材，它的读数是自比。
THIRD = _DIR / "ScreenShot_2026-11-30_151046_079.png"


class 两只一星Tests(_Shared):
    def test_两只一星进入合成(self):
        board, slots = self._read(THIRD, confirmed={5, 6, 8})
        self.assertIs(O, board.slots[5])
        self.assertEqual(("死亡骑士", 1), slots[5])
        self.assertEqual(("死亡骑士", 1), slots[8])
        decision = decide_merge(
            slots, MergeRules(heroes={"死亡骑士": HeroMergeRule(min_keep=0)},
                              merge_priority=("死亡骑士",)),
            heroes_on_board=8, unlocked_slots=8)
        self.assertEqual((5, 8), tuple(sorted(decision.pair)))


#: 同一天 17:45：右侧两只 1 星洛基（格 4、5）不合，星级分 0.51／0.55。1 星洛基待机时
#: 换姿态，右侧只有两种姿态的取材。补的是当天两张实机留档（17:28 格 8、17:41 格 10）。
#: **使用者这张截图和 17:34 那张都没参与取材。** 另有两种姿态（17:41 格 3、17:44 格 4，
#: 0.51／0.55）仍读不出，没有放宽门槛。
LOKI_SHOT = _DIR / "ScreenShot_2026-11-30_174522_922.png"
LOKI_HOLDOUT = _DIR / "20261130_173443_星级认不出.png"


class 两只一星洛基Tests(_Shared):
    def test_使用者截图里的两只进入合成(self):
        board, slots = self._read(LOKI_SHOT, confirmed={4, 5, 6, 7, 8, 9, 10, 11})
        self.assertEqual(("洛基", 1), slots[4])
        self.assertEqual(("洛基", 1), slots[5])
        # 雷神按「最少保留」与「棋盘未满不合成」留着，该合的只剩洛基
        decision = decide_merge(
            slots,
            MergeRules(heroes={"雷神": HeroMergeRule(min_keep=5, merge_only_when_full=True)},
                       main_carry="雷神"),
            heroes_on_board=8, unlocked_slots=9)
        self.assertEqual((4, 5), tuple(sorted(decision.pair)))

    def test_没参与取材的另一帧也读得出(self):
        _, slots = self._read(LOKI_HOLDOUT, confirmed=())
        self.assertEqual(("洛基", 1), slots[5])
        self.assertEqual(("洛基", 1), slots[7])


class 解锁记忆Tests(_Shared):
    def _board(self, index, state):
        slots = [L] * 12
        slots[index] = state
        return BoardSnapshot(slots=tuple(slots))

    def test_连续三帧空台座之后再读成未解锁就是被挡住了(self):
        runner = self._runner()
        frame = _frame(SOURCE)  # 格 6 上站着死骑，整格偏蓝
        for _ in range(3):
            runner._keep_unlocked(frame, self._board(6, E), mirrored=True)

        board = runner._keep_unlocked(frame, self._board(6, L), mirrored=True)

        self.assertIs(O, board.slots[6])

    def test_只读到两帧不算数(self):
        runner = self._runner()
        frame = _frame(SOURCE)
        for _ in range(2):
            runner._keep_unlocked(frame, self._board(6, E), mirrored=True)

        board = runner._keep_unlocked(frame, self._board(6, L), mirrored=True)

        self.assertIs(L, board.slots[6])

    def test_解锁过而画面上什么都没有算空格(self):
        runner = self._runner(confirmed={2})
        board = runner._keep_unlocked(_frame(SOURCE), self._board(2, L), mirrored=True)
        self.assertIs(E, board.slots[2])

    def test_认出过英雄的格也算解锁过(self):
        runner = self._runner()
        for _ in range(3):
            runner._confirm_known_slots(
                self._board(6, O), [None] * 6 + [("死亡骑士", 2)] + [None] * 5)
        self.assertIn(6, runner._confirmed_unlocked)

    def test_一局结束清掉(self):
        from tests.test_runner import _config
        from wechat_helper.runtime import RuntimeController

        runner = AutomationRunner.build(RuntimeController(), runtime_config=_config(dry_run=True))
        runner._confirmed_unlocked.add(6)
        runner._forget_slot_identities()
        self.assertEqual(set(), runner._confirmed_unlocked)


if __name__ == "__main__":
    unittest.main()
