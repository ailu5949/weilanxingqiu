# -*- coding: utf-8 -*-
"""新英雄「孙悟空」（战士）入库（2026-09-11）——技能卡、英雄模板、星级取材。

取材是 2026-09-09 的 31 张实机截图（`用户游戏截图/孙悟空/ScreenShot_*`，全部
563x1043），外加三张同一天的**实机留档**（`实机留档_*`，598x1116，原先躺在
`cache/待处理/技能卡认不出/`——`cache/` 不进版本库，所以挪过来）。

- 选卡截图 22 张：合作副本（彩虹7层、彩虹1层、第10层）与**个人闯关**（第34层）
  两种背景，技能卡的留出集因此横跨两种底色；
- 战斗截图 8 张：合作副本两局（彩虹1层 14:19~14:23、第10层 14:29~14:31）。
  孙悟空一直在**右侧棋盘**上（`mirrored=True`），朝向与天使、剑仙一样记成 `朝左`。
  **身份与星级的模板只从彩虹1层那一局取，第10层那一局整个当留出**——两局背景
  完全不同（紫色星空 vs 冰雪地图），留出集里变的正是「背景」这一维；
- 另有三张单卡浮窗（`猴子猴孙`、`定海神珍`），见下文「没做的」。

## 一眼就要知道的缺口，别当成已完成

- **4 星整个没有**：一张 4 星孙悟空都没有，身份精灵图与星级取材都缺。与天使那次
  一字不差：合成那一头无所谓（4 星本来就不可合成），但 4 星那一格会变成「占用却
  认不出身份」，被 `runner.SCENERY_UNIDENTIFIED_FRAMES` 那条兜底当成布景，
  场面少算一格。`--check` 会点名「星级模板还缺 孙悟空4星」。
- **翻江倒海、应物随心、大闹天宫 各只出现过一屏，没有留出集。** 自比 1.000 什么
  也证明不了。

## 3 星的第三个小猴在上一格里

1/2 星是一个／两个并排的小猴；**3 星是前排两个 + 后排正中一个**，而孙悟空头顶的
翎子与金箍棒比别的英雄高，后排那个整个露在**上一格**的下半截里（格 3 的第三个
小猴在格 1、格 4 的在格 2）。格位是把格子边界画在放大图上、按「前排几个」数的，
在裁好的小图上数必错——格 2 那对 2 星小猴下面露出来的第三个脑袋，是格 4 的。

## 留一：剔掉自己的模板，孙悟空的卡一律「认不出」而不是认错

最近的一次是 `棍舞乾坤` → `巨灵乾坤_哪吒` 0.878、领先 +0.058，被领先幅度那道闸
拦下；`万化随形` → `万化分身_哪吒` 0.861（+0.038）次之。两对都是**同两个字**
（乾坤、万化），与天使那次 `圣羽加持`／`圣羽增持` 同一类风险，但这两对差的是
两个字，留出集上正解 0.998~1.000、领先对方 ≥ +0.121，余量够。

## 没做的：三张单卡浮窗

`猴子猴孙`、`定海神珍` 是选卡面板底下那几个紫色徽标（`猴子猴孙(1/3)`……）集满之后
弹出来的单卡浮窗。它不是强化选卡页（没有「请选择」、没有刷新），现在认成 UNKNOWN。
**它会不会自己消失、要不要点，手上没有证据**，所以没有接——那是一次页面签名 +
引擎接线，不是素材。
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

_截图目录 = Path("用户游戏截图/孙悟空")
_英雄 = "孙悟空"


def _截图(后缀: str) -> Path:
    if 后缀.startswith("2026"):
        return _截图目录 / f"实机留档_{后缀}.png"
    return _截图目录 / f"ScreenShot_2026-09-09_{后缀}.png"


#: 孙悟空的十个技能。逐张核对过卡面立绘都是孙悟空；大闹天宫是「大招」那一版
#: （橙色标题条），标题条一样参与比对。
_技能 = (
    "天地倾", "棍舞乾坤", "万化随形", "翻江倒海", "战意升腾",
    "化身仗势", "江海翻", "应物随心", "大闹天宫", "称心如意",
)

#: 只出现过一屏、因而**没有留出集**的三个技能。
_无留出的技能 = ("翻江倒海", "应物随心", "大闹天宫")

#: (截图后缀, 卡位) -> 技能名。卡位 0/1/2 = 左/中/右。
#: 只列**没有**用来建权威模板的那些，所以每一条都是真留出。
_卡片留出 = {
    ("142834_712", 2): "天地倾",
    ("144244_803", 1): "天地倾",
    ("20260909_082103", 2): "天地倾",
    ("082356_387", 1): "棍舞乾坤",
    ("142809_259", 1): "棍舞乾坤",
    ("143632_862", 1): "棍舞乾坤",
    ("143831_119", 2): "棍舞乾坤",
    ("142722_075", 1): "万化随形",
    ("143448_083", 1): "万化随形",
    ("143632_862", 0): "万化随形",
    ("144232_939", 2): "万化随形",
    ("144244_803", 2): "战意升腾",
    ("142935_563", 0): "化身仗势",
    ("143654_563", 2): "化身仗势",
    ("142809_259", 2): "江海翻",
    ("143959_489", 0): "江海翻",
    ("20260909_081953", 0): "江海翻",
    ("20260909_082047", 0): "称心如意",
}

#: (截图后缀, 格位) -> 星级。全部在右侧棋盘上。
_悟空格 = {
    ("141944_824", 9): 1,
    ("141957_234", 9): 1, ("141957_234", 10): 1,
    ("142211_549", 3): 3, ("142211_549", 9): 1,
    ("142227_306", 2): 2, ("142227_306", 3): 3, ("142227_306", 9): 1,
    ("142308_765", 2): 2, ("142308_765", 3): 3, ("142308_765", 4): 3, ("142308_765", 9): 1,
    ("142909_769", 8): 1, ("142909_769", 10): 2,
    ("142914_970", 4): 3, ("142914_970", 8): 1, ("142914_970", 10): 2,
    ("143107_075", 4): 3, ("143107_075", 8): 1, ("143107_075", 10): 2,
}

#: 第10层那一局——**建模板一格都没从这里取**，整局是留出集。
_第十层 = ("142909_769", "142914_970", "143107_075")

#: 同几张截图上**不是**孙悟空的右侧占用格（海王、雪姬、天使）。左侧整块都不是。
_非悟空格 = {
    ("141944_824", 5), ("141944_824", 6),
    ("141957_234", 4), ("141957_234", 5), ("141957_234", 6), ("141957_234", 7),
    ("141957_234", 8),
    ("142211_549", 2), ("142211_549", 4), ("142211_549", 5), ("142211_549", 6),
    ("142211_549", 7), ("142211_549", 8), ("142211_549", 10),
    ("142227_306", 4), ("142227_306", 6), ("142227_306", 7), ("142227_306", 8),
    ("142227_306", 10),
    ("142308_765", 6), ("142308_765", 7), ("142308_765", 8),
    ("142909_769", 5), ("142909_769", 6), ("142909_769", 7),
    ("142914_970", 5), ("142914_970", 6), ("142914_970", 7),
    ("143107_075", 5), ("143107_075", 6), ("143107_075", 7),
}

#: 孙悟空进游戏之前的几批棋盘，保证一个孙悟空都没有。
_干净棋盘 = (
    sorted(Path("英雄/棋盘+英雄").rglob("*.png"))
    + sorted(Path("用户游戏截图/海王/战斗1-3星").glob("*.png"))
    + sorted(Path("用户游戏截图/天使").glob("*.png"))
)


def _帧(path: Path) -> Image.Image:
    """按运行时的方式加载：缩到参考尺度 598x1116（这批截图是 563x1043）。"""
    with Image.open(path) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


def _建过模板的格() -> set[tuple[str, int]]:
    """身份精灵图与星级取材各自取自哪一格。**从素材本身反查**，不手抄——
    手抄一份的话，改了取材而忘了改这里，留出集就悄悄混进了取材格。"""
    import json

    格 = set()
    for entry in json.loads(Path("config/星级模板取材.json").read_text(encoding="utf-8")):
        if entry["英雄"] == _英雄:
            格.add((Path(entry["取材截图"]).stem[22:], entry["格位"]))
    格 |= _精灵图取材
    return 格


#: 三张身份精灵图各取自哪一格（全部来自彩虹1层那一局）：
#: 1 星 = `141957_234` 格 10（32x24，只取脸与身子、不带金箍棒——棒子每一帧的姿势
#: 都不一样：横握、竖握、斜劈），2 星 = `142308_765` 格 2（37x28），
#: 3 星 = `142227_306` 格 3（37x26）。
_精灵图取材 = {("141957_234", 10), ("142308_765", 2), ("142227_306", 3)}

#: 身份精灵图认不出、要靠星级那条联合判定兜底的格。
#:
#: `142211_549` 格 9 那个 1 星小猴是**斜劈**的姿势，金箍棒整根横过脸，而 1 星
#: 精灵图正是按「脸」挑的。它返回的是「认不出」而不是认错，运行时
#: `StarDetector.detect_board` 对身份认不出的占用格走 `identify` 联合判定，
#: 那条路把它读成 1 星孙悟空（见 `星级Tests.test_身份认不出的那一格星级照样读得出`）。
#: 为它把 1 星的裁框放宽，代价是在别的英雄身上假阳：实测带棒子的裁框在
#: 1214 个真实占用负例上最高 0.50~0.54，越过 0.45 的门槛。
_身份认不出的格 = {("142211_549", 9)}


class 技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_十个技能都有模板(self) -> None:
        有 = {t.skill_name for t in self.detector._templates if t.hero_name == _英雄}
        self.assertLessEqual(set(_技能), 有)

    def test_留出截图上认得出(self) -> None:
        for (后缀, 卡位), 技能 in sorted(_卡片留出.items()):
            with self.subTest(技能=技能, 截图=后缀, 卡位=卡位):
                命中 = [c for c in self.detector.detect(_帧(_截图(后缀))) if c.card_index == 卡位]
                self.assertTrue(命中, f"{技能} 认不出")
                self.assertEqual((技能, _英雄), (命中[0].skill_name, 命中[0].hero_name))

    def test_留出里有两种背景(self) -> None:
        """合作副本与个人闯关（第34层，14:34 之后那批）底色完全不同。只在一种
        背景上验过的话，另一种上认不认得出就是没验过。"""
        个人闯关 = {"143448_083", "143632_862", "143654_563", "143831_119",
                    "143959_489", "144232_939", "144244_803"}
        后缀 = {s for s, _ in _卡片留出}
        self.assertTrue(后缀 & 个人闯关)
        self.assertTrue(后缀 - 个人闯关)

    def test_只出现过一屏的技能在这里点名(self) -> None:
        """补第二屏之后把它挪进 `_卡片留出` 再删掉这里的名字——那时这条会红。"""
        for 技能 in _无留出的技能:
            with self.subTest(技能=技能):
                self.assertNotIn(技能, set(_卡片留出.values()))

    def test_孙悟空的卡不会被认成别的技能(self) -> None:
        for path in sorted(_截图目录.glob("*.png")):
            for card in self.detector.detect(_帧(path)):
                if card.hero_name == _英雄:
                    self.assertIn(card.skill_name, _技能)

    def test_同屏别家的卡不会被孙悟空挤掉(self) -> None:
        """加新英雄必须回头量一遍老英雄——`河豚盛宴` 被天使挤掉过一次。

        这几屏上与孙悟空同框的别家卡，入库前就认得出；入库后必须照旧。
        `乾坤`、`万化` 两对是哪吒的近亲，所以特意留着哪吒没出现的这几屏也照查。
        """
        for 后缀, 期望 in (
            ("082356_387", {2: ("史前巨物", "海王")}),
            ("141932_301", {0: ("冰霜核心", "雪姬"), 1: ("冰核变大", "雪姬")}),
            ("142004_705", {0: ("圣灵庇护", "天使"), 2: ("冰核爆炸", "雪姬")}),
            ("142238_831", {0: ("职业控制", "雪姬"), 1: ("海洋护盾", "海王")}),
            ("142403_811", {0: ("流星坠落", "天使")}),
            ("142722_075", {0: ("巨大浪潮", "海王"), 2: ("以一当十", "海王")}),
            ("142823_863", {0: ("职业控制", "雪姬"), 1: ("神圣契约", "天使")}),
            ("142935_563", {1: ("战神化身", "天使"), 2: ("冰雪凤鸣", "雪姬")}),
            ("20260909_081953", {1: ("冰核爆炸", "雪姬"), 2: ("鲸吞天下", "海王")}),
        ):
            with self.subTest(截图=后缀):
                实得 = {
                    c.card_index: (c.skill_name, c.hero_name)
                    for c in self.detector.detect(_帧(_截图(后缀)))
                }
                for 卡位, 应是 in 期望.items():
                    self.assertIn(卡位, 实得, f"第 {卡位} 张被挤掉了")
                    self.assertEqual(应是, 实得[卡位])


class 英雄模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()

    def test_有一二三星没有四星(self) -> None:
        """4 星缺得明明白白——拿到含 4 星孙悟空的整帧时，这条会红。"""
        # **按 `mirrored` 过滤**：镜像补出来的不是取材。
        星级 = sorted(
            t.star for t in self.detector._templates if t.hero == _英雄 and not t.mirrored
        )
        self.assertEqual([1, 2, 3], 星级)

    def test_每一格孙悟空都认得出(self) -> None:
        """`_身份认不出的格` 例外，但那一格也**只许认不出、不许认错**。"""
        for (后缀, 格), 星 in sorted(_悟空格.items()):
            with self.subTest(截图=后缀, 格=格, 星=星):
                身份 = self.detector.identify(_帧(_截图(后缀)), slot_region_for(格, mirrored=True))
                if (后缀, 格) in _身份认不出的格:
                    if 身份 is not None:
                        self.assertEqual(_英雄, 身份.hero)
                    continue
                self.assertIsNotNone(身份, "认不出")
                self.assertEqual(_英雄, 身份.hero)

    def test_入库前一星孙悟空会被认成安妮(self) -> None:
        """钉住「为什么 1 星那张精灵图非有不可」：只留 2、3 星两张的话，第10层那一局
        的两个 1 星小猴被认成**安妮**（0.516 / 0.540）——认错，不是认不出，而错的
        身份会直接拿去配对。这条把 1 星精灵图拿掉再认一遍，确认前提仍然成立（被认成
        安妮），再确认有它在时是孙悟空。前提哪天不成立了，这条会红，回来重看。"""
        无一星 = HeroDetector(
            templates=tuple(
                t for t in self.detector._templates if not (t.hero == _英雄 and t.star == 1)
            )
        )
        for 后缀, 格 in (("142909_769", 8), ("142914_970", 8)):
            with self.subTest(截图=后缀, 格=格):
                frame = _帧(_截图(后缀))
                槽 = slot_region_for(格, mirrored=True)
                没有 = 无一星.identify(frame, 槽)
                self.assertIsNotNone(没有)
                self.assertEqual("安妮", 没有.hero, "这条的前提变了，回来重看注释")
                self.assertEqual(_英雄, self.detector.identify(frame, 槽).hero)

    def test_第十层那一局全是留出(self) -> None:
        """建模板一格都没从这一局取（见 `_精灵图取材` 与星级取材清单）。"""
        建过 = _建过模板的格()
        for 后缀 in _第十层:
            self.assertFalse({s for s, _ in 建过} & {后缀}, f"{后缀} 被拿去建模板了")

    def test_非悟空格不会被认成孙悟空(self) -> None:
        for 后缀, 格 in sorted(_非悟空格):
            with self.subTest(截图=后缀, 格=格):
                身份 = self.detector.identify(_帧(_截图(后缀)), slot_region_for(格, mirrored=True))
                if 身份 is not None:
                    self.assertNotEqual(_英雄, 身份.hero)

    def test_左侧棋盘一格孙悟空都没有(self) -> None:
        for 后缀 in sorted({s for s, _ in _悟空格}):
            frame = _帧(_截图(后缀))
            for 格 in range(12):
                with self.subTest(截图=后缀, 格=格):
                    身份 = self.detector.identify(frame, slot_region_for(格, mirrored=False))
                    if 身份 is not None:
                        self.assertNotEqual(_英雄, 身份.hero)

    def test_孙悟空进游戏之前的棋盘不会出现孙悟空(self) -> None:
        for path in _干净棋盘:
            frame = _帧(path)
            for mirrored in (False, True):
                for 格 in range(12):
                    身份 = self.detector.identify(frame, slot_region_for(格, mirrored=mirrored))
                    if 身份 is not None:
                        self.assertNotEqual(_英雄, 身份.hero, f"{path.name} 格{格}")

    def test_三张精灵图单独拿去比干净棋盘也不会过线(self) -> None:
        """上一条问的是「谁赢」，这一条问的是「够不够得着门槛」。"""
        import cv2
        import numpy as np

        for path in sorted(Path("英雄/孙悟空").glob("*.png")):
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
        """只要求「要么判对、要么判未知」，**不许判成别的星级**——判错一格星级，
        那一格会被拿去和别人配对，而合成不可逆。认不出的最多容一格。"""
        建过 = _建过模板的格()
        留出 = [k for k in _悟空格 if k not in 建过]
        self.assertGreaterEqual(len(留出), 10, "留出格太少，这条就证明不了什么")
        判对 = 0
        for 后缀, 格 in sorted(留出):
            星 = _悟空格[(后缀, 格)]
            with self.subTest(截图=后缀, 格=格, 星=星):
                结果 = self.detector.identify(self._原帧(后缀), 格, mirrored=True)
                if 结果 is None:
                    continue
                self.assertEqual((_英雄, 星), (结果.hero, 结果.star))
                判对 += 1
        self.assertGreaterEqual(判对, len(留出) - 1, "认不出的格子多了，回去看素材")

    def test_身份认不出的那一格星级照样读得出(self) -> None:
        """运行时的兜底路径：身份认不出的占用格走联合判定。"""
        for 后缀, 格 in sorted(_身份认不出的格):
            with self.subTest(截图=后缀, 格=格):
                结果 = self.detector.identify(self._原帧(后缀), 格, mirrored=True)
                self.assertIsNotNone(结果)
                self.assertEqual((_英雄, _悟空格[(后缀, 格)]), (结果.hero, 结果.star))

    def test_非悟空格不会被读成孙悟空(self) -> None:
        for 后缀, 格 in sorted(_非悟空格):
            with self.subTest(截图=后缀, 格=格):
                结果 = self.detector.identify(self._原帧(后缀), 格, mirrored=True)
                if 结果 is not None:
                    self.assertNotEqual(_英雄, 结果.hero)

    def test_一到三星的孙悟空不会被读成四星(self) -> None:
        """4 星既没有精灵图也没有取材，所以现在**不该**存在这个类别。"""
        类别 = {(t.hero, t.star) for t in self.detector._templates}
        self.assertNotIn((_英雄, 4), 类别)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
