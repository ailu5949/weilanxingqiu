# -*- coding: utf-8 -*-
"""新英雄「海王」入库（2026-08-17）——技能卡、英雄模板、星级取材。

海王当前穿着「圣诞老人」皮肤，所以英雄模板放在 `英雄/海王/圣诞老人/` 下。
**皮肤是英雄目录下可选的一层，程序把所有皮肤一起加载、不看配置**，理由见
`HeroDetector.build` 的说明。

## 技能卡不受皮肤影响

`UpgradeCardDetector` 只拿 `_title_strip`（卡片高度 4%~14%）去比，英雄立绘从
不参与——而**同一个英雄六张卡的立绘完全一样**，本来就对区分技能零贡献。
换皮肤不会动到标题那几个字。

## 留出验证

技能卡：6 张里有 5 张能用「另一张截图上的同一张卡」验（海洋护盾只出现过一屏，
**没有留出集**——这一条要记着，与「已获得奖励」页当初只有一张取材是同一类风险）。
英雄模板：1/2/3 星各用**没参与建模板**的格子验；负例用 `英雄/棋盘+英雄/` 那几张
棋盘参考图——它们拍摄于海王进游戏之前，保证一个海王都没有。

## 已知缺口，别当成已完成

- **4 星身份模板有了（2026-08-18），但正例一个都没验过。** 上面这条原先写的是
  「缩放系数推不出来」，那是**锚点选错了**：拿**整格**空台座去多尺度对，而整格
  台座正被圣诞老人压着，曲线在区间边界单调递增、没有峰。换成**台座下沿那一条**
  （英雄站在它上面，从不遮挡）峰立刻出来——0.971 @ 缩放 0.41，两块互相独立的
  区域给出同一个答案，见 `四星模板尺度Tests`。所以 `4星海王2.png` 是参考尺度的
  **2.44 倍**，缩回去裁出 53×48 的精灵。
  裁框在三个候选里按**假阳最高分**挑（不是按分数挑，一个正例都没有可挑）：
  49×44 最高 0.428、47×40 最高 0.448（贴着 0.45 的门槛）、**53×48 最高 0.370**
  ——负例语料是 579 个占用格窗（今天的实机留档 + 战斗1-3星 + 棋盘参考图，
  两块棋盘都算）。按英雄分开看，其余六个英雄最高只有 0.370，海王自己的
  1/2/3 星格也只有 0.27，说明它认的确实是 4 星那副另立的形态。
  **仍然没有任何正例**：手上 458 张整帧里一张都不含 4 星海王（拿裁图去搜，
  最高 0.495，是噪声）。所以它到底能不能越过 0.45 的门槛，要等实机碰上才知道。
  拿到一张**含 4 星海王的完整战斗截图**时该做两件事：验这张模板认不认得出，
  以及补 `config/星级模板取材.json` 里的 `海王4星`——**星级模板补不了**，
  它必须从整帧按格位裁（裁图上没有格位可标），这也正是 `--check` 至今仍报
  「覆盖 27/28 类」的原因。
- **2 星与 3 星分不开**。六个留出格上，**分最高的那一个星级 5/6 是对的**，
  但与「最好的另一个星级」只差 0.011~0.046，全都低于 0.10 的门槛，于是判
  「未知」。判未知是安全的（`mergeable` 会跳过星级未知的格），但后果是
  **海王合到 2 星就停住**。1 星不受影响。
  成因是这一格里三个小人与两个小人本来就高度重叠，加上**隔壁格的精灵会溢
  进来**——`海王2星` 的格子右边若也站着海王，看起来就很像三个。补更多取材
  （每星已有 3 份）没有改善，因为这个歧义在实机画面上本来就存在。

## 格位标注：数「格子里有几个图形」，不是数「第几个非空」

第一版把 (帧4,格0)、(帧4,格9) 标成 2 星（实为 3 星），把 (帧5,格4) 标成 3 星
（实为 2 星）——**两个方向都错**，于是 2 星与 3 星两个类互相污染。使用者指着
`015530_409.png` 说「这里面有 2 星海王」才发现。

错因是**在按 47 像素裁出来的小图上数图形**：精灵比格子宽，会溢出到隔壁格，
小图里数出来的个数既可能多也可能少。正确的做法是**把格子边界画在放大图上**，
只数落在框里的那几个——本模块所有标注都是这么核过的，与 CLAUDE.md
「「第 N 个不是空的」不等于「第 N 格」」是同一条，只是那一条讲的是纵向溢出、
这一次是横向。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.star_detector import StarDetector
from wechat_helper.upgrade_detector import UpgradeCardDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_战斗 = sorted(Path("用户游戏截图/海王/战斗1-3星").glob("*.png"))
_技能图 = sorted(Path("用户游戏截图/海王/技能图").glob("*.png"))

#: 海王的六个技能。逐张核对过卡面立绘都是海王（圣诞老人皮肤那副）。
_技能 = ("惊涛骇浪", "巨大浪潮", "鲸吞天下", "厚脂肪", "海洋护盾", "连环浪涛")


def _帧(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


class 技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_这六个技能都有模板(self) -> None:
        """**断言的是「这几个在」，不是「只有这几个」。**

        原先写的是 `assertEqual`，于是 2026-08-28 从留档里补了 4 个海王技能
        （史前巨物/以一当十/舍身冲锋/强化嘲讽）之后它当场变红——而那是**好事
        被印成了红字**。把「库里现在有哪些模板」写成字面量快照，等于每补一张图
        就要回来改一次测试，久了就没人信这条红。
        """
        有 = {t.skill_name for t in self.detector._templates if t.hero_name == "海王"}
        self.assertLessEqual(set(_技能), 有)

    def test_留出截图上认得出(self) -> None:
        """**都不是**建模板的那一张。海洋护盾只出现过一屏，进不了这一条。"""
        for 技能, 序号, 卡位 in (
            ("惊涛骇浪", 7, 0),
            ("巨大浪潮", 8, 2),
            ("鲸吞天下", 11, 0),
            ("厚脂肪", 13, 1),
            ("连环浪涛", 12, 0),
        ):
            with self.subTest(技能=技能):
                命中 = [c for c in self.detector.detect(_帧(_技能图[序号])) if c.card_index == 卡位]
                self.assertTrue(命中, f"{技能} 认不出")
                self.assertEqual(技能, 命中[0].skill_name)
                self.assertEqual("海王", 命中[0].hero_name)

    def test_别的英雄的卡不会被认成海王(self) -> None:
        """加海王的模板不许把已有英雄的卡带偏——14 张选卡截图共 42 张卡。

        **名单从模板库现算，不写死。** 写死的话补一个新的海王技能就会红在
        这里，而它想拦的其实是「认成了一个根本不属于海王的技能」。
        """
        海王技能 = {t.skill_name for t in self.detector._templates if t.hero_name == "海王"}
        for path in _技能图:
            for card in self.detector.detect(_帧(path)):
                if card.hero_name == "海王":
                    self.assertIn(card.skill_name, 海王技能)


class 英雄模板Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()

    def test_模板放在皮肤子目录里也加载得到(self) -> None:
        # **按 `mirrored` 过滤**：镜像补出来的不是取材。
        星级 = sorted(
            t.star for t in self.detector._templates if t.hero == "海王" and not t.mirrored
        )
        self.assertEqual([1, 2, 3, 4], 星级)

    def test_留出格都认得出是海王(self) -> None:
        """这些格都**没有**参与建这三张模板；图形个数是在画着格子边界的放大图上数的。"""
        for 星, 帧号, 格 in ((1, 3, 10), (1, 2, 7), (1, 3, 7), (2, 0, 6), (2, 3, 6), (3, 4, 0), (3, 7, 10)):
            with self.subTest(星=星, 帧=帧号, 格=格):
                身份 = self.detector.identify(_帧(_战斗[帧号]), slot_region_for(格, mirrored=True))
                self.assertIsNotNone(身份)
                self.assertEqual("海王", 身份.hero)

    def test_海王进游戏之前的棋盘不会被认成海王(self) -> None:
        """负例语料是 `英雄/棋盘+英雄/`——拍摄于海王进游戏之前，保证干净。"""
        for path in sorted(Path("英雄/棋盘+英雄").rglob("*.png")):
            frame = _帧(path)
            for mirrored in (False, True):
                for 格 in range(12):
                    身份 = self.detector.identify(frame, slot_region_for(格, mirrored=mirrored))
                    if 身份 is not None:
                        self.assertNotEqual("海王", 身份.hero, f"{path.name} 格{格}")


class 星级Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = StarDetector.build()

    def test_一星在留出格上判得对(self) -> None:
        for 帧号, 格 in ((3, 10), (2, 7), (3, 7)):
            with self.subTest(帧=帧号, 格=格):
                结果 = self.detector.identify(
                    Image.open(_战斗[帧号]).convert("RGB"), 格, mirrored=True
                )
                self.assertIsNotNone(结果)
                self.assertEqual(("海王", 1), (结果.hero, 结果.star))

    def test_二星三星分不开时判未知_绝不判成别的(self) -> None:
        """**这一条钉的是「安全地失败」，不是「已经修好」。**

        六个 2/3 星留出格上，分最高的那个星级 5/6 是对的，但与「最好的另一个
        星级」只差 0.011~0.046，低于 0.10 的门槛，于是判未知。判未知是安全的
        （`mergeable` 跳过星级未知的格），代价是**海王合到 2 星就停住**。

        真要修：得先弄清楚「隔壁格的精灵溢进来」能不能在裁窗上排掉——那是有
        数据之后的事，不是把门槛调低了事。**门槛是全局的，为它放宽等于让所有
        英雄都更容易合错。**
        """
        for 星, 帧号, 格 in ((2, 0, 6), (2, 3, 6), (2, 5, 5), (3, 4, 0), (3, 6, 8), (3, 7, 10)):
            with self.subTest(星=星, 帧=帧号, 格=格):
                结果 = self.detector.identify(
                    Image.open(_战斗[帧号]).convert("RGB"), 格, mirrored=True
                )
                if 结果 is not None:
                    self.assertEqual(
                        ("海王", 星), (结果.hero, 结果.star), "要么判对，要么判未知，不许判成别的"
                    )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class 四星模板尺度Tests(unittest.TestCase):
    """4 星模板是从**裁图**做的，所以「它是参考尺度的几倍」必须量得出来。

    上一轮的结论是「缩放系数推不出来」，依据是拿**整格**空台座模板去多尺度对
    `4星海王2.png`，得到的是一条单调曲线、没有峰。那个结论对当时那个锚点成立，
    但锚点选错了：整格台座**正被圣诞老人压着**，能参与相关的只剩边角。

    换成**台座下沿那一条**（英雄站在它上面，从不遮挡它）峰立刻就出来了，而且
    两块互相独立的区域给出同一个答案。这与「英雄精灵图裁框按领先量挑、别把
    共用的台座裁进去」是同一件事的反面：那边要躲开台座，这边**只要台座**。

    这条测试钉住的是**推导本身**，不是那张 png 的字节——日后换一张裁图重做时，
    它会逼着人重新量一次，而不是又回到「推不出来」。
    """

    #: 台座下沿在格内的比例。取下面 20%：英雄站在台座**上**，这一条从不被挡。
    _下沿 = (0.0, 1.0, 0.80, 1.0)
    #: 量出来的缩放系数：`4星海王2.png` 是参考尺度的 1/0.41 ≈ 2.44 倍。
    _缩放 = 0.41

    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.board_detector import (
            DEFAULT_TEMPLATE_IMAGE,
            _TEMPLATE_SLOT_INDEX,
            _slot_region,
            _sub_patch,
        )
        import cv2
        import numpy as np

        with Image.open(DEFAULT_TEMPLATE_IMAGE) as source:
            参考 = cv2.cvtColor(np.array(source.convert("RGB")), cv2.COLOR_RGB2GRAY)
        cls.台座下沿 = _sub_patch(参考, _slot_region(_TEMPLATE_SLOT_INDEX), *cls._下沿, None)
        with Image.open("用户游戏截图/海王/4星海王2.png") as source:
            cls.裁图 = source.convert("RGB")

    def _逐尺度打分(self):
        import cv2
        import numpy as np

        for 千分 in range(250, 1000, 10):
            比例 = 千分 / 1000
            小图 = self.裁图.resize(
                (round(self.裁图.width * 比例), round(self.裁图.height * 比例)),
                Image.LANCZOS,
            )
            灰 = cv2.cvtColor(np.array(小图), cv2.COLOR_RGB2GRAY)
            if 灰.shape[0] < self.台座下沿.shape[0] or 灰.shape[1] < self.台座下沿.shape[1]:
                continue
            yield 比例, float(
                cv2.matchTemplate(灰, self.台座下沿, cv2.TM_CCOEFF_NORMED).max()
            )

    def test_台座下沿在这个缩放上取得峰值(self) -> None:
        曲线 = list(self._逐尺度打分())
        最佳分, 最佳比例 = max((分, 比例) for 比例, 分 in 曲线)

        self.assertAlmostEqual(self._缩放, 最佳比例, places=2)
        self.assertGreater(最佳分, 0.95, "台座下沿本该几乎完全对上")

    def test_峰是内点而不是搜索区间的边界(self) -> None:
        """上一轮判「推不出来」正是因为曲线在边界上单调递增——那不是峰。

        两侧都要比峰低，否则真正的峰可能在区间外面，量出来的系数是假的。
        """
        曲线 = list(self._逐尺度打分())
        顶 = max(range(len(曲线)), key=lambda i: 曲线[i][1])

        self.assertNotIn(顶, (0, len(曲线) - 1), "峰落在边界上")
        self.assertGreater(曲线[顶][1], 曲线[顶 - 1][1])
        self.assertGreater(曲线[顶][1], 曲线[顶 + 1][1])


class 四星模板负例Tests(unittest.TestCase):
    """4 星模板一个正例都测不了（手上没有含 4 星海王的整帧），所以负例是唯一的闸。

    两个方向的代价差得很远：没有它只是「4 星海王认不出」（这一格照旧记成占用、
    只是不参与配对）；而做坏了是**把别的格认成海王**，然后整局按错误身份合成，
    日志上一个字都看不出来——`美人鱼_1星` 那张坏精灵图就是这么咬人的。
    """

    @classmethod
    def setUpClass(cls) -> None:
        import cv2

        cls.模板 = cv2.imdecode(
            __import__("numpy").fromfile("英雄/海王/圣诞老人/海王_4星_朝左.png", dtype="uint8"),
            cv2.IMREAD_GRAYSCALE,
        )
        cls.detector = HeroDetector.build()

    def test_单独拿它去比海王进游戏之前的棋盘也不会命中(self) -> None:
        import cv2
        import numpy as np

        from wechat_helper.hero_detector import DEFAULT_MATCH_THRESHOLD

        最高 = 0.0
        for path in sorted(Path("英雄/棋盘+英雄").rglob("*.png")):
            frame = _帧(path)
            灰 = cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2GRAY)
            for 镜像 in (False, True):
                for 格 in range(12):
                    窗 = self.detector._search_window(灰, slot_region_for(格, mirrored=镜像))
                    if (
                        self.模板.shape[0] > 窗.shape[0]
                        or self.模板.shape[1] > 窗.shape[1]
                    ):
                        continue
                    最高 = max(
                        最高,
                        float(
                            cv2.matchTemplate(窗, self.模板, cv2.TM_CCOEFF_NORMED).max()
                        ),
                    )
        self.assertLess(最高, DEFAULT_MATCH_THRESHOLD, f"最高假阳 {最高:.3f}")


class 四星合成星级模板Tests(unittest.TestCase):
    """身份精灵图一放进来，`_synthesise_missing` 就顺手拿它凑出了「海王4星」星级模板。

    这是**加身份模板的连带后果**，不是本次的目的，但它带着一个真实风险：3 星格
    若被读成 4 星，那一格就永远不再参与合成（`max_star` 已达上限），而日志上只会
    写「没有可合的一对」。所以要正面钉住它——精灵图本身还没有任何正例验过。
    """

    def test_一到三星的海王不会被读成四星(self) -> None:
        from wechat_helper.board_detector import BoardDetector, SlotState

        board = BoardDetector.build()
        hero = HeroDetector.build()
        star = StarDetector.build()
        for path in _战斗:  # 这几张里根本没有 4 星海王
            frame = _帧(path)
            snapshot = board.detect(frame, mirrored=True)
            identities = hero.identify_board(frame, snapshot, mirrored=True)
            stars = star.detect_board(frame, snapshot, identities, mirrored=True)
            for 格, state in enumerate(snapshot.slots):
                if state is not SlotState.OCCUPIED:
                    continue
                if identities[格] is None or identities[格].hero != "海王":
                    continue
                if stars[格] is None:
                    continue
                with self.subTest(截图=path.name, 格=格):
                    self.assertNotEqual(4, stars[格].star)
