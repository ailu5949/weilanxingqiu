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

#: 点完一键雇佣后的等待（实机 3 秒）在这份测试里关掉，专测它的用例自己拨回去。
from wechat_helper import daily_workflow as _dw  # noqa: E402

_dw.HIRE_CONFIRM_SETTLE_SECONDS = 0.0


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
            ACTION_CONFIRM_HIRE,
            _run(_engine(silver_first=True), "MINE_HIRE_DIALOG", mine=None).action,
        )

    def test_下一轮开弹框又会重新选白银(self):
        """同一轮里点过一键雇佣又看见弹框＝那一档没雇上（见下面那组）；新一轮重新从白银试。"""
        e = _engine(silver_first=True)
        for _ in range(2):
            self.assertEqual(
                ACTION_PICK_SILVER, _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False)).action
            )
            _run(e, "MINE_HIRE_DIALOG", mine=_读(False, False))
            e.reset_round()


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


class 白银用完不许卡死Tests(unittest.TestCase):
    """客户 2026-10-13：开了「白银罗盘优先」、白银用完之后页面卡死。

    原先雇佣弹框这一支**没有点击上限、也不看「点过一键雇佣了没有」**：点了没关掉
    （或者弹出「获取途径」、点返回又落回弹框上），下一帧照样「选白银 → 一键雇佣」，
    永远循环。使用者要求：认不出、雇不上时**换一套试，或者直接按默认开挖**，
    再不行就关掉弹框走人——不卡死、不暂停。
    """

    def _开弹框(self, e, mine):
        return _run(e, "MINE_HIRE_DIALOG", mine=mine)

    def test_白银那条不通就改选黄金(self):
        e = _engine(silver_first=True)
        self.assertEqual(ACTION_PICK_SILVER, self._开弹框(e, _读(False, False)).action)
        self.assertEqual(ACTION_CONFIRM_HIRE, self._开弹框(e, _读(False, False)).action)
        # 点过一键雇佣，弹框还在：白银这条路不通。
        self.assertEqual(ACTION_PICK_GOLD, self._开弹框(e, _读(False, False)).action)
        self.assertEqual(ACTION_CONFIRM_HIRE, self._开弹框(e, _读(False, False)).action)

    def test_黄金也不通就按默认直接雇(self):
        e = _engine(silver_first=True)
        动作 = [self._开弹框(e, _读(False, False)).action for _ in range(5)]
        self.assertEqual(
            [ACTION_PICK_SILVER, ACTION_CONFIRM_HIRE, ACTION_PICK_GOLD, ACTION_CONFIRM_HIRE,
             ACTION_CONFIRM_HIRE],
            动作,
        )

    def test_默认也不通就关弹框_不暂停(self):
        from wechat_helper.daily_workflow import ACTION_CLOSE_HIRE_DIALOG
        from wechat_helper.runtime import RuntimeState

        e = _engine(silver_first=True)
        动作 = [self._开弹框(e, _读(False, False)).action for _ in range(20)]
        self.assertIn(ACTION_CLOSE_HIRE_DIALOG, 动作)
        self.assertLessEqual(动作.index(ACTION_CLOSE_HIRE_DIALOG), 6)
        self.assertIs(RuntimeState.RUNNING, e._controller.state)

    def test_没开白银优先时同样有个头(self):
        from wechat_helper.daily_workflow import ACTION_CLOSE_HIRE_DIALOG

        e = _engine()
        动作 = [self._开弹框(e, _读(False, False)).action for _ in range(20)]
        self.assertIn(ACTION_CLOSE_HIRE_DIALOG, 动作)

    def test_选白银之后弹获取途径_只说明白银用完_不算一个罗盘都没有(self):
        e = _engine(silver_first=True)
        self._开弹框(e, _读(False, False))      # 选白银
        self._开弹框(e, _读(False, False))      # 一键雇佣
        _run(e, "MINE_NO_COMPASS")               # 白银其实是 0
        self.assertFalse(e.no_compass)
        # 回到弹框（或矿区主页再点开）时改选黄金。
        self.assertEqual(ACTION_PICK_GOLD, self._开弹框(e, _读(False, False)).action)

    def test_按默认雇也弹获取途径_才是真的没有罗盘(self):
        from wechat_helper.daily_workflow import ACTION_CLOSE_HIRE_DIALOG

        e = _engine()
        self._开弹框(e, _读(None, None))        # 默认档一键雇佣
        _run(e, "MINE_NO_COMPASS")
        self.assertTrue(e.no_compass)
        self.assertEqual(ACTION_CLOSE_HIRE_DIALOG, self._开弹框(e, _读(None, None)).action)

    def test_白银获取途径之后回到矿区主页要接着雇(self):
        """获取途径框点返回之后落在矿区主页：不能当成「雇过了」直接走，要换黄金再开弹框。"""
        from tests.test_daily_workflow import _snapshot
        from wechat_helper.daily_workflow import ACTION_OPEN_HIRE
        from wechat_helper.policy.mine_policy import MineAction

        e = _engine(silver_first=True)
        self._开弹框(e, _读(False, False))
        self._开弹框(e, _读(False, False))
        _run(e, "MINE_NO_COMPASS")
        intent = _run(e, "MINE_HOME", mine=_snapshot(MineAction.HIRE))
        self.assertEqual(ACTION_OPEN_HIRE, intent.action)

    def test_关掉弹框之后矿区主页不再点开雇佣(self):
        from tests.test_daily_workflow import _snapshot
        from wechat_helper.daily_workflow import ACTION_OPEN_HIRE
        from wechat_helper.policy.mine_policy import MineAction

        e = _engine(silver_first=True)
        for _ in range(20):
            self._开弹框(e, _读(False, False))
        intent = _run(e, "MINE_HOME", mine=_snapshot(MineAction.HIRE))
        self.assertNotEqual(ACTION_OPEN_HIRE, intent.action)

    def test_点完一键雇佣先等弹框淡出_不马上换档(self):
        """弹框淡出时还会被认出一两帧；马上判失败的话会改选黄金再雇一次，白花黄金。"""
        from unittest import mock

        时钟 = [100.0]
        e = _engine(silver_first=True)
        e._clock = lambda: 时钟[0]
        with mock.patch.object(_dw, "HIRE_CONFIRM_SETTLE_SECONDS", 3.0):
            self._开弹框(e, _读(False, False))
            self._开弹框(e, _读(False, False))
            时钟[0] += 1.0
            self.assertIsNone(e.step("MINE_HIRE_DIALOG", 0.95, mine=_读(False, False)))
            时钟[0] += 3.0
            self.assertEqual(ACTION_PICK_GOLD, self._开弹框(e, _读(False, False)).action)

    def test_红叉登记在弹框右上角(self):
        j = json.loads((Path(__file__).resolve().parents[1] / "config" / "regions.json").read_text(encoding="utf-8"))
        x, y, w, h = j["雇佣弹框红叉"]
        self.assertTrue(0.865 <= x + w / 2 <= 0.945 and 0.296 <= y + h / 2 <= 0.341)


