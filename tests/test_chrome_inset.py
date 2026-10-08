# -*- coding: utf-8 -*-
"""自动量出模拟器那圈壳（顶部那条标签栏）有多厚。

## 为什么要自动量

`client_inset` 是唯一一个**必须实测才知道**的数：`GetClientRect` 到底含不含
那条标签栏，各家模拟器不一样。让人跑一次 `--window` 抄一行进配置当然可以，
但那是一步只要漏掉、后果就完全静默的手工步骤——坐标整体偏一条标题栏的高度，
而**点击照常 `executed`、日志一个字都看不出来**。

## 但「猜一个数就用」是本项目一贯禁止的

所以这里要两条**互相独立**的判据同时成立才采信，与坐骑技能「图标 + 波次缺一
不放」是同一条：

1. **几何**：游戏画面的宽高比是固定的，宽度不动、把高度减到「宽 ÷ 参考比值」，
   差出来的就是壳的厚度。这一条只用到比例，不看一个像素。
2. **像素**：那个位置上必须真有一条**横向断层**（壳与游戏画面是两张完全不同的
   图，交界处必然是硬边）。这一条只看像素，不知道比例是多少。

两条对不上就**不裁**，照旧告警——宁可不动，也不拿一个猜出来的偏移去点。

## 还有一道合理性上限

标签栏是薄的。反推出来占到画面 15% 以上时一律不采信：那多半说明模拟器的
分辨率本身就设错了（左右也有壳、或者比例根本不对），该去改分辨率，而不是
拿一个厚得离谱的边距把画面裁成「看起来比例对了」。
"""
from __future__ import annotations

import unittest

import numpy as np
from PIL import Image

from wechat_helper.chrome_inset import MAX_CHROME_RATIO, measure_top_chrome

参考 = (598, 1116)


def _游戏画面(width: int, height: int, seed: int = 0) -> np.ndarray:
    """一张有纹理的假画面：真实截图的行与行之间不会一模一样。

    起点取得离下面那条壳的灰度远一些——实机上就是这样（那张雷电截图里壳是
    (31,31,41)、游戏第一行是亮青色 (107,212,254)），交界处是个大跳变，而画面
    内部相邻两行差得很小。低反差的交界另有一条用例，见 `不采信Tests`。
    """
    rng = np.random.default_rng(seed)
    base = np.linspace(120, 220, height, dtype=np.float64)[:, None]
    noise = rng.normal(0, 6, size=(height, width))
    return np.clip(base + noise, 0, 255).astype(np.uint8)


def _带壳(chrome_rows: int, *, width: int = 598, game_rows: int = 1116) -> Image.Image:
    """顶上贴一条壳：深色近乎平的一条，与游戏画面之间是硬边。"""
    game = _游戏画面(width, game_rows)
    chrome = np.full((chrome_rows, width), 34, dtype=np.uint8)
    return Image.fromarray(np.vstack([chrome, game]), mode="L").convert("RGB")


class 量得出来Tests(unittest.TestCase):
    def test_顶上一条标签栏(self):
        结果 = measure_top_chrome(_带壳(29), 参考)

        self.assertEqual(结果.inset, (0, 29, 0, 0))

    def test_窗口被缩小时一样量得出来(self):
        """模拟器窗口拖小之后游戏画面等比缩，而标签栏高度不变。"""
        结果 = measure_top_chrome(_带壳(29, width=448, game_rows=836), 参考)

        self.assertEqual(结果.inset, (0, 29, 0, 0))

    def test_理由里带着量到的数_日志要说得出来(self):
        结果 = measure_top_chrome(_带壳(29), 参考)

        self.assertIn("29", 结果.reason)


