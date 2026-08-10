# -*- coding: utf-8 -*-
"""识别异常时把现场帧留档，供事后补模板／查原因。

**这个功能的由来是一次查不下去的排查**：2026-08-10 14:32 日志报「强化面板有 1
张卡认不出」，使用者当场看到那张是「风如刀刃_暴风」，而模板库里**有**这张图，
留一法重放也认得出（0.995~0.999、领先 0.17）。可能的解释还剩好几个（动画中途、
面板位移、被挡住、其实是个没入库的新技能），**而它们全都要看到那一帧才能分辨**。
日志说得出「认不出」，说不出「当时看见的是什么」。

所以这里存的是**整帧**而不是裁好的小图：裁框本身就可能是病因，裁了就再也验不了。

## 节流：每局每类一张

棋盘每帧都识别，不节流的话一局能写几百张。「一局」的边界由调用方在进入战斗时
`new_round()` 给出（与开局体力记账同一个信号）。

## 存盘失败绝不打断主流程

与 `未识别页面`、`战斗邀请素材` 两处一致：留档是附带功能，为它赔掉一局不值得。
"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from wechat_helper.anomaly_archive import AnomalyArchive


def _frame() -> Image.Image:
    return Image.new("RGB", (598, 1116), (10, 10, 10))


class _Clock:
    """时间戳注入，免得用例依赖当前时刻。"""

    def __init__(self) -> None:
        self.value = "20260810_143249"

    def __call__(self) -> str:
        return self.value


class 留档Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name) / "待处理"
        self.clock = _Clock()
        self.archive = AnomalyArchive(root=self.root, timestamp=self.clock)
        self.addCleanup(self._tmp.cleanup)

    def test_按类别分目录存整帧(self):
        path = self.archive.note("技能卡认不出", _frame(), "强化卡片_中")

        self.assertIsNotNone(path)
        self.assertEqual(path.parent, self.root / "技能卡认不出")
        with Image.open(path) as saved:
            self.assertEqual(saved.size, (598, 1116))

    def test_旁边写一份说明(self):
        """光有图不够——查的时候要的正是「哪一格、当时别的认出来的是什么」。"""
        path = self.archive.note("技能卡认不出", _frame(), "强化卡片_中；认得出：大力熊掌_安妮")

        note = path.with_suffix(".txt")
        self.assertTrue(note.exists())
        self.assertIn("强化卡片_中", note.read_text(encoding="utf-8"))

    def test_同一局同一类只存一张(self):
        """棋盘每帧都识别，不节流一局能写几百张。"""
        first = self.archive.note("英雄认不出", _frame(), "格 3")

        second = self.archive.note("英雄认不出", _frame(), "格 5")

        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(len(list((self.root / "英雄认不出").glob("*.png"))), 1)

    def test_不同类各存各的(self):
        """一局最多四张（四类各一张），互相不该挤掉对方。"""
        self.assertIsNotNone(self.archive.note("英雄认不出", _frame(), "格 3"))
        self.assertIsNotNone(self.archive.note("星级认不出", _frame(), "格 3"))

    def test_新的一局可以再存(self):
        self.archive.note("英雄认不出", _frame(), "格 3")

        self.archive.new_round()

        self.assertIsNotNone(self.archive.note("英雄认不出", _frame(), "格 3"))

    def test_同秒撞名加序号不覆盖(self):
        """覆盖掉的那张恰恰可能是唯一一张带着某个新技能的（与邀请素材同一条）。"""
        first = self.archive.note("英雄认不出", _frame(), "格 3")
        self.archive.new_round()

        second = self.archive.note("英雄认不出", _frame(), "格 3")

        self.assertNotEqual(first, second)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_按类各自滚动清理(self):
        """诊断素材不该无限堆盘；上限按**类**算，一类堆满不该挤掉别类。"""
        archive = AnomalyArchive(root=self.root, timestamp=self.clock, max_per_category=2)
        for index in range(4):
            archive.new_round()
            archive.note("英雄认不出", _frame(), f"格 {index}")

        kept = sorted((self.root / "英雄认不出").glob("*.png"))
        self.assertEqual(len(kept), 2)

    def test_说明文件跟着一起清理(self):
        """只删图不删说明的话，目录里会剩一堆没有图的孤儿 txt。"""
        archive = AnomalyArchive(root=self.root, timestamp=self.clock, max_per_category=2)
        for index in range(4):
            archive.new_round()
            archive.note("英雄认不出", _frame(), f"格 {index}")

        self.assertEqual(len(list((self.root / "英雄认不出").glob("*.txt"))), 2)


class 关掉与出错Tests(unittest.TestCase):
    def test_没给目录就整个不留档(self):
        archive = AnomalyArchive(root=None)

        self.assertIsNone(archive.note("英雄认不出", _frame(), "格 3"))

    def test_存盘失败不抛出(self):
        """留档是附带功能，为它赔掉一局不值得（与另两处留档一致）。"""

        class _爆炸的帧:
            def save(self, path):
                raise OSError("磁盘满了")

        with TemporaryDirectory() as tmp:
            archive = AnomalyArchive(root=Path(tmp) / "待处理")

            self.assertIsNone(archive.note("英雄认不出", _爆炸的帧(), "格 3"))

    def test_失败之后还能再试(self):
        """闩只在**真的存下来**时才落——否则一次磁盘抖动就吃掉这一局的名额。"""

        class _第一次爆炸:
            def __init__(self):
                self.calls = 0

            def save(self, path):
                self.calls += 1
                if self.calls == 1:
                    raise OSError("磁盘满了")
                Image.new("RGB", (8, 8)).save(path)

        with TemporaryDirectory() as tmp:
            archive = AnomalyArchive(root=Path(tmp) / "待处理", timestamp=_Clock())
            frame = _第一次爆炸()
            archive.note("英雄认不出", frame, "格 3")

            self.assertIsNotNone(archive.note("英雄认不出", frame, "格 3"))


if __name__ == "__main__":
    unittest.main()
