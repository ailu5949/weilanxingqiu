# -*- coding: utf-8 -*-
"""「杂项任务」一节的解析与校验。

**整节可缺 = 整块关掉**：使用者手上已有若干份配置文件，设成必填会让程序升级后
直接起不来（与「坐骑技能波次可以整节缺」同一条）。但写了这一节就得写全。

**`active` 必须看全两层开关**：外层开着、图腾洗炼关着 = 这条流水线没事可做，
此时按「杂项没开」算，合作模式照跑。只看外层的话，「开了杂项、关了洗炼」会静静地
既不洗炼也不打副本，而日志一切正常——`_daily_enabled` 那次「只看自动采矿」的翻版。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import (
    ConfigError,
    MiscTaskSettings,
    _parse_misc_tasks,
)


def _节(**kwargs) -> dict:
    base = {
        "启用": True,
        "图腾洗炼": {
            "启用": True,
            "洗炼位置": ["项链", "戒指"],
            "洗炼目标": ["银币装"],
            "目标判定": "任一满足",
        },
    }
    base.update(kwargs)
    return base


# 图腾洗炼已停用（`config.TOTEM_REFORGE_RETIRED`，2026-10-03）。这一组测的是
# **洗炼机制本身**——它没删、哪天要恢复只翻那个常量——所以整个模块临时拨回 False。
# 「停用后一律按关」由 `tests/test_reforge_retired.py` 钉着。
_停用补丁 = []


def setUpModule() -> None:
    from unittest import mock

    for 目标 in ("wechat_helper.config.TOTEM_REFORGE_RETIRED",):
        补丁 = mock.patch(目标, False)
        补丁.start()
        _停用补丁.append(补丁)


def tearDownModule() -> None:
    while _停用补丁:
        _停用补丁.pop().stop()


class 整节可缺Tests(unittest.TestCase):
    def test_缺了整节等于关掉(self):
        settings = _parse_misc_tasks(None)
        self.assertEqual(settings, MiscTaskSettings())
        self.assertFalse(settings.active)

    def test_不是对象就报错(self):
        with self.assertRaises(ConfigError):
            _parse_misc_tasks("开")


class 两层开关Tests(unittest.TestCase):
    def test_两层都开才算在跑(self):
        self.assertTrue(_parse_misc_tasks(_节()).active)

    def test_外层开着但图腾洗炼关着按没开算(self):
        节 = _节()
        节["图腾洗炼"]["启用"] = False
        settings = _parse_misc_tasks(节)
        self.assertTrue(settings.enabled)
        self.assertFalse(settings.active)

    def test_外层关着时不校验里面(self):
        # 关着的那一节允许是半吊子：人把开关关掉之后不该被里面的旧内容拦住。
        节 = {"启用": False, "图腾洗炼": {"启用": True, "洗炼位置": [], "洗炼目标": [],
                                        "目标判定": "任一满足"}}
        self.assertFalse(_parse_misc_tasks(节).active)


class 校验Tests(unittest.TestCase):
    def test_启用时位置不能为空(self):
        节 = _节()
        节["图腾洗炼"]["洗炼位置"] = []
        with self.assertRaises(ConfigError) as ctx:
            _parse_misc_tasks(节)
        self.assertIn("洗炼位置", str(ctx.exception))

    def test_启用时目标不能为空(self):
        节 = _节()
        节["图腾洗炼"]["洗炼目标"] = []
        with self.assertRaises(ConfigError) as ctx:
            _parse_misc_tasks(节)
        self.assertIn("洗炼目标", str(ctx.exception))

    def test_三项都必填(self):
        for 缺 in ("洗炼位置", "洗炼目标", "目标判定"):
            with self.subTest(缺=缺):
                节 = _节()
                del 节["图腾洗炼"][缺]
                with self.assertRaises(ConfigError) as ctx:
                    _parse_misc_tasks(节)
                self.assertIn(缺, str(ctx.exception))

    def test_位置名写错当场报错(self):
        节 = _节()
        节["图腾洗炼"]["洗炼位置"] = ["项链", "护腕"]
        with self.assertRaises(ConfigError) as ctx:
            _parse_misc_tasks(节)
        self.assertIn("护腕", str(ctx.exception))

    def test_目标名写错当场报错(self):
        节 = _节()
        节["图腾洗炼"]["洗炼目标"] = ["金币装"]
        with self.assertRaises(ConfigError) as ctx:
            _parse_misc_tasks(节)
        self.assertIn("金币装", str(ctx.exception))

    def test_重复的位置报错(self):
        # 与技能优先级里重复条目当场报错同一条：跳过一条等于让它悄悄失效。
        节 = _节()
        节["图腾洗炼"]["洗炼位置"] = ["项链", "项链"]
        with self.assertRaises(ConfigError):
            _parse_misc_tasks(节)

    def test_目标判定只认两个值(self):
        节 = _节()
        节["图腾洗炼"]["目标判定"] = "全都要"
        with self.assertRaises(ConfigError) as ctx:
            _parse_misc_tasks(节)
        self.assertIn("目标判定", str(ctx.exception))


class 归一化Tests(unittest.TestCase):
    def test_位置按固定顺序归一而不是勾选顺序(self):
        # 顺序即执行顺序，而它由游戏里六个图标从左到右定死，与写的先后无关。
        节 = _节()
        节["图腾洗炼"]["洗炼位置"] = ["靴子", "项链", "皇冠"]
        settings = _parse_misc_tasks(节)
        self.assertEqual(settings.reforge.slots, ("项链", "皇冠", "靴子"))

    def test_同时满足解析成match_all(self):
        节 = _节()
        节["图腾洗炼"]["目标判定"] = "同时满足"
        self.assertTrue(_parse_misc_tasks(节).reforge.match_all)
        self.assertFalse(_parse_misc_tasks(_节()).reforge.match_all)


class 三条流水线Tests(unittest.TestCase):
    """「都关才报错」从两个变三个。只开杂项任务是合法配置。"""

    def _写配置(self, tmp: "Path", **改) -> "Path":
        import json
        from pathlib import Path

        from tests._live_config import live_user_payload

        # **不能直接读那份实时配置**：这一组测的是「三条流水线全关才报错」，而
        # 使用者当天要是开着杂项任务，这个「全关」压根就不成立（实机 2026-08-18
        # 12:57 就是这样，本条当场变红，红的原因与被测的东西无关）。
        # `live_user_payload()` 把三条都钉回出厂姿势，要关哪条由本函数自己说了算。
        base = live_user_payload()
        base["合作模式"]["启用"] = False
        base["日常任务"]["启用"] = False
        base.pop("杂项任务", None)
        base.update(改)
        path = tmp / "用户设置.json"
        path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        return path

    def test_只开杂项任务能起得来(self):
        import tempfile
        from pathlib import Path
        from wechat_helper.config import load_runtime_config
        with tempfile.TemporaryDirectory() as tmp:
            path = self._写配置(Path(tmp), 杂项任务={
                "启用": True,
                "图腾洗炼": {"启用": True, "洗炼位置": ["项链"],
                             "洗炼目标": ["银币装"], "目标判定": "任一满足"},
            })
            config = load_runtime_config(user_path=path, preset_root=Path("config/方案"))
            self.assertTrue(config.misc_tasks.active)

    def test_三条全关才报错(self):
        import tempfile
        from pathlib import Path
        from wechat_helper.config import ConfigError, load_runtime_config
        with tempfile.TemporaryDirectory() as tmp:
            path = self._写配置(Path(tmp))
            with self.assertRaises(ConfigError):
                load_runtime_config(user_path=path, preset_root=Path("config/方案"))
