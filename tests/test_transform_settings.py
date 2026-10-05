# -*- coding: utf-8 -*-
"""变身术的四项设置（使用者 2026-10-04）。

**变身术是账号能力，因人而异**：有的玩家没有，有的每局只能变 1 次；能变的星级也不同
（只能变 1 星及以下 / 2 星及以下 / 3 星及以下 / 4 星以下都能变）。变身是**同星级**随机
换成别的英雄。所以这几项进「用户设置」（不分角色、不进打法方案），与坐骑同类。

挑格规则（使用者拍板）：在「从几星开始变 ≤ 星级 ≤ 最高可变星级、不是主C、星级读得出、
而且比主C现在最高的星级还高」的格子里，挑星级最高的那一格；并列取最靠前的。
「从几星开始变」防的是开局场上全是 1 星时把次数一口气用掉。

**整节可缺 = 启用、每局 2 次、3 星到 3 星**，与加这几项之前逐字相同。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests._live_config import live_user_payload
from wechat_helper.config import ConfigError, TeamMode, load_runtime_config
from wechat_helper.policy.transform_policy import TransformSettings, pick_transform_slot


def _挑(slots, *, 最低=3, 最高=3, 主C="强袭"):
    return pick_transform_slot(slots, 主C, min_star=最低, max_star=最高)


class 挑格Tests(unittest.TestCase):
    def test_默认三星到三星与原来一样(self):
        self.assertEqual(0, _挑([("死亡骑士", 3), ("强袭", 2)]))
        self.assertIsNone(_挑([("死亡骑士", 2), ("妲己", 4), None]))

    def test_能变四星时挑四星(self):
        slots = [("死亡骑士", 3), ("妲己", 4), ("强袭", 2)]
        self.assertEqual(1, _挑(slots, 最低=3, 最高=4))

    def test_超过最高可变星级的不变(self):
        self.assertIsNone(_挑([("妲己", 3)], 最低=1, 最高=2))

    def test_低于从几星开始变的不变(self):
        """开局全是 1 星时不该把次数用掉。"""
        self.assertIsNone(_挑([("妲己", 1), ("死亡骑士", 2)], 最低=3, 最高=4))

    def test_只能变二星的玩家变二星(self):
        self.assertEqual(1, _挑([("强袭", 1), ("妲己", 2)], 最低=2, 最高=2))

    def test_只能变一星的玩家变一星(self):
        self.assertEqual(0, _挑([("妲己", 1)], 最低=1, 最高=1))

    def test_不比主C高的不变(self):
        """主C已经有 3 星，再变一个 3 星就算变成主C也没提升。"""
        self.assertIsNone(_挑([("强袭", 3), ("妲己", 3)], 最低=3, 最高=4))

    def test_主C有三星时还能变四星(self):
        self.assertEqual(1, _挑([("强袭", 3), ("妲己", 4)], 最低=3, 最高=4))

    def test_同星级取最靠前的(self):
        self.assertEqual(1, _挑([("强袭", 1), ("妲己", 3), ("死亡骑士", 3)]))

    def test_星级读不出与没设主C都不变(self):
        self.assertIsNone(_挑([("妲己", None)]))
        self.assertIsNone(_挑([("妲己", 3)], 主C=""))


def _载入(变身术=None, *, 去掉=False):
    payload = live_user_payload()
    payload.pop("变身术", None)
    if 变身术 is not None:
        payload["变身术"] = 变身术
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(user_path=path, preset_root=Path("config/方案"))


_全 = {"启用": True, "每局次数": 1, "最高可变星级": 4, "从几星开始变": 2}


class 配置Tests(unittest.TestCase):
    def test_整节可缺_等于原来的行为(self):
        self.assertEqual(TransformSettings(True, 2, 3, 3), _载入().transform)

    def test_写全了就照写的来(self):
        self.assertEqual(TransformSettings(True, 1, 4, 2), _载入(_全).transform)

    def test_写了就得写全(self):
        for 缺 in _全:
            with self.subTest(缺=缺), self.assertRaises(ConfigError) as 捕获:
                _载入({k: v for k, v in _全.items() if k != 缺})
            self.assertIn("变身术", str(捕获.exception))

    def test_次数只能是0到2(self):
        for 坏 in (-1, 3, True, "2"):
            with self.subTest(坏=坏), self.assertRaises(ConfigError) as 捕获:
                _载入(dict(_全, 每局次数=坏))
            self.assertIn("每局次数", str(捕获.exception))

    def test_星级只能是1到4(self):
        # 另一项取不会触发「从几星高于最高」的值，免得报的是另一条错。
        for 键, 另一项 in (("最高可变星级", {"从几星开始变": 1}), ("从几星开始变", {"最高可变星级": 4})):
            for 坏 in (0, 5):
                with self.subTest(键=键, 坏=坏), self.assertRaises(ConfigError) as 捕获:
                    _载入(dict(_全, **另一项, **{键: 坏}))
                self.assertIn(键, str(捕获.exception))

    def test_从几星不能高于最高可变星级(self):
        with self.assertRaises(ConfigError) as 捕获:
            _载入(dict(_全, 最高可变星级=2, 从几星开始变=3))
        self.assertIn("从几星开始变", str(捕获.exception))


class 引擎次数Tests(unittest.TestCase):
    def _engine(self, 次数):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = RuntimeController()
        controller.start()
        return TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6,
            slot_point=lambda index: (100 + index, 500), transforms_per_battle=次数,
        )

    def _一次(self, engine):
        from wechat_helper.actions import ActionOutcome
        from wechat_helper.team_workflow import HeroDetailSnapshot

        from tests.test_transform import _battle

        pick = engine.step("BATTLE", 0.95, battle=_battle(10))
        if pick is None or pick.action != "点英雄准备变身":
            return False
        engine.notify_result(pick, ActionOutcome.EXECUTED)
        tap = engine.step("HERO_DETAIL", 0.95, hero_detail=HeroDetailSnapshot(button_point=(1, 1)))
        engine.notify_result(tap, ActionOutcome.EXECUTED)
        return True

    def test_每局一次的玩家只变一次(self):
        engine = self._engine(1)
        self.assertEqual([True, False], [self._一次(engine), self._一次(engine)])

    def test_零次就一下都不点(self):
        self.assertFalse(self._一次(self._engine(0)))


if __name__ == "__main__":
    unittest.main()


class 装配接线Tests(unittest.TestCase):
    """设置写进配置了、装配层却没接上——这个项目吃过好几次这种亏（`merge_rules` 写死队长、
    技能表读全局那份……），表现都是「改了配置没反应、日志安静」。所以从真实配置一路
    `AutomationRunner.build()` 下来，看两处有没有接上：挑格用的星级、引擎的次数上限。"""

    def _build(self, 变身术):
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        return AutomationRunner.build(RuntimeController(), runtime_config=_载入(变身术))

    def test_星级设置传到了挑格(self):
        runner = self._build(dict(_全, 最高可变星级=4, 从几星开始变=4))
        runner._merge_rules = type(runner._merge_rules)(main_carry="强袭")
        runner._last_slots = [("妲己", 3), ("死亡骑士", 4)]

        self.assertEqual(1, runner._pick_transform_slot())

    def test_次数设置传到了引擎(self):
        runner = self._build(dict(_全, 每局次数=1))
        self.assertEqual(1, runner._engine._team._transforms_per_battle)

    def test_关掉就两处都不动(self):
        runner = self._build(dict(_全, 启用=False))
        runner._merge_rules = type(runner._merge_rules)(main_carry="强袭")
        runner._last_slots = [("妲己", 3)]

        self.assertIsNone(runner._pick_transform_slot())
        self.assertEqual(0, runner._engine._team._transforms_per_battle)


try:  # pragma: no cover - 装没装 Qt 是环境差异
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 基本页Tests(unittest.TestCase):
    """「基本」页的变身术一组。**每个控件都要接信号**（解灰和接线是两件事），
    **拨一项也要把整节四项补齐**（写了就得写全，否则保存被试解析挡下）。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 变身术=None):
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_basic import BasicPage

        payload = live_user_payload()
        payload.pop("变身术", None)
        if 变身术 is not None:
            payload["变身术"] = 变身术
        tmp = Path(tempfile.mkdtemp())
        path = tmp / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.doc = load_document(path)
        页 = BasicPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没有这一节时显示默认值_且不往配置里写东西(self):
        页 = self._页()
        self.assertEqual((True, 2, 3, 3), 页.transform_values())
        self.assertNotIn("变身术", self.doc.data)

    def test_读出配置里的值(self):
        self.assertEqual((True, 1, 4, 2), self._页(_全).transform_values())

    def test_拨一项就把整节四项写全(self):
        页 = self._页()
        页.set_transform_per_battle(1)
        self.assertEqual(
            {"启用": True, "每局次数": 1, "最高可变星级": 3, "从几星开始变": 3},
            self.doc.data["变身术"],
        )

    def test_每个控件改了都算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页.set_transform_enabled(False)
        页.set_transform_per_battle(1)
        页.set_transform_max_star(4)
        页.set_transform_min_star(2)
        self.assertEqual(4, len(收到))
        self.assertEqual(
            {"启用": False, "每局次数": 1, "最高可变星级": 4, "从几星开始变": 2},
            self.doc.data["变身术"],
        )

    def test_从几星高于最高时红字提示(self):
        页 = self._页()
        页.set_transform_max_star(2)
        页.set_transform_min_star(3)
        self.assertIn("从几星开始变", 页.transform_error_text())

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        页.set_transform_max_star(4)
        save_document(self.doc)