class 不采信Tests(unittest.TestCase):
    def test_比例本来就对就什么都不做(self):
        结果 = measure_top_chrome(_带壳(0), 参考)

        self.assertIsNone(结果.inset)
        self.assertIn("宽高比", 结果.reason)

    def test_那个位置上没有断层就不裁(self):
        """比例不对、但画面上下是连续的——说明多出来的不是一条壳。

        这一条是整段的安全阀：几何那一步**永远**给得出一个数，只有像素这一步
        能说「那个位置上什么都没有」。
        """
        连续的 = Image.fromarray(_游戏画面(598, 1145), mode="L").convert("RGB")

        结果 = measure_top_chrome(连续的, 参考)

        self.assertIsNone(结果.inset)
        self.assertIn("断层", 结果.reason)

    def test_断层在别的行也不采信(self):
        """画面里本来就有硬边（面板上沿之类），但不在反推出来的那一行上。"""
        game = _游戏画面(598, 1145)
        game[500:] = 250  # 半腰一条硬边，而反推出来的是第 29 行
        结果 = measure_top_chrome(Image.fromarray(game, mode="L").convert("RGB"), 参考)

        self.assertIsNone(结果.inset)

    def test_厚得离谱就不采信_那是分辨率设错了(self):
        厚 = int(1116 * MAX_CHROME_RATIO) + 60
        结果 = measure_top_chrome(_带壳(厚), 参考)

        self.assertIsNone(结果.inset)
        self.assertIn("分辨率", 结果.reason)

    def test_画面比应有的还矮就说反推不出来(self):
        矮 = Image.fromarray(_游戏画面(598, 1000), mode="L").convert("RGB")

        结果 = measure_top_chrome(矮, 参考)

        self.assertIsNone(结果.inset)
        self.assertIn("反推不出", 结果.reason)


class 采信之后比例真的对了Tests(unittest.TestCase):
    """量出来的数必须真能把比例拉回参考值——否则它一点用都没有。"""

    def test_裁掉之后宽高比落在容差内(self):
        from wechat_helper.runner import AutomationRunner

        frame = _带壳(29)
        结果 = measure_top_chrome(frame, 参考)
        assert 结果.inset is not None

        宽, 高 = frame.size
        高 -= 结果.inset[1]
        self.assertLessEqual(
            abs(宽 / 高 - 参考[0] / 参考[1]), AutomationRunner.ASPECT_TOLERANCE
        )


if __name__ == "__main__":
    unittest.main()


class 低反差交界Tests(unittest.TestCase):
    """壳与游戏画面灰度接近时量不出来——**这是安全的那一侧**。

    量不出来只是不裁、照旧告警，人跑一次 `--window` 手工填即可；而量错一个数
    会让坐标整体偏移，且点击照常 `executed`、日志一个字都看不出来。
    """

    def test_壳的颜色和画面顶端差不多就不采信(self):
        game = _游戏画面(598, 1116)
        chrome = np.full((29, 598), int(game[0].mean()), dtype=np.uint8)
        贴一起 = Image.fromarray(np.vstack([chrome, game]), mode="L").convert("RGB")

        self.assertIsNone(measure_top_chrome(贴一起, 参考).inset)


