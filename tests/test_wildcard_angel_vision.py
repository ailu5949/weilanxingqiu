# -*- coding: utf-8 -*-
"""认出幻天使：**形状走天使的模板，再用「粉发」这一维分开两者**。

## 为什么不能给它单独做一套模板

使用者的原话：「天使跟幻天使就是颜色有点不一样，幻天使的头发是粉色的」——
同一个角色模型换配色。而 `HeroDetector` 在**灰度**上匹配，实测给幻天使单独裁
模板时，候选裁框在**普通天使**的格子上全都拿到 0.84~0.90（门槛 0.45），
无论怎么挑裁框都分不开。灰度下它们本来就是同一张图。

## 颜色判据必须先对齐再量，否则一样分不开

第一版量的是**固定的格子矩形**，六种量法全部重叠——最刺眼的是一个普通天使
拿到全场最高的粉色占比 0.164，而幻天使只有 0.070~0.096。原因不是颜色不管用，
是**精灵在格子里的位置会浮动**（星级不同大小不同，4 星还会往上溢出到上一格），
同一个「上 45%」在不同格子里切到的部位完全不同。

改成**先用天使模板 `matchTemplate` 定位出精灵框，再在框内按比例取头发那一段**
之后：幻天使最低 0.295、天使最高 0.021，**间隔 +0.274**。

与难度行那次是同一条：**先按形态量出本帧的实际位置，再去读层名／勾选／点击点，
别让每个小框各自去滑。**

## 真值

使用者 2026-08-31 逐格标注，10 格：5 个幻天使、5 个天使。**其中两个天使
（`ScreenShot_2026-08-26_031826_241` 右5、`ScreenShot_2026-08-20_020003_803` 右3）
是刻意留着的近例**——它们在没对齐的量法下分数比真幻天使还高，是这条判据最容易
翻车的地方。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import board_detector as bd
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.vision import Region

_ROOT = Path(__file__).resolve().parents[1]
_参考 = (598, 1116)

#: (截图文件名, 格位) → 真实身份。这批全在右侧棋盘（队员视角）。
_真值 = {
    ("ScreenShot_2026-08-26_031826_241.png", 5): "天使",
    ("ScreenShot_2026-08-26_034521_943.png", 4): "幻天使",
    ("哪吒原皮2星.png", 7): "幻天使",
    ("ScreenShot_2026-08-26_031826_241.png", 4): "幻天使",
    ("ScreenShot_2026-08-20_020003_803.png", 3): "天使",
    ("哪吒原皮4星.png", 5): "幻天使",
    ("哪吒原皮2星3星.png", 7): "幻天使",
    ("ScreenShot_2026-08-20_020011_087.png", 3): "天使",
    ("ScreenShot_2026-08-26_034521_943.png", 9): "天使",
    ("ScreenShot_2026-08-20_020003_803.png", 2): "天使",
}


def _找图(名: str) -> Path:
    for p in (_ROOT / "用户游戏截图").rglob(名):
        return p
    raise AssertionError(f"找不到截图：{名}")


def _格(序: int) -> Region:
    行, 列 = bd.CANDIDATE_SLOTS[序]
    x = 1.0 - bd.BOARD_COLUMNS[列] - bd.SLOT_WIDTH      # 右侧棋盘
    return Region(x=x, y=bd.BOARD_ROWS[行], width=bd.SLOT_WIDTH, height=bd.SLOT_HEIGHT)


class 幻天使识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()
        cls.帧 = {
            名: Image.open(_找图(名)).convert("RGB").resize(_参考, Image.LANCZOS)
            for 名 in {k[0] for k in _真值}
        }

    def test_十格全部认对(self):
        for (名, 序), 真 in sorted(_真值.items()):
            with self.subTest(截图=名, 格=序, 应是=真):
                got = self.detector.identify(self.帧[名], _格(序))
                self.assertIsNotNone(got, f"{名} 格{序} 认不出")
                self.assertEqual(真, got.hero)

    def test_普通天使不会被误判成幻天使(self):
        """**这是危险的那一侧**：幻天使能配任意同星级英雄，误判会让程序拿一个
        普通天使去做万能牌，配出一对游戏根本不接受的组合，白拖一次还占着预算。
        """
        for (名, 序), 真 in _真值.items():
            if 真 != "天使":
                continue
            with self.subTest(截图=名, 格=序):
                got = self.detector.identify(self.帧[名], _格(序))
                self.assertEqual("天使", got.hero if got else "")

    def test_幻天使不做单独的灰度模板(self):
        """灰度下它与天使是同一张图，单独建模板只会互相抢——见模块说明。"""
        self.assertFalse(
            (_ROOT / "英雄" / "幻天使").exists(),
            "幻天使不该有自己的模板目录：它靠颜色与天使区分，不靠形状",
        )

    def test_两处幻天使的名字必须一致(self):
        """识别层与策略层各有一份常量（策略层不许 import 识别层），钉住别漂移。"""
        from wechat_helper.hero_detector import WILDCARD_ANGEL
        from wechat_helper.policy.battle_policy import WILDCARD_HERO

        self.assertEqual(WILDCARD_ANGEL, WILDCARD_HERO)

    def test_星级读得出来(self):
        """**只有身份不够。** 幻天使没有自己的星级模板，不借天使那套的话星级
        恒为 `None`，而 `mergeable` 按设计跳过星级未知的格子——万能牌一次都用
        不出去，日志只写「没有可合的一对」。改之前这五格星级全是 None。

        `ScreenShot_2026-08-26_034521_943.png` 不在这条里：那张原图 561×1080、
        宽高比 0.519（标准是 0.536，多半把窗口标题栏截进去了），缩放后整盘对齐
        直接失败——**那一帧 12 个占用格一个星级都读不出**，与幻天使无关。
        """
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.star_detector import StarDetector

        board = BoardDetector.build()
        star = StarDetector.build()
        期望 = {
            ("ScreenShot_2026-08-26_031826_241.png", 4): 1,
            ("哪吒原皮2星.png", 7): 1,
            ("哪吒原皮2星3星.png", 7): 1,
            ("哪吒原皮4星.png", 5): 1,
        }
        for (名, 序), 应是 in 期望.items():
            with self.subTest(截图=名, 格=序):
                im = self.帧.get(名) or Image.open(_找图(名)).convert("RGB").resize(_参考, Image.LANCZOS)
                snap = board.detect(im, mirrored=True)
                ids = self.detector.identify_board(im, snap, mirrored=True)
                self.assertEqual("幻天使", ids[序].hero if ids[序] else "")
                星 = star.detect_board(im, snap, ids, mirrored=True)[序]
                self.assertIsNotNone(星, "星级读不出 = 这一格永远不参与配对")
                self.assertEqual(应是, 星.star)


if __name__ == "__main__":
    unittest.main()
