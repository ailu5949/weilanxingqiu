# -*- coding: utf-8 -*-
"""`runtime.json` 里认哪个窗口、裁掉哪一圈。

两条跑法：Windows 微信小程序、安卓模拟器（雷电）。判定与裁剪的机制在
`tests/test_window_targets.py`，这里只管**配置怎么写、怎么校验**。

两条纪律在这一节上尤其要紧：

- **老配置一个字都不用改。** `window_title` 写成一个字符串仍然合法——升级不该
  让程序起不来（与「坐骑技能波次可以整节缺」「杂项任务可缺省」同一条，那条
  纪律就是升级路径本身）。
- **`client_inset` 可整节缺**，缺了等于一个像素都不裁，也就是小程序那条路的
  现状。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import ConfigError

from tests.test_config import _VALID_RUNTIME_PAYLOAD, _load_payload


class 窗口标题Tests(unittest.TestCase):
    def test_字符串照旧可用_升级不该起不来(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["window_title"] = "永远的蔚蓝星球"

        self.assertEqual(_load_payload(payload).window_titles, ("永远的蔚蓝星球",))

    def test_数组按先后定优先级(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["window_title"] = ["永远的蔚蓝星球", "雷电模拟器"]

        self.assertEqual(
            _load_payload(payload).window_titles, ("永远的蔚蓝星球", "雷电模拟器")
        )

    def test_空数组要报错(self):
        """一个名字都没有等于永远找不到窗口，而那时程序只会说「找不到游戏窗口」。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["window_title"] = []

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_数组里混进空串要报错(self):
        """空串是任何标题的子串，会命中第一个可见窗口——错得很自信。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["window_title"] = ["永远的蔚蓝星球", "  "]

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_报错说的是文件里那个键名(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["window_title"] = 123

        with self.assertRaises(ConfigError) as ctx:
            _load_payload(payload)
        self.assertIn("window_title", str(ctx.exception))


class 客户区内边距配置Tests(unittest.TestCase):
    def test_整节缺就是一个像素都不裁(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload.pop("client_inset", None)

        self.assertEqual(_load_payload(payload).client_insets, {})

    def test_按标题配四个数(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["client_inset"] = {"雷电模拟器": [0, 29, 0, 0]}

        self.assertEqual(
            _load_payload(payload).client_insets, {"雷电模拟器": (0, 29, 0, 0)}
        )

    def test_不是四个数要报错(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["client_inset"] = {"雷电模拟器": [29]}

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_负数要报错(self):
        """负内边距等于往外扩，会把窗口外面的桌面抓进来当游戏画面。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["client_inset"] = {"雷电模拟器": [0, -5, 0, 0]}

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class 出厂配置Tests(unittest.TestCase):
    def test_两条跑法都认_小程序排在前面(self):
        """两个都开着时先用小程序那条——它是模板取材的那条，最可信。"""
        from wechat_helper.config import load_runtime_config

        titles = load_runtime_config().window_titles
        self.assertEqual(titles[0], "永远的蔚蓝星球")
        self.assertIn("雷电模拟器", titles)

    def test_小程序那条路一个像素都不裁(self):
        """裁了就会把现在好好的坐标整体弄坏，而且不报错。"""
        from wechat_helper.config import load_runtime_config

        self.assertEqual(
            load_runtime_config().client_insets.get("永远的蔚蓝星球", (0, 0, 0, 0)),
            (0, 0, 0, 0),
        )


if __name__ == "__main__":
    unittest.main()


class 装配层接线Tests(unittest.TestCase):
    """内边距只在装配层拨一次——两个入口各拨一次的话迟早漂移。

    与「详细日志开关只在 `build_capture_step` 拨」是同一条：漂移的表现是
    「界面里能跑、命令行里不能」，而两边看着都在跑同一个程序。
    """

    def test_build_capture_step_把内边距装上去(self):
        from wechat_helper import window as win
        from wechat_helper.loop_assembly import build_capture_step
        from wechat_helper.runtime import RuntimeController

        self.addCleanup(win.set_client_insets, win.client_insets())
        win.set_client_insets({"留着的旧值": (9, 9, 9, 9)})

        assembled = build_capture_step(RuntimeController())

        self.assertEqual(win.client_insets(), assembled.config.client_insets)
        self.assertNotIn("留着的旧值", win.client_insets())