class 装配层接线Tests(unittest.TestCase):
    """量壳这件事要真的发生在首帧上——不接线的话整段代码等于不存在。

    这一条挡的正是本项目反复吃亏的形态：功能写好了、测试也绿，就是没人调它
    （`material_missing_digits()` 写着「供 --check 消费」却从没被调用过那次）。
    """

    def setUp(self) -> None:
        from wechat_helper import window as win

        self.win = win
        self.addCleanup(win.set_client_insets, win.client_insets())
        self._真标题 = win.get_window_title

    class _假截图:
        def __init__(self, image):
            self._image = image

        def __call__(self, hwnd, *, apply_insets=True):
            return self

        def __enter__(self):
            return self._image

        def __exit__(self, *exc):
            return False

    def _装配(self, 画面, 标题):
        from wechat_helper import loop_assembly
        from wechat_helper.runtime import RuntimeController

        # 这组用例测的是小程序规格下的「自动量壳」；使用者的真实配置可能选了 9:16，
        # 那条路另有自己的测试，别让它的选择把这里带红。
        import dataclasses
        from wechat_helper.frame_profile import PROFILE_MINI
        真加载 = loop_assembly.load_runtime_config
        loop_assembly.load_runtime_config = lambda *a, **k: dataclasses.replace(
            真加载(*a, **k), frame_profile=PROFILE_MINI
        )
        self.addCleanup(setattr, loop_assembly, "load_runtime_config", 真加载)
        assembled = loop_assembly.build_capture_step(RuntimeController())
        假 = self._假截图(画面)
        真截图 = loop_assembly.capture_client
        loop_assembly.capture_client = 假
        self.win.get_window_title = lambda hwnd: 标题
        self.addCleanup(setattr, loop_assembly, "capture_client", 真截图)
        self.addCleanup(setattr, self.win, "get_window_title", self._真标题)
        return assembled

    def test_首帧量到壳就当场装上(self):
        assembled = self._装配(_带壳(29), "雷电模拟器")

        assembled.step._capture(1234)

        self.assertEqual(self.win.client_insets().get("雷电模拟器"), (0, 29, 0, 0))

    def test_人手填过的数不许被覆盖(self):
        """自动量出来的东西绝不盖掉人手填的——那是配置，它才是权威。"""
        assembled = self._装配(_带壳(29), "雷电模拟器")
        self.win.set_client_insets({"雷电模拟器": (0, 40, 0, 0)})

        assembled.step._capture(1234)

        self.assertEqual(self.win.client_insets()["雷电模拟器"], (0, 40, 0, 0))

    def test_只量一次_不是每帧都量(self):
        """每帧量一次等于每帧多截一张图，而这个数一局里不会变。"""
        assembled = self._装配(_带壳(29), "雷电模拟器")
        assembled.step._capture(1234)
        self.win.set_client_insets({})

        assembled.step._capture(1234)

        self.assertEqual(self.win.client_insets(), {})


class 不许取决于停在哪一页Tests(unittest.TestCase):
    """壳的交界比游戏自己那条横边弱，于是「带内最强的一行」把它一票否决了。

    像素那一步原先问的是「整条搜索带里最强的一行，是不是落在反推出来那一行上」。
    但几何那一步**已经指名了是哪一行**，该问的只是「那一行上有没有断层」——
    游戏画面里本来就有比壳更硬的横边（结算页顶部那条横幅实测强度 206~255，而壳
    与画面的交界只有 12~198），于是谁在带内更强，纯看首帧停在哪一页。

    实测：40 张正好 598x1116 的实机底图，各贴上一条 37 像素的真壳（颜色取自使用者
    2026-09-12 那张雷电截图顶部的平均色），**33 张（82%）被判成「第 37 行上没有
    断层」而拒绝裁边**。剩下 7 张碰巧过关，只因为那几页的交界恰好就是带内最强的
    一行——`Windows图1/3/5` 是其中三张。

    **「有时能过」比「一定过不去」难查得多**，这是本项目记着的一条。所以这里钉的是
    **整个语料一张都不许漏**，而不是几个具体文件名：会不会自动裁边，绝不能取决于
    按下 F8 那一刻画面恰好停在哪一页。
    """

    壳高 = 37
    #: 取自使用者那张雷电截图顶部 37 行的平均色。
    壳色 = (51, 52, 64)

    @classmethod
    def setUpClass(cls):
        from pathlib import Path

        根 = Path(__file__).resolve().parents[1] / "用户游戏截图"
        cls.底图 = []
        for path in sorted(根.rglob("*.png")):
            with Image.open(path) as image:
                if image.size == 参考:
                    cls.底图.append(path)

    def _贴壳(self, path) -> Image.Image:
        with Image.open(path) as image:
            游戏 = np.asarray(image.convert("RGB"))
        壳 = np.tile(np.array(self.壳色, dtype=np.uint8), (self.壳高, 参考[0], 1))
        return Image.fromarray(np.vstack([壳, 游戏]))

    def test_语料别缩水(self):
        """底图少到几张时，下面那条就不再说明任何事情了。"""
        self.assertGreater(len(self.底图), 30)

    def test_每一页贴上真壳都量得出来(self):
        for path in self.底图:
            with self.subTest(底图=path.name):
                self.assertEqual(
                    (0, self.壳高, 0, 0),
                    measure_top_chrome(self._贴壳(path), 参考).inset,
                )
