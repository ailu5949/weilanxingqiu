# -*- coding: utf-8 -*-
"""新英雄「强袭」「死亡骑士」「妲己」的棋盘模板（2026-09-30）。

标注来自使用者对 `用户游戏截图/三个新英雄/待标注/` 那四张带格号图的逐格标注，
原始截图在 `强袭-死亡骑士-妲己/`。那批截图是整个微信窗口、客户区 622x1104，
与参考比例不同，所以先对齐成 598x1116 存在 `棋盘对齐/`（切标题栏、等比缩到 598
宽、上方补 57 像素——星级模块在其中四张上量出的整盘残差只有 1~3 像素）。

## 强袭有两副样子

**同一时刻只有星级最高的那一个强袭是「激活」的**（使用者 2026-09-30 说明）：
激活的是银色机甲带粉色翅膀，其余的是拿盾的蓝色小机甲。两副样子互比只有 0.3，
所以激活那副按皮肤的办法放在 `英雄/强袭/激活/` 下——身份识别本来就是「该英雄
全部模板取最高分」，多一套只是多几张候选。**激活态只有 3 星的样本**：场上只有
一两个低星强袭时，激活的那个是 1 星或 2 星，现在认不出（认不出，不是认错）。

## 朝向：左侧棋盘是 `朝右`

右侧棋盘上的英雄与左侧是左右镜像的。既有的 `天使_2星_朝左` 在右侧 0.697、在左侧
只有 0.30（翻转后才 0.57）——所以本库的约定是**右侧 = 朝左、左侧 = 朝右**。

## 缺口，别当成已完成

- 死亡骑士、妲己的 `朝左`（右侧棋盘，当队员）只有 1 星，2026-09-30 从实机留档补的
  ——补之前右侧的妲己被认成**安妮**，僵局里「盲合两个安妮」合的其实是两个妲己。
  213531 那张 1 星死亡骑士做成模板会在别的英雄身上拿到 0.48，所以改从实机留档取。
- 4 星一个都没有；天使 4 星那两格互比只有 0.43，也没做。
- **既有问题**：左侧棋盘上的 2 星天使被认成哪吒（0.52~0.58）。天使只有 `朝左`
  模板；拿这两格做 `朝右` 的话假阳比留出分还高，没做。下面有一条测试钉着现状。
"""
from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import DEFAULT_MATCH_THRESHOLD, HeroDetector
from wechat_helper.star_detector import StarDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_对齐 = Path("用户游戏截图/三个新英雄/棋盘对齐")
Q, K, J, T = "强袭", "死亡骑士", "妲己", "天使"
A, B, C, D = "205536_743", "205748_524", "205809_370", "213531_129"

#: (截图, 格, 右侧?) -> (英雄, 星级)。使用者逐格标注，空格不列。
_标注 = {
    (A, 2, False): (Q, 3), (A, 9, False): (Q, 3), (A, 4, False): (K, 2), (A, 5, False): (T, 2),
    (A, 6, False): (Q, 1), (A, 7, False): (Q, 1), (A, 8, False): (J, 2), (A, 11, False): (J, 1),
    (A, 10, False): (Q, 2),
    (B, 2, False): (J, 1), (B, 11, False): (J, 1), (B, 4, False): (K, 2), (B, 5, False): (T, 2),
    (B, 6, False): (K, 3), (B, 7, False): (K, 1), (B, 8, False): (J, 2), (B, 9, False): (T, 4),
    (B, 10, False): (Q, 1),
    (C, 2, False): (J, 1), (C, 11, False): (J, 1), (C, 3, False): (J, 2), (C, 8, False): (J, 2),
    (C, 4, False): (K, 2), (C, 6, False): (K, 3), (C, 7, False): (K, 1), (C, 9, False): (T, 4),
    (D, 3, True): (T, 2), (D, 4, True): (Q, 3), (D, 5, True): (Q, 3), (D, 6, True): (Q, 1),
    (D, 10, True): (Q, 1), (D, 7, True): (K, 1), (D, 9, True): (Q, 2),
}

#: 身份精灵图各取自哪一格——这些格不算留出。
_精灵图取材 = {
    (B, 10), (D, 6), (A, 10), (D, 9), (A, 2), (D, 4), (A, 9), (D, 5),
    (B, 7), (C, 4), (B, 6), (B, 11), (B, 8),
}

#: 留出格里认不出（不是认错）的：A 格6 被格9 激活强袭的翅膀盖住半格；
#: D 格7 是右侧的 1 星死亡骑士，没有 `朝左` 模板。
_允许认不出 = {(A, 6), (D, 7)}

_干净棋盘 = (
    sorted(Path("英雄/棋盘+英雄").rglob("*.png"))
    + sorted(Path("用户游戏截图/海王/战斗1-3星").glob("*.png"))
    + sorted(Path("用户游戏截图/天使").glob("*.png"))
    + sorted(Path("用户游戏截图/孙悟空").glob("*.png"))
)


def _帧(后缀: str) -> Image.Image:
    with Image.open(_对齐 / f"ScreenShot_2026-09-29_{后缀}.png") as image:
        return image.convert("RGB")


