# -*- coding: utf-8 -*-
"""雇佣弹框「白银罗盘优先」：先选白银，白银是 0 再选黄金，再点一键雇佣。

默认关＝游戏默认的从高到低，行为与从前逐字相同。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

from tests.test_daily_workflow import _engine, _run
from wechat_helper.actions import ActionOutcome
from wechat_helper.daily_workflow import (
    ACTION_CONFIRM_HIRE,
    ACTION_PICK_GOLD,
    ACTION_PICK_SILVER,
)
from wechat_helper.mine_detector import MineHireDialogReader
from wechat_helper.policy.mine_policy import MineSnapshot

_矿 = Path(__file__).resolve().parents[1] / "用户游戏截图" / "矿鼠之家"


def _读(silver_empty, gold_empty) -> MineSnapshot:
    return MineSnapshot(button=None, silver_empty=silver_empty, gold_empty=gold_empty)


class 弹框顺序Tests(unittest.TestCase):
    def test_默认关时直接确认(self):
        intent = _engine().step("MINE_HIRE_DIALOG", 0.95, mine=_读(False, False))
        self.assertEqual(ACTION_CONFIRM_HIRE, intent.action)

    def test_白银有就先选白银再确认(self):
        e = _engine(silver_first=True)
        第一 = _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False))
        第二 = _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False))
        self.assertEqual((ACTION_PICK_SILVER, ACTION_CONFIRM_HIRE), (第一.action, 第二.action))

    def test_白银是零就选黄金(self):
        e = _engine(silver_first=True)
        self.assertEqual(
            ACTION_PICK_GOLD, _run(e, "MINE_HIRE_DIALOG", mine=_读(True, False)).action
        )

    def test_两样都是零就照默认确认(self):
        e = _engine(silver_first=True)
        self.assertEqual(
            ACTION_CONFIRM_HIRE, _run(e, "MINE_HIRE_DIALOG", mine=_读(True, True)).action
        )

    def test_读不出就照默认确认(self):
        e = _engine(silver_first=True)
        self.assertEqual(
            ACTION_CONFIRM_HIRE, _run(e, "MINE_HIRE_DIALOG", mine=_读(None, None)).action
        )
        self.assertEqual(
            ACTION_CONFIRM_HIRE, _run(e, "MINE_HIRE_DIALOG", mine=None).action
        )

    def test_下一次开弹框又会重新选(self):
        e = _engine(silver_first=True)
        for _ in range(2):
            self.assertEqual(
                ACTION_PICK_SILVER, _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False)).action
            )
            _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False))


class 读数量Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = MineHireDialogReader()

    def _帧(self, 名):
        return Image.open(_矿 / 名).convert("RGB")

    def test_彩虹是零_黄金七_白银多位数(self):
        帧 = self._帧("一键雇佣，有黄金罗盘没有彩虹探测仪.png")
        self.assertIs(False, self.reader._is_zero(帧, "白银"))
        self.assertIs(False, self.reader._is_zero(帧, "黄金"))
        self.assertIs(True, self.reader._is_zero(帧, "彩虹"))

    def test_另一张全有数量的都不是零(self):
        r = self.reader.read(self._帧("一键雇佣，有彩虹探测仪.png"))
        self.assertEqual((False, False), (r.silver_empty, r.gold_empty))


class 配置Tests(unittest.TestCase):
    def test_落点登记在regions里且在弹框两块卡上(self):
        j = json.loads((Path(__file__).resolve().parents[1] / "config" / "regions.json").read_text(encoding="utf-8"))
        for 名 in ("雇佣选白银罗盘", "雇佣选黄金罗盘"):
            x, y, w, h = j[名]
            self.assertTrue(0.2 < x + w / 2 < 0.55 and 0.42 < y + h / 2 < 0.5)


if __name__ == "__main__":
    unittest.main()