if __name__ == "__main__":
    unittest.main()


class 新版弹框与六八九Tests(unittest.TestCase):
    """2026-10-09 新版弹框（按钮写「雇佣」）；那几张里有 396、398、39，含 6、8、9、3。"""

    _目录 = _矿 / "雇佣弹框_新版"

    @classmethod
    def setUpClass(cls):
        cls.reader = MineHireDialogReader()

    def test_彩虹是零_白银黄金都不是零(self):
        for 名 in ("雇佣弹框_选中黄金_396_39_0.png", "雇佣弹框_选中白银_398_39_0.png"):
            帧 = Image.open(self._目录 / 名).convert("RGB")
            with self.subTest(名):
                self.assertEqual(
                    (False, False, True),
                    tuple(self.reader._is_zero(帧, n) for n in ("白银", "黄金", "彩虹")),
                )

    def test_单个九八六三七都不会被当成零(self):
        """逐个字形抠出来拿去比：只看形状重合 9 能拿到 0.87，靠中间有没有一笔才分得开。"""
        import numpy as np

        from wechat_helper.mine_detector import _count_mask

        for 名 in ("雇佣弹框_选中黄金_396_39_0.png", "雇佣弹框_选中白银_398_39_0.png"):
            帧 = Image.open(self._目录 / 名).convert("RGB")
            for 牌 in ("白银", "黄金"):
                掩 = _count_mask(帧, 牌)
                列 = 掩.any(axis=0)
                段, 起 = [], None
                for i, v in enumerate(列):
                    if v and 起 is None:
                        起 = i
                    if not v and 起 is not None:
                        段.append((起, i))
                        起 = None
                if 起 is not None:
                    段.append((起, len(列)))
                for a, b in 段:
                    字 = 掩[:, a:b]
                    ys = np.nonzero(字.any(axis=1))[0]
                    字 = 字[ys.min():ys.max() + 1]
                    h, w = 字.shape
                    中 = 字[int(h * 0.35):int(h * 0.65) + 1, int(w * 0.3):int(w * 0.7) + 1]
                    with self.subTest(名=名, 牌=牌, 宽=w):
                        self.assertGreater(int(中.sum()), 0)