class 英雄模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()

    def test_模板齐了(self) -> None:
        有 = {(t.hero, t.star) for t in self.detector._templates}
        for 项 in ((Q, 1), (Q, 2), (Q, 3), (K, 1), (K, 2), (K, 3), (J, 1), (J, 2)):
            with self.subTest(项=项):
                self.assertIn(项, 有)

    def test_激活的强袭另成一套(self) -> None:
        self.assertTrue(Path("英雄/强袭/激活/强袭_3星_朝右.png").exists())
        self.assertTrue(Path("英雄/强袭/激活/强袭_3星_朝左.png").exists())

    def test_留出格认得出且不认错(self) -> None:
        for (后缀, 格, 右), (英雄, _) in sorted(_标注.items()):
            if 英雄 == T or (后缀, 格) in _精灵图取材:
                continue
            with self.subTest(截图=后缀, 格=格, 英雄=英雄):
                身份 = self.detector.identify(_帧(后缀), slot_region_for(格, mirrored=右))
                if (后缀, 格) in _允许认不出 and 身份 is None:
                    continue
                self.assertIsNotNone(身份, "认不出")
                self.assertEqual(英雄, 身份.hero)

    def test_天使格不会被认成新英雄(self) -> None:
        for (后缀, 格, 右), (英雄, _) in sorted(_标注.items()):
            if 英雄 != T:
                continue
            with self.subTest(截图=后缀, 格=格):
                身份 = self.detector.identify(_帧(后缀), slot_region_for(格, mirrored=右))
                if 身份 is not None:
                    self.assertNotIn(身份.hero, (Q, K, J))

    def test_左侧的两星天使现在被认成哪吒(self) -> None:
        """既有问题，不是这次引入的——钉住现状。补上 `天使_2星_朝右` 之后这条会红，
        那时改成断言「是天使」。"""
        for 后缀 in (A, B):
            身份 = self.detector.identify(_帧(后缀), slot_region_for(5, mirrored=False))
            self.assertIsNotNone(身份)
            self.assertEqual("哪吒", 身份.hero)

    def test_新精灵图单独拿去比干净棋盘也不会过线(self) -> None:
        窗口 = []
        for 图 in _干净棋盘:
            with Image.open(图) as image:
                rgb = np.asarray(image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS))
            灰 = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            for mirrored in (False, True):
                for 格 in range(12):
                    窗口.append(self.detector._search_window(灰, slot_region_for(格, mirrored=mirrored)))
        for 英雄 in (Q, K, J):
            for path in sorted(Path("英雄", 英雄).rglob("*.png")):
                模板 = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                最高 = max(
                    float(cv2.matchTemplate(窗, 模板, cv2.TM_CCOEFF_NORMED).max())
                    for 窗 in 窗口
                    if 模板.shape[0] <= 窗.shape[0] and 模板.shape[1] <= 窗.shape[1]
                )
                with self.subTest(模板=str(path)):
                    self.assertLess(最高, DEFAULT_MATCH_THRESHOLD, f"最高假阳 {最高:.3f}")


class 右侧实机留档Tests(unittest.TestCase):
    """当队员时的右侧棋盘，取自 2026-09-30 实机留档（程序自己截的帧，598x1116）。"""

    _格 = {
        ("20260930_114010", 7): Q, ("20260930_114010", 8): K, ("20260930_114010", 10): J,
        ("20260930_114559", 6): J,
        ("20260930_115723", 8): J, ("20260930_115723", 10): K,
    }

    def test_右侧的新英雄都认得出(self) -> None:
        detector = HeroDetector.build()
        for (后缀, 格), 英雄 in sorted(self._格.items()):
            with self.subTest(截图=后缀, 格=格):
                with Image.open(_对齐.parent / f"实机留档_{后缀}.png") as image:
                    身份 = detector.identify(
                        image.convert("RGB"), slot_region_for(格, mirrored=True)
                    )
                self.assertIsNotNone(身份)
                self.assertEqual(英雄, 身份.hero, "右侧的妲己曾被认成安妮")


class 星级Tests(unittest.TestCase):
    """星级取材只能从 205809 取：另外三张的整盘偏移估不出来（空台座太少）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = StarDetector.build()

    def test_新英雄都有星级类别(self) -> None:
        有 = {(t.hero, t.star) for t in self.detector._templates}
        for 项 in ((Q, 1), (Q, 2), (Q, 3), (K, 1), (K, 2), (K, 3), (J, 1), (J, 2)):
            with self.subTest(项=项):
                self.assertIn(项, 有)

    def test_留出格要么读对要么读不出(self) -> None:
        """格11（1 星）与格8（2 星）两只妲己没参与取材。**不许读成别的星级**
        ——判错一格星级，那一格会被拿去和别人配对，而合成不可逆。"""
        帧 = _帧(C)
        for 格, 星 in ((11, 1), (8, 2)):
            with self.subTest(格=格):
                结果 = self.detector.identify(帧, 格, mirrored=False)
                if 结果 is not None:
                    self.assertEqual((J, 星), (结果.hero, 结果.star))

    def test_至少读对一个留出格(self) -> None:
        结果 = self.detector.identify(_帧(C), 11, mirrored=False)
        self.assertIsNotNone(结果)
        self.assertEqual((J, 1), (结果.hero, 结果.star))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