class 自检报告Tests(unittest.TestCase):
    """打包版 `--check` 要看得出这个号的变身术怎么配的——配错了的表现只是「怎么不变身」，
    日志上没有任何线索。"""

    def test_描述写清四项(self):
        from wechat_helper.app import describe_transform

        self.assertEqual(
            "变身术：开，每局 1 次，2~4 星（只挑比主C最高星级还高的那一格；同星级按合成优先级从后往前变）",
            describe_transform(TransformSettings(True, 1, 4, 2)),
        )

    def test_关掉与零次都说不用(self):
        from wechat_helper.app import describe_transform

        self.assertEqual("变身术：不用", describe_transform(TransformSettings(False, 2, 3, 3)))
        self.assertEqual("变身术：不用", describe_transform(TransformSettings(True, 0, 3, 3)))

    def test_报告里放进了变身术(self):
        from wechat_helper.app import preflight_check

        self.assertIn("transform", preflight_check())


class 按合成优先级挑Tests(unittest.TestCase):
    """使用者 2026-10-05：同样能变的格子里，**合成优先级排得越靠后越先变**——排得靠前的
    （如天使，辅助）除了主C之外最该保留。先比星级，星级相同再看优先级。"""

    优先级 = ("河掌柜", "天使", "孙悟空", "暴风", "死亡骑士", "妲己", "强袭")

    def _挑(self, slots, **kw):
        return pick_transform_slot(slots, "强袭", min_star=3, max_star=4, priority=self.优先级, **kw)

    def test_同星级先变排在后面的(self):
        self.assertEqual(1, self._挑([("天使", 4), ("死亡骑士", 4)]))
        self.assertEqual(0, self._挑([("死亡骑士", 4), ("天使", 4)]))

    def test_不在优先级里的最先变(self):
        self.assertEqual(1, self._挑([("妲己", 3), ("美人鱼", 3)]))

    def test_星级更高的仍然先变(self):
        self.assertEqual(0, self._挑([("天使", 4), ("死亡骑士", 3)]))

    def test_没给优先级时与原来一样取最靠前的(self):
        self.assertEqual(0, pick_transform_slot([("天使", 3), ("死亡骑士", 3)], "强袭"))

    def test_装配层把合成优先级传进来了(self):
        """接线：runner 挑格时用的是当前方案的合成优先级，不是空的。"""
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        runner = AutomationRunner.build(RuntimeController(), runtime_config=_载入(dict(_全, 最高可变星级=4, 从几星开始变=3)))
        runner._merge_rules = type(runner._merge_rules)(main_carry="强袭", merge_priority=self.优先级)
        runner._last_slots = [("天使", 4), ("死亡骑士", 4)]
        self.assertEqual(1, runner._pick_transform_slot())
