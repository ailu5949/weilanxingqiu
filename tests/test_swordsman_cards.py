# -*- coding: utf-8 -*-
"""剑仙的技能卡模板：认得出，而且是在**没有出过模板的那张截图**上认得出。

取材来自 `用户游戏截图/测试/剑仙技能相关图/` 的 11 张实拍（9 张强化面板 + 2 张纯战斗
页）。每张的三格自左至右是什么，是把三格的标题条裁出来逐个看过去登记的，**不是**按
文件名或印象填的——「取材清单的格位错一格，就是拿别的英雄当模板、还贴上正确的标签」，
那类错误不会报错，自比照样 1.000。

**这里的验证是留一式的**：每个技能的权威模板只从**一张**截图裁，而下面的
`每张截图三格全部认得出` 会拿全部 9 张来比。于是凡是出现两次以上的技能，第二次那张
就是货真价实的留出集。三个只出现过一次的（闪电分化、巨剑术、剑气强化）没有留出集
可用，`test_三个技能目前只有一张取材` 把这件事写下来，免得日后误以为它们也验过了。

这 11 张截图里的 561x1040 与实机参考尺度 598x1116 差 6.6%，所以裁模板前必须先缩放
过去——与美人鱼星级那次是同一个坑。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.game_catalog import hero_skills
from wechat_helper.runner import REFERENCE_CLIENT_SIZE
from wechat_helper.upgrade_detector import UpgradeCardDetector

_ROOT = "用户游戏截图/测试/剑仙技能相关图"

#: 截图 → 三格自左至右的 (技能, 英雄)。战斗页没有卡，登记为空。
PANELS = {
    "ScreenShot_2026-08-05_115938_722.png": (
        ("冰霜核心", "雪姬"),
        ("御剑", "剑仙"),
        ("锐利剑刃", "剑仙"),
    ),
    "ScreenShot_2026-08-05_120034_393.png": (
        ("锐利剑刃", "剑仙"),
        ("圣泉爆发", "美人鱼"),
        ("高阶御剑", "剑仙"),
    ),
    "ScreenShot_2026-08-05_120123_419.png": (
        ("闪电剑术", "剑仙"),
        ("圣泉强化", "美人鱼"),
        ("万剑归宗", "剑仙"),
    ),
    "ScreenShot_2026-08-05_120444_389.png": (
        ("偏心圣泉", "美人鱼"),
        ("闪电分化", "剑仙"),
        ("圣泉爆发", "美人鱼"),
    ),
    "ScreenShot_2026-08-05_120623_955.png": (
        ("身强体壮", "安妮"),
        ("巨剑术", "剑仙"),
        ("冰箭大伤害", "雪姬"),
    ),
    "ScreenShot_2026-08-05_120940_179.png": (
        ("御剑", "剑仙"),
        ("圣泉制裁", "美人鱼"),
        ("大力熊掌", "安妮"),
    ),
    "ScreenShot_2026-08-05_120954_965.png": (
        ("高阶御剑", "剑仙"),
        ("职业控制", "雪姬"),
        ("闪电剑术", "剑仙"),
    ),
    "ScreenShot_2026-08-05_121042_509.png": (
        ("剑气强化", "剑仙"),
        ("熊熊烈火", "安妮"),
        ("冰霜核心", "雪姬"),
    ),
    "ScreenShot_2026-08-05_121137_394.png": (
        ("冰霜核心", "雪姬"),
        ("闪电剑术", "剑仙"),
        ("万剑归宗", "剑仙"),
    ),
    # 第二批取材。这四张卡的名字与既有技能是近亲（闪电强化↔闪电分化、
    # 金光剑↔紫云剑、圣泉延伸↔圣泉强化），自比 1.000 却只领先 0.063~0.095，
    # 全被「领先次高分至少 0.10」拦下过——见 `upgrade_detector.HIGH_CONFIDENCE`。
    "ScreenShot_2026-08-05_203251_837.png": (
        ("御剑", "剑仙"),
        ("大力熊掌", "安妮"),
        ("金光剑", "剑仙"),
    ),
    "ScreenShot_2026-08-05_205439_502.png": (
        ("闪电强化", "剑仙"),
        ("圣泉强化", "美人鱼"),
        ("大哥带带", "美人鱼"),
    ),
    "ScreenShot_2026-08-05_210337_673.png": (
        ("圣泉延伸", "美人鱼"),
        ("紫云剑", "剑仙"),
        ("冰核变大", "雪姬"),
    ),
    "ScreenShot_2026-08-05_210122_691.png": (
        ("大力熊掌", "安妮"),
        ("圣泉延伸", "美人鱼"),
        ("闪电剑术", "剑仙"),
    ),
}

#: 纯战斗页：这两张必须一张卡都认不出。认出来就说明识别把战斗画面当成了强化面板。
BATTLE_PAGES = (
    "ScreenShot_2026-08-05_120642_053.png",
    "ScreenShot_2026-08-05_120720_518.png",
)

#: 这批实拍里出现过的剑仙技能。**不是「剑仙的全部技能」**：`双重剑旋` 与
#: `闪电巨剑` 的模板另有来路（后者裁自手机截图，见
#: `tests/test_lightning_greatsword.py`），因此不在这份名单里——下面断言的是
#: 「这几个在」而不是相等，补新技能不该由这条测试来拦。
SWORDSMAN_SKILLS = (
    "万剑归宗_剑仙",
    "剑气强化_剑仙",
    "巨剑术_剑仙",
    "御剑_剑仙",
    "紫云剑_剑仙",
    "金光剑_剑仙",
    "锐利剑刃_剑仙",
    "闪电分化_剑仙",
    "闪电剑术_剑仙",
    "闪电强化_剑仙",
    "高阶御剑_剑仙",
)

#: 只出现过一次、因而**没有留出集**的三个。
SINGLE_SOURCE_SKILLS = (
    "闪电分化_剑仙",
    "巨剑术_剑仙",
    "剑气强化_剑仙",
    "金光剑_剑仙",
    "闪电强化_剑仙",
    "紫云剑_剑仙",
)

#: 权威模板取自哪一格（0/1/2 = 左/中/右）。留着是为了让下面那条留出断言说得出
#: 「这一格没参与过取材」——不写下来的话，日后换一张取材图就没人发现验证失效了。
TEMPLATE_SOURCE = {
    "御剑_剑仙": ("ScreenShot_2026-08-05_115938_722.png", 1),
    "锐利剑刃_剑仙": ("ScreenShot_2026-08-05_115938_722.png", 2),
    "高阶御剑_剑仙": ("ScreenShot_2026-08-05_120034_393.png", 2),
    "闪电剑术_剑仙": ("ScreenShot_2026-08-05_120123_419.png", 0),
    "万剑归宗_剑仙": ("ScreenShot_2026-08-05_120123_419.png", 2),
    "闪电分化_剑仙": ("ScreenShot_2026-08-05_120444_389.png", 1),
    "巨剑术_剑仙": ("ScreenShot_2026-08-05_120623_955.png", 1),
    "剑气强化_剑仙": ("ScreenShot_2026-08-05_121042_509.png", 0),
    "金光剑_剑仙": ("ScreenShot_2026-08-05_203251_837.png", 2),
    "闪电强化_剑仙": ("ScreenShot_2026-08-05_205439_502.png", 0),
    "紫云剑_剑仙": ("ScreenShot_2026-08-05_210337_673.png", 1),
}

#: 唯一一张额外样本。`闪电剑术` 的权威模板取自**左**格，跨到中格仍有 0.994，但在
#: **右**格整个掉出前四名（最高分成了 0.805 的锐利剑刃，被领先幅度门槛拦下、没有
#: 认错）。原因是三个卡位的裁剪框宽度不同（181/189/183），右格只剩 ±1 像素的滑动
#: 余量，卡面内容一偏就再也对不上。所以补的是这一格的样本，而不是放宽阈值——
#: 放宽阈值换来的是认错，而认错比认不出危险得多。
VARIANT_SAMPLES = (("闪电剑术_剑仙", "ScreenShot_2026-08-05_120954_965.png", 2),)


def _load(name: str) -> Image.Image:
    """按运行时的方式加载：不是参考尺度就等比缩放过去。"""
    with Image.open(f"{_ROOT}/{name}") as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class SwordsmanCatalogTests(unittest.TestCase):
    def test_剑仙进了公共库且八个技能都在(self):
        """公共库的权威是卡片模板目录本身，所以这一条同时就是「模板补齐了没有」。

        **断言的是「这几个在」。** 写成 `assertEqual` 的话，2026-08-28 补上
        `双重剑旋_剑仙` 就会让它变红——补齐模板是这条测试想要的结果，不该由它
        来拦。
        """
        self.assertLessEqual(set(SWORDSMAN_SKILLS), set(hero_skills().get("剑仙") or ()))


class SwordsmanRecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = UpgradeCardDetector.build()

    def test_每张截图三格全部认得出(self):
        """九张强化面板，27 格，一格都不能漏、一格都不能认错。

        出现两次以上的技能在这里才是**留出验证**：模板只从其中一张裁，另一张没有
        参与过取材。认错比认不出危险，所以两个方向都断言（识别结果与期望逐格相等）。
        """
        for name, expected in PANELS.items():
            with self.subTest(name):
                cards = self.detector.detect(_load(name))

                self.assertEqual(
                    [(card.skill_name, card.hero_name) for card in cards],
                    list(expected),
                )
                self.assertEqual([card.card_index for card in cards], [0, 1, 2])

    def test_没参与取材的那些格子照样认得出(self):
        """把上面那条里**真正的留出集**单独拎出来断言，并保证它非空。

        上面 27 格全过是验收标准，但它混着「模板就是从这一格裁的」那种必然通过的
        格子。这一条只留下既没出过权威模板、也没出过额外样本的格子——剑仙八个技能
        里有五个在这里得到真正的交叉验证。

        断言非空是关键：日后若把每一格都做成样本，留出集会静静地变空，而那时上面
        那条依然全绿，看起来一切正常。
        """
        sourced = {(name, slot) for name, slot in TEMPLATE_SOURCE.values()}
        sourced |= {(name, slot) for _key, name, slot in VARIANT_SAMPLES}

        held_out = []
        for name, expected in PANELS.items():
            for slot, (skill, hero) in enumerate(expected):
                if hero == "剑仙" and (name, slot) not in sourced:
                    held_out.append((name, slot, skill))

        self.assertTrue(held_out, "留出集空了——交叉验证已经失效")
        for name, slot, skill in held_out:
            with self.subTest(f"{skill}@{name}#{slot}"):
                cards = self.detector.detect(_load(name))
                found = {card.card_index: card.skill_name for card in cards}

                self.assertEqual(found.get(slot), skill)

    def test_战斗页一张卡都不认(self):
        for name in BATTLE_PAGES:
            with self.subTest(name):
                self.assertEqual(self.detector.detect(_load(name)), [])

    def test_三个技能目前只有一张取材(self):
        """把「这三个没有留出集」钉在测试里，别日后误以为它们也验过了。

        它们在上面那条里当然会通过——模板就是从那一格裁的，自比必然满分。补一张
        含同一技能的截图就能把它们挪出这个名单，那才算真的验过。
        """
        appearances: dict[str, int] = {}
        for expected in PANELS.values():
            for skill, hero in expected:
                if hero == "剑仙":
                    key = f"{skill}_{hero}"
                    appearances[key] = appearances.get(key, 0) + 1

        self.assertEqual(
            tuple(key for key, count in appearances.items() if count == 1),
            SINGLE_SOURCE_SKILLS,
        )


if __name__ == "__main__":
    unittest.main()
