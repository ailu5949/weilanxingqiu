# -*- coding: utf-8 -*-
"""新英雄「天使」入库（2026-08-20）——技能卡、英雄模板、星级取材。

取材是同一天晚上的 31 张实机截图（`用户游戏截图/天使/`，全部 561x1040）：前 20 张
是合作副本（彩虹1层），后 11 张是**个人闯关**（129~138 层）。使用者当队员，所以
天使一直在**右侧棋盘**上（`mirrored=True`），朝向与既有的剑仙、海王、美人鱼一样
记成 `朝左`。个人闯关那批只贡献技能卡——那个模式的棋盘布局不同，本工具不涉及；
但它的**背景是暗色的**，与合作副本完全不同，正好给技能卡留出集添了一维变化。

## 一眼就要知道的两个缺口，别当成已完成

- **4 星整个没有**：31 张截图里一张 4 星天使都没有，所以既没有身份精灵图、
  也没有星级取材。使用者 2026-08-20 拍板「暂时不考虑，反正 4 星后也不能再合成」
  ——**合成那一头确实无所谓**（4 星本来就不可合成），但还有一件事要记着：
  4 星那一格会变成「占用却认不出身份」，而 `runner.SCENERY_UNIDENTIFIED_FRAMES`
  那条兜底（连着 10 帧认不出、且本局没空过 → 当布景，占用与已解锁一起减）
  **恰好会盯上它**：合出来的 4 星落在原本就占用的格上，从来没空过。
  误判方向是安全的一侧（少数一个占用格只会让僵局更难触发），代价是场面被少算
  一格。真要消掉它，补一张含 4 星天使的完整战斗截图即可，那时身份与星级一起补。
- **神明怒火、巨大流星、奥术连奏 各只出现过一屏，没有留出集。** 与「已获得奖励」
  页当初只有一张取材是同一类风险：自比 1.000 什么也证明不了。

## `圣羽加持` 与 `圣羽增持` 只差一个字——这一对是这批素材里唯一真正危险的地方

留一实测（把某张截图自己贡献的天使模板全部剔掉再认那张截图）：正解 0.994~1.000，
而对方 0.955~0.958，**领先只有 +0.036~+0.045**，远低于 `DEFAULT_MIN_MARGIN`
的 0.10。它们能被认出来，靠的**只是** `DEFAULT_HIGH_CONFIDENCE`（0.98）那条并列
出口，也就是说**必须有足够多的样本让实机那一帧几乎逐像素吻合**——所以这两个技能
各留了五张（一张权威 + 四张变体，横跨合作副本与个人闯关两种背景），这不是随手多存
的，是这一对的安全线本身。
第一批只有三张时最差的那一帧是 **0.979**——**已经掉到 0.98 以下**，也就是说那时
再多一种版式就会认不出；补到五张之后最差 0.994。
落进 0.95~0.98 时的结果是**认不出**（走兜底选左一）而不是认错，方向安全，但那时
该做的是再补一张样本，不是调门槛。

## 只有一张样本时，那道领先幅度的闸完全是运气

留一里三个「库里已无同技能模板」的例子说明了这道闸在防什么、又防得多勉强：
奥术连奏 → `剑气强化_剑仙` 0.805（领先 +0.002）、神明怒火 → `熊熊烈火_安妮`
0.817（+0.018），这两个被稳稳拦下；而 **巨大流星 → `巨大浪潮_海王` 0.911，
领先 +0.093——离 0.10 只差 0.007**。三个都没越线纯属侥幸，与「领先门槛防不防得住
取决于库里还剩什么，不是它自己的性质」是同一条。

## 加天使把河掌柜挤掉过一次

`流星坠落_天使` 进库之后，`用户游戏截图/测试/强化面板_无刷新按钮.png` 那张
`河豚盛宴_河掌柜` 从「认得出」变成「认不出」：它本来就只领先次高 0.111，
流星坠落拿到 0.781 之后领先塌到 0.087，低于 0.10 的门槛。
按 `DEFAULT_VARIANT_ROOT` 的既定办法补了一张 `河豚盛宴_河掌柜_无刷新按钮.png`
——**同一技能的多张模板互不竞争**，补样本只抬高正确答案那一侧。
`test_别的英雄的卡不会被天使挤掉` 钉住这件事：**加新英雄必须回头量一遍老英雄**，
库越大近亲越多，这一类挤压只会更频繁。

## 「赐福」会给别的英雄贴上翅膀，那是这批负例里最像的一类

天使的技能（光矢协同、圣灵庇护……）会给受赐福的英雄画一对浅绿翅膀，于是
`020011_087` 的格 7、格 8 是**长着翅膀的剑仙**。它们全部留在负例里——挑裁框时
正是靠它们把「翅膀」这个共用特征压下去的。

## 裁框按「领先量」挑，负例按「占用格」算

三张精灵图的裁框是网格搜出来的，目标是 `min(留出正例) - max(负例)`，不是分数
（美人鱼那一课：往下多裁几行分数会涨，可别的英雄同时涨得更多）。
负例语料 452 个搜索窗：这批截图上 44 个非天使占用格 + `英雄/棋盘+英雄/` 与
`用户游戏截图/海王/战斗1-3星/`（都拍摄于天使进游戏之前，保证一个天使都没有）
的全部 408 格。`identify_board` 只对**占用格**调用，所以选型时按占用格算，
但空格与未解锁格也一并量过——实测三张模板在全部窗上都低于 0.45 的门槛。

## 格位标注：数「格子里有几个图形」，不是数「第几个非空」

与海王那次一字不差：格位是把格子边界画在放大图上、只数落在框里的那几个数出来的。
天使的光环与翅膀会往上溢出到上一格（`020011_087` 格 3 的第三个天使，头顶就露在
格 1 里），在裁好的小图上数必错。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import DEFAULT_MATCH_THRESHOLD, HeroDetector
from wechat_helper.star_detector import StarDetector
from wechat_helper.upgrade_detector import UpgradeCardDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_截图目录 = Path("用户游戏截图/天使")


def _截图(后缀: str) -> Path:
    return _截图目录 / f"ScreenShot_2026-08-20_{后缀}.png"


#: 天使的十个技能。逐张核对过卡面立绘都是天使；神圣契约是「大招」那一版
#: （橙色标题条），标题条一样参与比对，不需要为它另开一路。
_技能 = (
    "圣羽加持", "圣羽增持", "光矢协同", "圣灵庇护", "神明怒火",
    "流星坠落", "神圣契约", "陨星刻印", "巨大流星", "奥术连奏",
)

#: 只出现过一屏、因而**没有留出集**的三个技能。
_无留出的技能 = ("神明怒火", "巨大流星", "奥术连奏")

#: (截图后缀, 卡位) -> 技能名。卡位 0/1/2 = 左/中/右。
#: 这里只列**没有**用来建权威模板的那些，所以每一条都是真留出。
_卡片留出 = {
    ("020843_049", 2): "圣羽加持",
    ("021037_588", 0): "圣羽加持",
    ("025153_855", 0): "圣羽加持",
    ("030531_182", 1): "圣羽加持",
    ("021037_588", 2): "圣羽增持",
    ("021250_209", 2): "圣羽增持",
    ("023732_732", 0): "圣羽增持",
    ("025153_855", 1): "圣羽增持",
    ("021358_195", 0): "光矢协同",
    ("030600_204", 0): "光矢协同",
    ("021358_195", 1): "圣灵庇护",
    ("024843_225", 0): "圣灵庇护",
    ("021439_081", 1): "神圣契约",
    ("025523_880", 0): "神圣契约",
    ("030415_877", 2): "神圣契约",
    ("024843_225", 2): "流星坠落",
    ("030415_877", 1): "流星坠落",
    ("030600_204", 2): "流星坠落",
    ("023946_769", 2): "陨星刻印",
    ("025523_880", 2): "陨星刻印",
}

#: (截图后缀, 格位) -> 星级。全部在右侧棋盘上。
_天使格 = {
    ("015714_542", 5): 1, ("015714_542", 9): 1,
    ("015736_910", 5): 1, ("015736_910", 9): 2,
    ("015741_622", 5): 1, ("015741_622", 9): 2,
    ("020003_803", 2): 1, ("020003_803", 3): 3,
    ("020011_087", 2): 1, ("020011_087", 3): 3,
    ("020918_337", 5): 1, ("020918_337", 6): 2, ("020918_337", 8): 2,
    ("021013_554", 8): 2,
    ("021025_729", 8): 2,
}

#: 这些格子建了模板（身份或星级），因此不算留出。
_建过模板 = {
    ("015714_542", 5), ("015736_910", 5), ("020918_337", 5),
    ("015736_910", 9), ("021013_554", 8), ("021025_729", 8),
    ("020003_803", 3),
}

#: 同几张截图上**不是**天使的占用格。剑仙身上那对浅绿翅膀是天使的「赐福」特效，
#: 不是天使本身——这是这批负例里最像的一类，一个都不许拿掉。
_非天使格 = {
    ("015714_542", 3), ("015714_542", 4), ("015714_542", 6), ("015714_542", 7),
    ("015714_542", 8), ("015714_542", 10),
    ("015736_910", 3), ("015736_910", 4), ("015736_910", 6), ("015736_910", 7),
    ("015736_910", 8),
    ("015741_622", 3), ("015741_622", 4), ("015741_622", 6), ("015741_622", 7),
    ("015741_622", 8),
    ("020003_803", 4), ("020003_803", 5), ("020003_803", 6), ("020003_803", 7),
    ("020003_803", 8), ("020003_803", 10),
    ("020011_087", 4), ("020011_087", 5), ("020011_087", 6), ("020011_087", 7),
    ("020011_087", 8), ("020011_087", 10),
    ("020918_337", 4), ("020918_337", 10),
    ("021013_554", 2), ("021013_554", 3), ("021013_554", 4), ("021013_554", 6),
    ("021013_554", 9), ("021013_554", 10), ("021013_554", 11),
    ("021025_729", 2), ("021025_729", 3), ("021025_729", 4), ("021025_729", 6),
    ("021025_729", 9), ("021025_729", 10), ("021025_729", 11),
}

#: 天使进游戏之前的两批棋盘，保证一个天使都没有。
_干净棋盘 = sorted(Path("英雄/棋盘+英雄").rglob("*.png")) + sorted(
    Path("用户游戏截图/海王/战斗1-3星").glob("*.png")
)


def _帧(path: Path) -> Image.Image:
    """按运行时的方式加载：缩到参考尺度 598x1116（这批截图是 561x1040）。"""
    with Image.open(path) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


class 技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_十个技能都有模板(self) -> None:
        有 = {t.skill_name for t in self.detector._templates if t.hero_name == "天使"}
        # **「这几个在」，不是「只有这几个」**——2026-08-31 加了 `战神化身_天使`，
        # 写成 assertEqual 的话补一个技能就红，而那是这条测试想要的方向。
        self.assertLessEqual(set(_技能), 有)

    def test_留出截图上认得出(self) -> None:
        """**都不是**建权威模板的那一张。`_无留出的技能` 那三个各只有一屏，进不了这一条。"""
        for (后缀, 卡位), 技能 in sorted(_卡片留出.items()):
            with self.subTest(技能=技能, 截图=后缀, 卡位=卡位):
                命中 = [c for c in self.detector.detect(_帧(_截图(后缀))) if c.card_index == 卡位]
                self.assertTrue(命中, f"{技能} 认不出")
                self.assertEqual(技能, 命中[0].skill_name)
                self.assertEqual("天使", 命中[0].hero_name)

    def test_只出现过一屏的两个技能在这里点名(self) -> None:
        """钉的是「这两个还没有留出集」这件事本身，别让它悄悄从文档里掉出去。

        补第二屏之后，把它挪进 `_卡片留出` 再删掉这里的名字——那时这条会红，
        逼着人回来改，而不是留着一句过时的话。
        """
        for 技能 in _无留出的技能:
            with self.subTest(技能=技能):
                self.assertNotIn(技能, set(_卡片留出.values()))

    def test_圣羽加持与圣羽增持各有五张样本(self) -> None:
        """只差一个字的一对，领先幅度那道闸对它们不起作用（实测 +0.036~+0.045）。

        它们靠的是「几乎逐像素吻合」那条并列出口（`DEFAULT_HIGH_CONFIDENCE` = 0.98），
        而那要求样本够多：只有三张时最差的一帧是 **0.979**——已经掉到线下。
        补到五张（横跨合作副本与个人闯关两种背景）之后最差 0.994。
        掉回三张时这条会红，那正是该补图而不是调门槛的时刻。
        """
        for 技能 in ("圣羽加持", "圣羽增持"):
            with self.subTest(技能=技能):
                张数 = sum(
                    1
                    for t in self.detector._templates
                    if (t.skill_name, t.hero_name) == (技能, "天使")
                )
                self.assertGreaterEqual(张数, 5, "样本太少，这一对会互相顶掉")

    def test_天使的卡不会被认成别的英雄(self) -> None:
        """23 张选卡截图，天使那些必须只出现在 `_技能` 里。"""
        for path in sorted(_截图目录.glob("*.png")):
            for card in self.detector.detect(_帧(path)):
                if card.hero_name == "天使":
                    self.assertIn(card.skill_name, _技能)

    def test_别的英雄的卡不会被天使挤掉(self) -> None:
        """加新英雄必须回头量一遍老英雄——`河豚盛宴` 就这么被挤掉过一次。

        领先幅度那道闸是相对的：库里多一个近亲，老技能的余量就少一分。
        这里逐张核对那些已知会被挤到边上的卡。
        """
        for 路径, 期望 in (
            (
                "用户游戏截图/测试/强化面板_无刷新按钮.png",
                {0: ("冰核变大", "雪姬"), 2: ("河豚盛宴", "河掌柜")},
            ),
            (
                "用户游戏截图/测试/强化面板_呼啸而至.png",
                {0: ("身强体壮", "安妮"), 1: ("呼啸而至", "暴风"), 2: ("大力熊掌", "安妮")},
            ),
        ):
            with self.subTest(截图=Path(路径).name):
                实得 = {
                    c.card_index: (c.skill_name, c.hero_name)
                    for c in self.detector.detect(_帧(Path(路径)))
                }
                # **「不许被挤掉」是子集关系，不是相等。** 后来补的模板让原本
                # 认不出的卡也认出来了（2026-08-28 的 `分裂河豚_河掌柜`），
                # 那是这条测试**想要**的方向，不该由它来拦。要拦的是「原来认得
                # 出的现在认不出了」或者「认成了别人」。
                for 卡位, 应是 in 期望.items():
                    self.assertIn(卡位, 实得, f"第 {卡位} 张被挤掉了")
                    self.assertEqual(应是, 实得[卡位])


class 英雄模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()

    def test_有一二三星没有四星(self) -> None:
        """4 星缺得明明白白——拿到含 4 星天使的整帧时，这条会红。"""
        # **按 `mirrored` 过滤**：镜像补出来的不是取材，数进去会让这条断言失真
        # （2026-10-06 加补缺机制时当场红过一次）。
        星级 = sorted(
            t.star for t in self.detector._templates if t.hero == "天使" and not t.mirrored
        )
        # 12-13 补了两张 3 星姿态（幻天使/粉发天使），所以按「有哪几种星级」比。
        self.assertEqual([1, 2, 3], sorted(set(星级)))

    def test_每一格天使都认得出(self) -> None:
        """含建模板的那几格；留出格另有下面一条单独钉。"""
        for (后缀, 格), 星 in sorted(_天使格.items()):
            with self.subTest(截图=后缀, 格=格, 星=星):
                身份 = self.detector.identify(_帧(_截图(后缀)), slot_region_for(格, mirrored=True))
                self.assertIsNotNone(身份, "认不出")
                self.assertEqual("天使", 身份.hero)

    def test_留出格也认得出(self) -> None:
        留出 = [k for k in _天使格 if k not in _建过模板]
        self.assertGreaterEqual(len(留出), 6, "留出格太少，这条就证明不了什么")
        for 后缀, 格 in sorted(留出):
            with self.subTest(截图=后缀, 格=格):
                身份 = self.detector.identify(_帧(_截图(后缀)), slot_region_for(格, mirrored=True))
                self.assertIsNotNone(身份)
                self.assertEqual("天使", 身份.hero)

    def test_长着赐福翅膀的剑仙不会被认成天使(self) -> None:
        """同几张截图上的非天使占用格——这批负例里最像的一类。"""
        for 后缀, 格 in sorted(_非天使格):
            with self.subTest(截图=后缀, 格=格):
                身份 = self.detector.identify(_帧(_截图(后缀)), slot_region_for(格, mirrored=True))
                if 身份 is not None:
                    self.assertNotEqual("天使", 身份.hero)

    def test_天使进游戏之前的棋盘不会出现天使(self) -> None:
        """负例语料拍摄于天使进游戏之前，保证干净；12 格全扫，不只扫占用格。"""
        for path in _干净棋盘:
            frame = _帧(path)
            for mirrored in (False, True):
                for 格 in range(12):
                    身份 = self.detector.identify(frame, slot_region_for(格, mirrored=mirrored))
                    if 身份 is not None:
                        self.assertNotEqual("天使", 身份.hero, f"{path.name} 格{格}")

    def test_三张精灵图单独拿去比干净棋盘也不会过线(self) -> None:
        """上一条问的是「谁赢」，这一条问的是「够不够得着门槛」。

        两者不是一回事：只要别的英雄分更高，一张分数 0.9 的坏模板也能藏在
        上一条后面——直到哪天它遇上一个别人都认不出的格子。
        """
        import cv2
        import numpy as np

        for path in sorted(Path("英雄/天使").glob("*.png")):
            模板 = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            最高 = 0.0
            for 图 in _干净棋盘:
                灰 = cv2.cvtColor(np.asarray(_帧(图)), cv2.COLOR_RGB2GRAY)
                for mirrored in (False, True):
                    for 格 in range(12):
                        窗 = self.detector._search_window(
                            灰, slot_region_for(格, mirrored=mirrored)
                        )
                        if 模板.shape[0] > 窗.shape[0] or 模板.shape[1] > 窗.shape[1]:
                            continue
                        最高 = max(
                            最高,
                            float(cv2.matchTemplate(窗, 模板, cv2.TM_CCOEFF_NORMED).max()),
                        )
            with self.subTest(模板=path.name):
                self.assertLess(最高, DEFAULT_MATCH_THRESHOLD, f"最高假阳 {最高:.3f}")


class 星级Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = StarDetector.build()

    @staticmethod
    def _原帧(后缀: str) -> Image.Image:
        """星级识别自己会缩到参考尺度（`_to_gray`），所以这里喂原图。"""
        with Image.open(_截图(后缀)) as image:
            return image.convert("RGB")

    def test_留出格的星级读得对(self) -> None:
        """`020918_337` 格 6 例外：合成动画那圈黄光糊在脸上，判「未知」。

        判未知是安全的（`mergeable` 跳过星级未知的格），所以这里只要求
        「要么判对、要么判未知」，**不许判成别的星级**——判错一格星级，
        那一格会被拿去和别人配对，而合成不可逆。
        """
        留出 = [k for k in _天使格 if k not in _建过模板]
        判对 = 0
        for 后缀, 格 in sorted(留出):
            星 = _天使格[(后缀, 格)]
            with self.subTest(截图=后缀, 格=格, 星=星):
                结果 = self.detector.identify(self._原帧(后缀), 格, mirrored=True)
                if 结果 is None:
                    continue
                self.assertEqual(("天使", 星), (结果.hero, 结果.star))
                判对 += 1
        self.assertGreaterEqual(判对, len(留出) - 1, "认不出的格子多了一个，回去看素材")

    def test_非天使格不会被读成天使(self) -> None:
        for 后缀, 格 in sorted(_非天使格):
            with self.subTest(截图=后缀, 格=格):
                结果 = self.detector.identify(self._原帧(后缀), 格, mirrored=True)
                if 结果 is not None:
                    self.assertNotEqual("天使", 结果.hero)

    def test_一到三星的天使不会被读成四星(self) -> None:
        """4 星既没有精灵图也没有取材，所以现在**不该**存在这个类别。

        它一旦被合成出来（比如日后补了手工精灵图），这条就会逼着人先想清楚：
        3 星被读成 4 星的那一格从此不再参与合成，而日志上只写「没有可合的一对」。
        """
        类别 = {(t.hero, t.star) for t in self.detector._templates}
        self.assertNotIn(("天使", 4), 类别)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
