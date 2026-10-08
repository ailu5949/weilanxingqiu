# -*- coding: utf-8 -*-
"""哪吒的身份模板：两套皮肤（原皮 / 青鸾掠影），只有朝左。

## 为什么只有朝左

朝向不猜——拿同一帧里已有双朝向模板的英雄互比就知道：这批截图全是队员视角
（自己在右侧棋盘），雪姬在 6 个格子上朝左 0.590~0.695、朝右 0.306~0.402，
一边倒。与 CLAUDE.md 里「队员那半边实测全是朝左」一致，也与天使只有朝左
是同一个先例。

## 星级由使用者标，不是我数出来的

第一版我按「几个并排小人」自己数，与使用者随后的标注**对不上**（我把
`FR5` 数成 3 星，实际是 2 星）。标错星级会让两个类互相污染，而且**不报错**：
模板照样建得出来、自比照样 1.000，只有拿没参与取材的截图去验才看得见——
海王那次正是两个方向同时标错。所以这里的真值全部来自使用者 2026-08-31 的
逐格标注。

## 裁框按「己方那半边不误认」挑，不是按分数挑

候选框实测（留出集 11 格 / 负例 154 格，只取真战斗帧）：

- `(0,40,2,47)`：留出 10/11（`PR4` 掉到 0.400 认不出）
- `(4,44,0,47)`：留出 11/11，但误认 6 格
- **`(0,44,2,47)`：留出 11/11 最低 0.493，误认 4 格且全在左侧队友棋盘** ← 选它

**误认那 4 格（`IL5`/`IL6`/`PL3`/`PL6`）全在队友那半边，而程序只扫己方 12 格**
（当队员扫右、当队长扫左）。这批截图都是队员视角，所以它们一次都不会被读到。
**但这不是「安全」，只是「这批素材照不到」**：换成当队长时左边就是自己的棋盘。
那几格没有使用者标注，也可能本来就是队友在用哪吒——**没有真值就不算误认，
也不算已验证**，先记在这儿。

## 已知缺口

- **青鸾掠影只有 2 星与 3 星**，1 星与 4 星这批素材里一次都没出现过 → 那两个
  星级目前只能靠原皮模板兜，多半认不出。与「配了没有卡片模板的技能」同类：
  不报错、日志安静。
- **原皮 1 星只有一个样本**（`FR8`），**没有留出验证**。自比 1.000 什么也证明
  不了——星级模板那次一字不差。碰到第二张带 1 星哪吒的截图就补上。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import board_detector as bd
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.vision import Region

_ROOT = Path(__file__).resolve().parents[1]
_素材 = _ROOT / "用户游戏截图" / "哪吒"
#: 参考尺度。**裁与比都必须在这上面做**——这批截图原生 561×1040，
#: 直接按原生像素裁就是难度层字模那次的翻版。
_参考 = (598, 1116)

#: 使用者 2026-08-31 逐格标注的真值：`(截图文件名, 是否右侧棋盘, 格位)` → (皮肤, 星级)。
#:
#: **地址是文件名，不是目录里的第几个。** 第一版用的是「按 `iterdir()` 排序取
#: A、B、C…」，当天就翻车了：使用者把 4 张选卡截图挪进了 `哪吒技能/` 子目录，
#: 父目录从 16 个文件变成 12 个，**每一个字母都往前移了一位**，于是每一条标注
#: 都对到了别的截图上——而模板照样建得出来、自比照样 1.000。与「星级取材清单
#: 的格位错一格」是同一类不报错的错误，只是这次错的是「哪一张图」而不是「哪一格」。
_真值 = {
    ("哪吒原皮1星2星.png", True, 8): ("原皮", 1),
    ("哪吒原皮1星2星.png", True, 5): ("原皮", 2),
    ("哪吒原皮2星.png", True, 5): ("原皮", 2),
    ("哪吒原皮2星.png", True, 10): ("原皮", 2),
    ("哪吒原皮2星3星.png", True, 5): ("原皮", 2),
    ("哪吒原皮2星3星.png", True, 10): ("原皮", 2),
    ("哪吒原皮1星2星.png", True, 6): ("原皮", 3),
    ("哪吒原皮2星3星.png", True, 6): ("原皮", 3),
    ("哪吒原皮4星.png", True, 1): ("原皮", 4),
    ("哪吒原皮4星.png", True, 9): ("原皮", 4),
    ("哪吒原皮4星3.png", True, 9): ("原皮", 4),
    ("哪吒新皮（青鸾掠影1-2-3星）.png", True, 5): ("青鸾掠影", 2),
    ("哪吒新皮（青鸾掠影1-2-3星）2.png.png", True, 5): ("青鸾掠影", 2),
    ("哪吒新皮（青鸾掠影1-3星）.png.png", True, 4): ("青鸾掠影", 3),
    ("哪吒新皮（青鸾掠影）.png", True, 4): ("青鸾掠影", 3),
    ("哪吒新皮（青鸾掠影）.png", True, 5): ("青鸾掠影", 3),
    ("ScreenShot_2026-08-31_082616_796.png", True, 4): ("青鸾掠影", 3),
}
#: 画面上确实站着哪吒、但没有逐格标注星级的右侧格（2026-10-08 补）。原先它们被「未解锁」
#: 那道饱和度闸误判成 LOCKED（金环光效把整格饱和度拉过线），所以「己方那半边没有别的
#: 英雄被认成哪吒」那条从没扫到它们；闸修好之后它们成了 OCCUPIED、也认对了哪吒——
#: 这条测试的前提（「没标注的占用格不是哪吒」）因此要让位，而不是把认对的当成误认。
_另有哪吒 = {
    ("哪吒原皮4星2.png", True, 9),
    ("哪吒新皮（青鸾掠影1-2-3星）2.png.png", True, 4),
    ("哪吒新皮（青鸾掠影1-2-3星）.png", True, 4),
}
#: 每个星级的模板取自哪一格。**其余全是留出集**——自比 1.000 什么也证明不了。
_取材 = {
    ("哪吒原皮1星2星.png", True, 8),
    ("哪吒原皮1星2星.png", True, 5),
    ("哪吒原皮1星2星.png", True, 6),
    ("哪吒原皮4星.png", True, 1),
    ("哪吒新皮（青鸾掠影1-2-3星）.png", True, 5),
    ("哪吒新皮（青鸾掠影1-3星）.png.png", True, 4),
}
#: 这几张是技能说明弹框，不是战斗页——棋盘坐标切出来的是文字，不能当负例。
_非战斗帧 = {"ScreenShot_2026-08-31_082616_796.png"}


def _载入(名: str) -> Image.Image:
    return Image.open(_素材 / 名).convert("RGB").resize(_参考, Image.LANCZOS)


def _格(mirrored: bool, 序: int) -> Region:
    行, 列 = bd.CANDIDATE_SLOTS[序]
    x = bd.BOARD_COLUMNS[列]
    if mirrored:
        x = 1.0 - x - bd.SLOT_WIDTH
    return Region(x=x, y=bd.BOARD_ROWS[行], width=bd.SLOT_WIDTH, height=bd.SLOT_HEIGHT)


class 哪吒模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()
        cls.帧 = {
            名: _载入(名)
            for 名 in {k[0] for k in _真值} | {
                p.name for p in _素材.iterdir()
                if p.is_file() and p.suffix.lower() == ".png"
            }
        }

    def test_两套皮肤的模板都在(self):
        """皮肤是英雄目录下的一层子目录，层级只能是「英雄在前、皮肤在后」。"""
        原皮 = {p.name for p in (_ROOT / "英雄" / "哪吒").glob("*.png")}
        青鸾 = {p.name for p in (_ROOT / "英雄" / "哪吒" / "青鸾掠影").glob("*.png")}
        self.assertEqual({f"哪吒_{n}星_朝左.png" for n in (1, 2, 3, 4)}, 原皮)
        self.assertEqual({f"哪吒_{n}星_朝左.png" for n in (2, 3)}, 青鸾)

    def test_哪吒进了公共库(self):
        from wechat_helper.game_catalog import heroes

        self.assertIn("哪吒", heroes())

    def test_皮肤目录不会被当成一个英雄(self):
        from wechat_helper.game_catalog import heroes

        self.assertNotIn("青鸾掠影", heroes())

    def test_每一格标注过的哪吒都认得出来(self):
        for (名, 右, 序), (皮, 星) in sorted(_真值.items()):
            with self.subTest(截图=名, 格=序, 皮肤=皮, 星级=星):
                got = self.detector.identify(self.帧[名], _格(右, 序))
                self.assertIsNotNone(got, f"{名} 格{序}（{皮}{星}星）认不出来")
                self.assertEqual("哪吒", got.hero)

    def test_留出集才是证据(self):
        """取材帧自比恒为 1.000，证明不了任何事——这条只看没参与取材的那些格。"""
        留出 = {k: v for k, v in _真值.items() if k not in _取材}
        self.assertGreaterEqual(len(留出), 10, "留出集太小，这条测试就没有意义了")
        for (名, 右, 序), (皮, 星) in sorted(留出.items()):
            with self.subTest(截图=名, 格=序, 皮肤=皮, 星级=星):
                got = self.detector.identify(self.帧[名], _格(右, 序))
                self.assertIsNotNone(got)
                self.assertEqual("哪吒", got.hero)
                self.assertGreaterEqual(got.score, 0.45)

    def test_己方那半边没有别的英雄被认成哪吒(self):
        """**误认比认不出危险得多**：认错身份会整局按错误身份合成。

        只查右侧（这批截图里自己那半边）。左侧是队友的棋盘，程序从不扫它，
        而且那几格没有使用者标注、可能本来就是队友在用哪吒。
        """
        from wechat_helper.board_detector import BoardDetector, SlotState

        board = BoardDetector.build()
        for 名, im in self.帧.items():
            if 名 in _非战斗帧:
                continue
            snap = board.detect(im, mirrored=True)
            for i, 状态 in enumerate(snap.slots):
                if 状态 is not SlotState.OCCUPIED:
                    continue
                if (名, True, i) in _真值 or (名, True, i) in _另有哪吒:
                    continue
                got = self.detector.identify(im, _格(True, i))
                with self.subTest(截图=名, 格=i):
                    self.assertNotEqual(
                        "哪吒", got.hero if got else "", f"{名} 格{i} 被误认成哪吒"
                    )


if __name__ == "__main__":
    unittest.main()
