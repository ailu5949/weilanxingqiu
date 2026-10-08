# -*- coding: utf-8 -*-
"""画面规格：「小程序窗口」（默认）与「9:16 应用窗口」（使用者 2026-10-04）。

**9:16 画面 = 小程序画面去掉最上面那条微信标题栏，其余排版一模一样**（实测：把小程序
截图按宽度放大 1.209 倍，在 9:16 截图里逐条找，十几条的上下偏移都稳定在 -61~-65，正好
是那条标题栏的高度）。所以 9:16 不需要另一套模板：裁掉那个软件自己的壳（顶栏 + 右侧
工具栏），按宽度对齐、在上方补一条白边补回标准比例，现有识别原样可用；点击时 y 减掉那条
补边再落到屏幕上。

样本在 `用户游戏截图/9比16/`（使用者那台电脑上的实机截图，是整窗截图，带 1 像素窗口边框）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import frame_profile as fp

_样本 = Path("用户游戏截图/9比16")

#: 文件 → 换算后应认成的页面。「个人闯关」不在助手的范围里，必须认不出来。
_期望 = {
    "首页.png": "HOME",
    "挂机奖励.png": "IDLE_REWARD",
    "模式选择_竞技场.png": "MODE_SELECT_ARENA",
    "竞技场.png": "ARENA",
    "矿区.png": "MINE_HOME",
    "模式选择_合作模式.png": "MODE_SELECT_COOP",
    "合作模式待机.png": "COOP_IDLE",
    "组队大厅_等待队友.png": "TEAM_LOBBY_EMPTY",
    "战斗_无工具栏_1.png": "BATTLE",
    "战斗_无工具栏_2.png": "BATTLE",
    "强化选卡_无工具栏.png": "UPGRADE_SELECTION",
    "个人闯关_不在支持范围.png": "UNKNOWN",
}


class 补边Tests(unittest.TestCase):
    def test_九比十六补到标准比例(self):
        self.assertEqual(60, fp.top_pad(723, 1289))

    def test_标准比例不补(self):
        self.assertEqual(0, fp.top_pad(598, 1116))

    def test_比标准还瘦长时不补负数(self):
        self.assertEqual(0, fp.top_pad(500, 1116))

    def test_补出来的图_上面是白边_下面是原图(self):
        原 = Image.new("RGB", (100, 170), (10, 20, 30))
        补 = fp.pad_top(原, 16)
        self.assertEqual((100, 186), 补.size)
        self.assertEqual((255, 255, 255), 补.getpixel((50, 5)))
        self.assertEqual((10, 20, 30), 补.getpixel((50, 100)))

    def test_不补时原样返回(self):
        原 = Image.new("RGB", (10, 10))
        self.assertIs(原, fp.pad_top(原, 0))


class 点击换算Tests(unittest.TestCase):
    def test_虚拟画面上的点减掉补边落到游戏区(self):
        self.assertEqual((100, 440), fp.to_game_point(100, 500, pad=60))

    def test_点在补出来的白边里就不点(self):
        """那块是凭空补的，屏幕上对应的是那个软件自己的顶栏甚至桌面。"""
        self.assertIsNone(fp.to_game_point(100, 30, pad=60))

    def test_不补时原样(self):
        self.assertEqual((5, 6), fp.to_game_point(5, 6, pad=0))


class 量壳Tests(unittest.TestCase):
    def test_首页量出顶栏与右侧工具栏(self):
        左, 上, 右, 下 = fp.measure_app_shell(Image.open(_样本 / "首页.png").convert("RGB"))
        self.assertLessEqual(左, 2)
        self.assertTrue(39 <= 上 <= 41, 上)
        self.assertTrue(44 <= 右 <= 47, 右)
        self.assertLessEqual(下, 2)

    def test_没有工具栏时右边不裁(self):
        左, 上, 右, 下 = fp.measure_app_shell(Image.open(_样本 / "战斗_无工具栏_1.png").convert("RGB"))
        self.assertTrue(39 <= 上 <= 41, 上)
        self.assertLessEqual(右, 2)

    def test_选错规格也认得出(self):
        """小程序画面顶上那条白色标题栏也是一整条纯色，会被当成壳裁掉——但随后又补回
        一条白边，几乎等于原图。所以人在小程序窗口里误选了 9:16，也不会因此坏掉。"""
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))
        帧 = Image.open("用户游戏截图/windows图10_游戏主页面.png").convert("RGB")
        self.assertEqual("HOME", 分类器.classify(fp.normalize_916(帧).resize((598, 1116))).state)

    def test_量不出顶栏就不算这种窗口(self):
        self.assertIsNone(fp.measure_app_shell(Image.new("RGB", (400, 700), (30, 30, 30))))


class 整条换算后认得出Tests(unittest.TestCase):
    """量壳 → 裁掉 → 补边，交给**现有**的页面识别，一个模板都不改。"""

    @classmethod
    def setUpClass(cls):
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def test_每一页都认成对的(self):
        for 文件, 期望 in _期望.items():
            with self.subTest(文件=文件):
                帧 = fp.normalize_916(Image.open(_样本 / 文件).convert("RGB"))
                # 换算出来的是标准比例（差一个像素以内）——之后 runner 照常缩到 598x1116。
                宽, 高 = 帧.size
                self.assertLessEqual(abs(高 - round(宽 * 1116 / 598)), 1)
                self.assertEqual(期望, self.分类器.classify(帧.resize((598, 1116))).state)



class 整页浅色不是工具栏Tests(unittest.TestCase):
    """2026-10-09 招募频道的整窗截图（收起了右侧工具栏）被量出 89 像素的「工具栏」。

    那一页中间那段高度几乎全是米色的列表卡片，卡片右边框之外到窗口边缘是一片均匀的米色，
    与工具栏的判据（边缘往里一大片同色的浅色）一模一样。照量出来的数裁掉，游戏区右边少 89
    像素、宽高比全乱，识别与点击一起错位——而这一步每次启动只量一次，首帧停在哪一页纯看运气。
    """

    _SHOT = "用户游戏截图/9比16/招募频道_无工具栏_彩虹15到19层.png"

    def test_没有工具栏就量不出右侧的壳(self):
        from PIL import Image

        from wechat_helper.frame_profile import measure_app_shell

        with Image.open(self._SHOT) as image:
            inset = measure_app_shell(image.convert("RGB"))

        self.assertIsNotNone(inset)
        self.assertEqual(inset[2], 0, f"把页面里的浅色当成了工具栏：{inset}")

    def test_真有工具栏的截图照样量得出(self):
        from PIL import Image

        from wechat_helper.frame_profile import measure_app_shell

        with Image.open("用户游戏截图/9比16/合作模式待机.png") as image:
            inset = measure_app_shell(image.convert("RGB"))

        self.assertGreaterEqual(inset[2], 40)
        self.assertLessEqual(inset[2], 50)

if __name__ == "__main__":
    unittest.main()


class 顺手修掉的小程序漏认Tests(unittest.TestCase):
    """为 9:16 收窄锚点时顺带修掉的：这些在小程序窗口里本来就认不出（锚点框进了随层数
    变的背景、随号变的数字），而「队友已进来」那一页绝不能因此被认成空大厅。"""

    @classmethod
    def setUpClass(cls):
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def _认(self, 路径):
        return self.分类器.classify(Image.open("用户游戏截图/" + 路径).convert("RGB")).state

    def test_空的组队大厅_换了层数背景也认得出(self):
        for 路径 in ("等待邀请界面.png", "组队当队长邀请公会或者指定好友/01队长等待窗口.png",
                     "组队当队长邀请公会或者指定好友/05关闭邀请窗等队友加入.png"):
            with self.subTest(路径=路径):
                self.assertEqual("TEAM_LOBBY_EMPTY", self._认(路径))

    def test_队友已进来的那一页不许认成空大厅(self):
        """「队长」牌子和「挑战」按钮有队友时也在，只有「邀请」卡片能区分——所以三个全中。"""
        self.assertNotEqual(
            "TEAM_LOBBY_EMPTY",
            self._认("组队当队长邀请公会或者指定好友/07彩虹关-已经匹配到队友，队友还未准备.png"),
        )

    def test_竞技场上的恭喜获得两种判法都算对(self):
        """两者同帧同时成立，靠的是两种结果都安全（CLAUDE.md），不靠分类器分胜负。"""
        self.assertIn(self._认("竞技场/03点击获取后提示成功.png"), {"ARENA", "MINE_PURCHASE_REWARD"})


class 窗口层Tests(unittest.TestCase):
    """截图补边、点击与拖动减掉补边——都在 `window.py` 里，三条路共用同一个补边算式。"""

    def setUp(self):
        from unittest import mock

        from wechat_helper import window as win

        self.win = win
        self.addCleanup(win.set_frame_profile, win.set_frame_profile(fp.PROFILE_916))
        for 名, 值 in (
            ("get_client_bounds", lambda hwnd, **kw: win.ClientBounds(10, 20, 10 + 723, 20 + 1289)),
            ("user32", mock.MagicMock()),
        ):
            补丁 = mock.patch.object(win, 名, 值)
            补丁.start()
            self.addCleanup(补丁.stop)

    def test_截图在上方补白边到标准比例(self):
        from unittest import mock

        with mock.patch.object(self.win.ImageGrab, "grab", return_value=Image.new("RGB", (723, 1289), (1, 2, 3))):
            帧 = self.win.capture_client(1)
        self.assertEqual((723, 1349), 帧.size)
        self.assertEqual((255, 255, 255), 帧.getpixel((300, 10)))
        self.assertEqual((1, 2, 3), 帧.getpixel((300, 700)))

    def test_量壳要的是没补过的原图(self):
        from unittest import mock

        with mock.patch.object(self.win.ImageGrab, "grab", return_value=Image.new("RGB", (723, 1289))):
            self.assertEqual((723, 1289), self.win.capture_client(1, apply_insets=False).size)

    def test_点击减掉补边(self):
        self.win.click_client_point(1, 100, 500)
        self.win.user32.SetCursorPos.assert_called_once_with(10 + 100, 20 + 500 - 60)

    def test_点在补边里就不点_也不按鼠标(self):
        with self.assertRaises(ValueError):
            self.win.click_client_point(1, 100, 30)
        self.win.user32.mouse_event.assert_not_called()

    def test_拖动起点终点都减掉补边(self):
        from unittest import mock

        with mock.patch("time.sleep"):
            self.win.drag_client_point(1, 100, 500, 200, 700)
        坐标 = [c.args for c in self.win.user32.SetCursorPos.call_args_list]
        self.assertEqual((110, 20 + 440), 坐标[0])
        self.assertEqual((210, 20 + 640), 坐标[-1])

    def test_小程序窗口一个像素都不动(self):
        from unittest import mock

        self.win.set_frame_profile(fp.PROFILE_MINI)
        self.win.click_client_point(1, 100, 30)
        self.win.user32.SetCursorPos.assert_called_once_with(110, 50)
        with mock.patch.object(self.win.ImageGrab, "grab", return_value=Image.new("RGB", (723, 1289))):
            self.assertEqual((723, 1289), self.win.capture_client(1).size)

    def test_规格只认两个值(self):
        with self.assertRaises(ValueError):
            self.win.set_frame_profile("16:9")


def _载入(画面规格=None):
    import json
    import tempfile

    from tests._live_config import live_user_payload
    from wechat_helper.config import load_runtime_config

    payload = live_user_payload()
    payload.pop("画面规格", None)
    if 画面规格 is not None:
        payload["画面规格"] = 画面规格
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(user_path=path, preset_root=Path("config/方案"))


class 配置Tests(unittest.TestCase):
    def test_不写就是小程序窗口(self):
        self.assertEqual(fp.PROFILE_MINI, _载入().frame_profile)

    def test_写了九比十六(self):
        self.assertEqual(fp.PROFILE_916, _载入(fp.PROFILE_916).frame_profile)

    def test_写错报错并说出两个可选值(self):
        from wechat_helper.config import ConfigError

        with self.assertRaises(ConfigError) as 捕获:
            _载入("16:9")
        self.assertIn("画面规格", str(捕获.exception))
        self.assertIn(fp.PROFILE_916, str(捕获.exception))


class 主循环装配Tests(unittest.TestCase):
    """规格只在装配层拨一次（与内边距、详细日志同一条）；9:16 时不调窗口大小、首帧量壳。"""

    def _装配(self, 规格):
        import dataclasses
        from unittest import mock

        from wechat_helper import loop_assembly, window as win
        from wechat_helper.runtime import RuntimeController

        self.addCleanup(win.set_frame_profile, win.frame_profile())
        self.addCleanup(win.set_client_insets, win.client_insets())
        config = dataclasses.replace(_载入(规格), normalize_window_size=True)
        with mock.patch.object(loop_assembly, "load_runtime_config", return_value=config):
            return loop_assembly.build_capture_step(RuntimeController()), win, loop_assembly

    def test_装配时把规格拨到窗口层(self):
        _, win, _ = self._装配(fp.PROFILE_916)
        self.assertEqual(fp.PROFILE_916, win.frame_profile())

    def test_九比十六首帧量壳装上_且不调窗口大小(self):
        from unittest import mock

        assembled, win, la = self._装配(fp.PROFILE_916)
        原图 = Image.open(_样本 / "首页.png").convert("RGB")
        with mock.patch.object(la, "normalize_window") as 调大小, \
                mock.patch.object(la, "capture_client") as 截, \
                mock.patch("wechat_helper.window.get_window_title", return_value="永远的蔚蓝星球"):
            截.side_effect = lambda hwnd, apply_insets=True: _上下文(原图 if not apply_insets else Image.new("RGB", (10, 10)))
            assembled.step._capture(1)
        调大小.assert_not_called()
        左, 上, 右, 下 = win.inset_for_title("永远的蔚蓝星球")
        self.assertTrue(39 <= 上 <= 41 and 44 <= 右 <= 47, (左, 上, 右, 下))

    def test_小程序窗口照旧调窗口大小(self):
        from unittest import mock

        assembled, _, la = self._装配(fp.PROFILE_MINI)
        with mock.patch.object(la, "normalize_window") as 调大小, \
                mock.patch.object(la, "capture_client",
                                  side_effect=lambda hwnd, apply_insets=True: _上下文(Image.new("RGB", (598, 1116)))), \
                mock.patch("wechat_helper.window.get_window_title", return_value="永远的蔚蓝星球"):
            assembled.step._capture(1)
        调大小.assert_called_once()


class _上下文:
    """`capture_client` 在装配层里是当上下文管理器用的。"""

    def __init__(self, image):
        self.image = image

    def __enter__(self):
        return self.image

    def __exit__(self, *exc):
        return False


class 窗口自检报告Tests(unittest.TestCase):
    def test_小程序窗口只说一句(self):
        from wechat_helper.app import frame_profile_lines

        行 = frame_profile_lines(fp.PROFILE_MINI, shell=None, game_size=(598, 1116))
        self.assertEqual(["  画面规格：小程序窗口"], 行)

    def test_九比十六说清裁了什么_补了多少(self):
        from wechat_helper.app import frame_profile_lines

        文本 = "\n".join(frame_profile_lines(fp.PROFILE_916, shell=(1, 40, 45, 1), game_size=(722, 1288)))
        self.assertIn("9:16应用窗口", 文本)
        self.assertIn("[1, 40, 45, 1]", 文本)
        self.assertIn("补 59 像素", 文本)  # 722 宽：round(722×1116÷598)=1347，1347-1288=59

    def test_九比十六量不出壳要提醒(self):
        from wechat_helper.app import frame_profile_lines

        文本 = "\n".join(frame_profile_lines(fp.PROFILE_916, shell=None, game_size=(722, 1288)))
        self.assertIn("没量出", 文本)


try:  # pragma: no cover
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 基本页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 画面规格=None):
        import json
        import tempfile

        from tests._live_config import live_user_payload
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_basic import BasicPage

        payload = live_user_payload()
        payload.pop("画面规格", None)
        if 画面规格 is not None:
            payload["画面规格"] = 画面规格
        path = Path(tempfile.mkdtemp()) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.doc = load_document(path)
        页 = BasicPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没写时显示小程序窗口_且不往配置里写(self):
        页 = self._页()
        self.assertEqual(fp.PROFILE_MINI, 页.frame_profile_value())
        self.assertNotIn("画面规格", self.doc.data)

    def test_读出配置里的值(self):
        self.assertEqual(fp.PROFILE_916, self._页(fp.PROFILE_916).frame_profile_value())

    def test_改了写回配置且算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页.set_frame_profile(fp.PROFILE_916)
        self.assertEqual(fp.PROFILE_916, self.doc.data["画面规格"])
        self.assertEqual(1, len(收到))

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        页.set_frame_profile(fp.PROFILE_916)
        save_document(self.doc)


class 自检报告Tests(unittest.TestCase):
    def test_check_里有画面规格(self):
        from wechat_helper.app import preflight_check

        self.assertIn("frame_profile", preflight_check())
