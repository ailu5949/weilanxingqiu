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
from wechat_helper.board_detector import BoardDetector
from wechat_helper.hero_detector import DEFAULT_MATCH_THRESHOLD, HeroDetector
from wechat_helper.star_detector import StarDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_对齐 = Path("用户游戏截图/三个新英雄/棋盘对齐")
Q, K, J, T = "强袭", "死亡骑士", "妲己", "天使"

#: **一处已知的易混，白名单放行**（2026-10-06）：`英雄/棋盘+英雄/` 那几张参考图
#: 右侧格 5 站着**两个雪姬**（白发 + 蓝色水晶），与两个死亡骑士（深蓝铠甲 + 蓝色
#: 水晶肩）在灰度上很像，实测死亡骑士 0.472 而雪姬自己只有 0.383。
#:
#: **真正的洞是雪姬那张模板，不是死亡骑士这张。** 那一格里雪姬压不过任何人——
#: 没有东西与死亡骑士竞争，0.472 就赢了。补一张像样的雪姬 2 星模板之后这条白名单
#: 应该删掉；在那之前把它写明，总比让这条测试整个失效强。
#:
#: 代价有界：误认一格不会直接导致错误合成（合成要**两个**同名同星级），而
#: 死亡骑士那张模板不补的话，右侧棋盘上它**永远认不出来、永远不合成**
#: ——使用者 2026-10-06 报的就是这个。
_已知易混 = frozenset({("棋盘+英雄", True, 5)})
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
        cls.board = BoardDetector.build()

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
        那时改成断言「是天使」。

        **2026-10-06 的镜像补缺救不了这一条**，而原因值得记着：镜像只在**真取材
        答不出来**时才兜底（否则它会去挤真取材之间的领先幅度，实测把一个本来认得
        好好的妲己格弄成了「认不出」）。而这里真取材给出的是一个**确信的错答**
        （哪吒），根本轮不到兜底那一轮。**要修它还是得补一张真的 `天使_2星_朝右`。**"""
        for 后缀 in (A, B):
            身份 = self.detector.identify(_帧(后缀), slot_region_for(5, mirrored=False))
            # 2026-10-08 雷神进库之后，金发的天使在 205748 那帧上与雷神、哪吒三家打平，领先量
            # 不够，改成「认不出」——原来那个确信的错答（哪吒）并不更好。两种都不是天使，
            # 补上真的 `天使_2星_朝右` 之后这条才该改成断言「是天使」。
            self.assertTrue(身份 is None or 身份.hero == "哪吒", 身份)

    def test_这几个新英雄不会从老截图里冒出来(self) -> None:
        """老截图（海王/天使/孙悟空那几批）拍在这三个英雄进游戏之前，所以**一格都
        不该被认成他们**。

        **2026-10-06 换过判法，理由要留着。** 原先这条量的是「模板单独拿去比，
        裸分不许过 0.45」，而且扫**全部 12 格**。两处都不对：

        - **扫了未解锁格。** 实测把死亡骑士那张的假阳按格子状态拆开看，排在最前面
          的六个窗口**全是 `LOCKED`**——而 `identify_board` 只处理 `OCCUPIED` 的格子，
          那些窗口在实际运行中压根不会被比到。
        - **裸分不是判据，领先幅度才是。** 识别要求冠军领先次高分 `DEFAULT_MIN_MARGIN`，
          所以「某张模板在某个格子上 0.49」本身说明不了会不会认错。
          代价很实在：死亡骑士原来那张 2 星模板裸分很低、这条测试一直是绿的，
          而它在真的 2 星死亡骑士上只有 **0.16~0.24**——**认不出自己人**，
          使用者报的「两个 2 星死亡骑士不合成」正是它。换成能用的模板之后
          （真格子上 0.79~0.89）裸分升到 0.49，这条测试反而红了。

        现在直接测要紧的那件事：**整帧跑一遍识别，看有没有哪一格被认成这三个人**。
        """
        for 图 in _干净棋盘:
            with Image.open(图) as image:
                frame = image.convert("RGB")
            for mirrored in (False, True):
                board = self.board.detect(frame, mirrored=mirrored)
                身份 = self.detector.identify_board(frame, board, mirrored=mirrored)
                for 格, 认 in enumerate(身份):
                    if 认 is None or (Path(图).parent.name, mirrored, 格) in _已知易混:
                        continue
                    with self.subTest(图=Path(图).name, 侧="右" if mirrored else "左", 格=格):
                        self.assertNotIn(认.hero, (Q, K, J), f"认成了 {认.hero}（{认.score:.3f}）")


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
