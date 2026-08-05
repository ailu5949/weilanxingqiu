# -*- coding: utf-8 -*-
"""剑仙的棋盘素材：单格英雄模板 + 星级模板取材。

取材图是 `用户游戏截图/测试/剑仙技能相关图/剑仙/队员-剑仙1234星都有.png`——**队员
视角，己方在右侧**，所以格位一律按 `mirrored=True` 解释。

格位由使用者指定，措辞是「最右侧列从上往下**第一个不是空的**」。这里踩过一次坑，
记下来免得重演：右侧棋盘最右列是格 `[0, 1, 3, 5, 8]`，而**格 0 与格 1 都是空的**，
第一个非空是格 3。之所以一眼看去像是格 1 有东西，是因为 **4 星形态画得比格子高、
会往上溢出到上一格**——按「第几格」而不是「第几个非空」去数，就会把 4 星记到格 1，
再把 3 星记到格 3，整张表错开一位。

这类错误不会报错：模板照样建得出、自比照样 1.000。所以每一条都用
`star_detector` 那条独立判据复核过——1/2/3 星是 1/2/3 个并排小人，4 星换成另一副
更大的形态——四格数出来正好是 1、2、3、大形态。

朝向不是猜的：拿同一帧格 7 的美人鱼与现成的 `美人鱼_2星_朝左/朝右` 互比，朝左
0.751、朝右 0.067，所以这一帧整盘朝左。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.runner import REFERENCE_CLIENT_SIZE
from wechat_helper.star_detector import StarDetector

SOURCE = "用户游戏截图/测试/剑仙技能相关图/剑仙/队员-剑仙1234星都有.png"

#: 格位 → 星级。**第一个非空**是格 3，不是格 1（格 0、1 都空着）。
SLOT_STARS = {2: 1, 4: 2, 5: 3, 3: 4}

#: 同一帧上**第五个**剑仙（使用者确认是 2 星），刻意**不**登记为取材。
#:
#: 留着它比多一份模板值钱：2 星模板裁自格 4，格 9 于是成了这批素材里唯一一个
#: 「星级有标注、又没参与过取材」的格子——也就是唯一能证明星级判定**泛化**的
#: 证据。把它也做成模板的话，剑仙的星级就再没有任何可验证的东西了。
CROSS_CHECK_SLOT, CROSS_CHECK_STAR = 9, 2

#: 留出集：同一局稍晚的另一帧，一格都没参与过取材。
HELD_OUT = "用户游戏截图/测试/剑仙技能相关图/剑仙/队员-剑仙124星.png"
#: 这张图上摆着剑仙的格子。**只登记身份不登记星级**——星级要靠数小人，而这张图
#: 没有使用者的逐格标注，自己数出来的东西不该拿来当断言。
HELD_OUT_SWORDSMAN_SLOTS = (2, 3, 4, 5, 9)


def _load(path: str) -> Image.Image:
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class SwordsmanSpriteTests(unittest.TestCase):
    """单格英雄模板：没有它，棋盘上的剑仙根本认不出。

    这不是「少认一个英雄」而已——认不出的格子进不了逐英雄的计数，合成判定里
    「这个英雄有几个、总星级多少」就永远算不到剑仙头上。美人鱼此前正是因此
    **从不参与合成**。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = HeroDetector.build()
        cls.frame = _load(SOURCE)

    def test_四个星级的格子都认出剑仙(self):
        for slot in sorted(SLOT_STARS):
            with self.subTest(f"slot{slot}"):
                identity = self.detector.identify(
                    self.frame, slot_region_for(slot, mirrored=True)
                )

                self.assertIsNotNone(identity)
                self.assertEqual(identity.hero, "剑仙")

    def test_换一张截图照样认得出(self):
        """**这一条才是真验证**：`队员-剑仙124星.png` 一格都没参与过取材。

        上面那条全是自比，必然满分、什么也证明不了。模板的尺寸就是照这一条挑的：
        原先按整格高度裁（51~57 像素）超过了 47 像素的搜索窗，4 星那张直接匹配不
        上、返回 None；裁成 47x36 之后这张留出图上五格全部认得出（0.65~0.91）。
        """
        frame = _load(HELD_OUT)
        found = {
            slot: self.detector.identify(frame, slot_region_for(slot, mirrored=True))
            for slot in HELD_OUT_SWORDSMAN_SLOTS
        }

        for slot, identity in sorted(found.items()):
            with self.subTest(f"slot{slot}"):
                self.assertIsNotNone(identity)
                self.assertEqual(identity.hero, "剑仙")


class SwordsmanStarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = StarDetector.build()
        cls.frame = _load(SOURCE)

    def test_剑仙四个星级都有模板(self):
        """缺哪一级，那一级在实机上就只会得到「未知星级」，而未知格计数算、
        配对不算——表现是这个英雄合不起来，且不报错。"""
        covered = {
            template.star
            for template in self.detector.templates
            if template.hero == "剑仙"
        }

        self.assertEqual(covered, {1, 2, 3, 4})

    def test_取材的四格星级判得对(self):
        """自比必然满分，所以这一条**证明不了泛化**，只证明取材没记错格位。

        泛化由下面那条负责。"""
        for slot, star in sorted(SLOT_STARS.items()):
            with self.subTest(f"slot{slot}"):
                result = self.detector.detect(
                    self.frame, slot, "剑仙", mirrored=True
                )

                self.assertIsNotNone(result)
                self.assertEqual(result.star, star)

    def test_没参与取材的那格星级也判得对(self):
        """格 9 是使用者确认的 2 星，而 2 星模板裁自格 4——这一条是真验证。

        实测 0.756，领先次高星级 0.136。断言只写「星级等于 2」不写分数：分数会
        随素材增减浮动，钉死它只会带来与正确性无关的红灯。
        """
        result = self.detector.detect(
            self.frame, CROSS_CHECK_SLOT, "剑仙", mirrored=True
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.star, CROSS_CHECK_STAR)


if __name__ == "__main__":
    unittest.main()
