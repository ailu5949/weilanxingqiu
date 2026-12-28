# -*- coding: utf-8 -*-
"""青蛇在合作棋盘上的身份与星级（2026-12-28），附带右侧白蛇。

实机：当队员时青蛇一只都认不出（还被读成哪吒），两只 1 星青蛇摆着不合，棋盘卡死。
格位与星级是把格框画在放大图上逐格数出来的（格位从 0 起，「右」= 队员自己那一侧）。
取材帧见 `_取材帧`；其余帧一张都没参与取材，是留出验证。**3 星只有一格、且是取材格。**
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

_ROOT = Path(__file__).resolve().parents[1]
_DIR = _ROOT / "用户游戏截图" / "青蛇合作"

_取材帧 = ("20261228_044333", "20261228_052326", "20261228_043517", "20261228_041203")
_留出帧 = (
    "20261228_043103", "20261228_050109", "20261228_051213",
    "20261228_131127", "20261228_131522",
)

#: (帧, 是否右侧) → {格位: 星级}
青蛇格 = {
    ("20261228_041203", False): {5: 1, 9: 1, 10: 1},
    ("20261228_041203", True): {4: 1, 6: 1},
    ("20261228_043103", False): {6: 1, 10: 1},
    ("20261228_043103", True): {7: 1},
    ("20261228_043517", False): {4: 1, 6: 1},
    ("20261228_043517", True): {5: 2},
    ("20261228_044333", True): {4: 1, 6: 1, 7: 3, 9: 1},
    ("20261228_050109", True): {9: 1},
    ("20261228_051213", False): {4: 1},
    ("20261228_051213", True): {5: 1, 10: 1},
    ("20261228_052326", False): {4: 2, 6: 1, 8: 1},
    ("20261228_052326", True): {4: 1, 8: 2},
    ("20261228_131127", True): {9: 2},
    ("20261228_131522", True): {7: 2, 9: 1, 10: 1},
}

白蛇格 = {
    ("20261228_041203", False): {7: 1},
    ("20261228_041203", True): {8: 2},
    ("20261228_043103", False): {4: 1, 7: 1, 8: 1},
    ("20261228_043103", True): {4: 1, 5: 1, 8: 1},
    ("20261228_043517", False): {5: 1, 8: 1},
    ("20261228_043517", True): {10: 1},
    ("20261228_044333", False): {3: 1, 4: 3, 6: 1, 8: 3, 9: 2, 10: 2},
    ("20261228_044333", True): {5: 1, 8: 2, 10: 2},
    ("20261228_050109", True): {6: 1},
    ("20261228_051213", False): {7: 1},
    ("20261228_051213", True): {2: 1, 7: 1, 9: 1},
    ("20261228_052326", False): {5: 2, 7: 1, 9: 1, 11: 1},
    ("20261228_052326", True): {6: 1, 9: 1},
    ("20261228_131127", False): {4: 2, 8: 1, 10: 1},
    ("20261228_131127", True): {8: 1, 10: 1},
    ("20261228_131522", False): {5: 1, 7: 1, 9: 1},
    ("20261228_131522", True): {4: 1, 5: 1},
}

#: 已知认不出（不是认错）的白蛇格。
_认不出 = {("20261228_043103", False, 7), ("20261228_131127", False, 8)}


def 读棋盘() -> dict:
    """(帧, 右) → (格子状态, 每格身份, 每格星级)，走与运行时相同的识别链。"""
    from wechat_helper.board_detector import BoardDetector, recover_occupied_slots
    from wechat_helper.hero_detector import HeroDetector
    from wechat_helper.star_detector import StarDetector

    board_detector, hero, stars = BoardDetector.build(), HeroDetector.build(), StarDetector.build()
    结果 = {}
    for 名 in _取材帧 + _留出帧:
        frame = Image.open(_DIR / f"{名}.png").convert("RGB").resize((598, 1116), Image.LANCZOS)
        for 右 in (False, True):
            board = board_detector.detect(frame, mirrored=右)
            board = recover_occupied_slots(frame, board, stars, mirrored=右)
            ids = hero.identify_board(frame, board, mirrored=右)
            星 = stars.detect_board(frame, board, ids, mirrored=右)
            身份 = []
            for 格, ident in enumerate(ids):
                name = ident and ident.hero
                if name is None:
                    joint = stars.identify(frame, 格, mirrored=右)
                    if joint is not None and 星[格] is not None:
                        name = joint.hero
                身份.append(name)
            结果[(名, 右)] = (board, 身份, [s and s.star for s in 星])
    return 结果


class 棋盘Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.棋盘 = 读棋盘()

    def _逐格(self, 表, 帧=None):
        for (名, 右), 格子 in 表.items():
            if 帧 is None or 名 in 帧:
                for 格, 星 in 格子.items():
                    yield 名, 右, 格, 星

    def test_青蛇都认成青蛇(self):
        for 名, 右, 格, _ in self._逐格(青蛇格):
            with self.subTest(帧=名, 右=右, 格=格):
                self.assertEqual(self.棋盘[(名, 右)][1][格], "青蛇")

    def test_白蛇都认成白蛇(self):
        for 名, 右, 格, _ in self._逐格(白蛇格):
            with self.subTest(帧=名, 右=右, 格=格):
                if (名, 右, 格) in _认不出:
                    self.assertIn(self.棋盘[(名, 右)][1][格], (None, "白蛇"))
                else:
                    self.assertEqual(self.棋盘[(名, 右)][1][格], "白蛇")

    def test_青蛇与白蛇的星级绝不读错(self):
        for 表 in (青蛇格, 白蛇格):
            for 名, 右, 格, 星 in self._逐格(表):
                with self.subTest(帧=名, 右=右, 格=格):
                    self.assertIn(self.棋盘[(名, 右)][2][格], (None, 星))

    def test_留出帧的青蛇星级读得出(self):
        for 名, 右, 格, 星 in self._逐格(青蛇格, _留出帧):
            with self.subTest(帧=名, 右=右, 格=格):
                self.assertEqual(self.棋盘[(名, 右)][2][格], 星)

    def test_右侧留出帧的白蛇不再读成哪吒(self):
        for 名, 右, 格, 星 in self._逐格(白蛇格, _留出帧):
            if 右:
                with self.subTest(帧=名, 格=格):
                    self.assertEqual(self.棋盘[(名, 右)][1][格], "白蛇")
                    self.assertEqual(self.棋盘[(名, 右)][2][格], 星)

    def test_别的格子不会被认成青蛇(self):
        for (名, 右), (_, 身份, _星) in self.棋盘.items():
            for 格, name in enumerate(身份):
                if 格 not in 青蛇格.get((名, 右), {}):
                    with self.subTest(帧=名, 右=右, 格=格):
                        self.assertNotEqual(name, "青蛇")


if __name__ == "__main__":
    unittest.main()
