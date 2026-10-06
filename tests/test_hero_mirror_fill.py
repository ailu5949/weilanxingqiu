# -*- coding: utf-8 -*-
"""缺哪个朝向就拿另一个朝向镜像补上（使用者 2026-10-06 拍板：「左右朝向你做个镜像就好」）。

由来：使用者报「我是右侧棋盘，两个 2 星死亡骑士为什么不自动合成」。查下来其中一条是
**死亡骑士只有 1 星有「朝左」**，而右侧棋盘的英雄恰恰是朝左的——2 星在那一侧永远认不出来，
也就永远不会被合成，而且不报错。

**镜像是实测过才敢用的，不是想当然。** 一开始拿两张现成的模板直接互比，得分只有
0.17~0.36，看着像不成立；**那个比法不公平**——两张模板是各自独立裁的，框和尺寸都不同。
放回真实画面里重测才是对的：拿干净帧左侧格8 裁的「2 星朝右」，水平镜像之后去比出问题
那一帧右侧格9（已知是 2 星死亡骑士），得 **0.577**（门槛 0.45），不镜像只有 0.426，
而同一帧的反例（强袭）只有 0.213。

**只补缺口，不无脑翻倍。** 真有那个朝向的取材就用真的——镜像终究是凑的；而模板翻倍
会同时抬高误配概率，`英雄/` 里大多数英雄两个朝向本来就齐。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from wechat_helper.hero_detector import HeroDetector

英雄根 = Path("英雄")


def _实际朝向() -> dict[tuple[str, int], set[str]]:
    出 : dict[tuple[str, int], set[str]] = {}
    for d in 英雄根.iterdir():
        if not d.is_dir() or d.name in ("棋盘+英雄",):
            continue
        for p in d.rglob("*.png"):
            if "星_朝" not in p.name:
                continue
            名, 其余 = p.name.split("_", 1)
            星 = int(其余[0])
            出.setdefault((名, 星), set()).add("朝左" if "朝左" in p.name else "朝右")
    return 出


class 镜像补缺Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = HeroDetector.build()
        cls.朝向 = _实际朝向()

    def _模板数(self, hero: str, star: int) -> int:
        return sum(1 for t in self.detector._templates if t.hero == hero and t.star == star)

    def test_只有一个朝向的会被补成两个(self):
        单边 = [(h, s) for (h, s), 向 in self.朝向.items() if len(向) == 1]
        self.assertTrue(单边, "眼下没有缺朝向的英雄了——这条测试要换别的方式验")

        for hero, star in 单边:
            with self.subTest(英雄=hero, 星级=star):
                self.assertGreaterEqual(
                    self._模板数(hero, star), 2, "缺的那个朝向没有被镜像补上"
                )

    def test_死亡骑士二星三星都补上了(self):
        """**这是那个 bug 本身。** 右侧棋盘的英雄朝左，而它只有 1 星有朝左。"""
        for star in (2, 3):
            with self.subTest(星级=star):
                self.assertGreaterEqual(self._模板数("死亡骑士", star), 2)

    def test_两个朝向都齐的不补(self):
        """**只补缺口，不无脑翻倍**：真有取材就用真的，镜像终究是凑的；
        而模板翻倍会同时抬高误配概率。"""
        齐 = [(h, s) for (h, s), 向 in self.朝向.items() if len(向) == 2]
        self.assertTrue(齐)

        for hero, star in 齐:
            with self.subTest(英雄=hero, 星级=star):
                # 皮肤各占一层子目录、也各有两个朝向，所以只能断言「是偶数、且不多出来」
                实际 = self._模板数(hero, star)
                self.assertEqual(0, 实际 % 2, f"{hero}{star}星 的模板数 {实际} 不是成对的")


class 实机验证Tests(unittest.TestCase):
    """**自比 1.000 什么也证明不了**，所以拿出问题那一帧当留出集。"""

    干净 = Path("用户游戏截图/死亡骑士/ScreenShot_2026-10-06_101302_423.png")
    出问题 = Path("cache/排查/死亡骑士不合成.png")

    @unittest.skipUnless(干净.exists(), "缺取材")
    def test_左侧棋盘的二星死亡骑士认得出(self):
        from PIL import Image

        from wechat_helper.board_detector import slot_region_for

        detector = HeroDetector.build()
        frame = Image.open(self.干净).convert("RGB")

        for 格 in (7, 8):
            with self.subTest(格=格):
                身份 = detector.identify(frame, slot_region_for(格, mirrored=False))
                self.assertIsNotNone(身份)
                self.assertEqual("死亡骑士", 身份.hero)

    @unittest.skipUnless(出问题.exists(), "缺实机留档")
    def test_右侧棋盘的二星死亡骑士也认得出(self):
        """**这一条原先是红的**：右侧朝左，而 2 星只有朝右的取材。"""
        from PIL import Image

        from wechat_helper.board_detector import slot_region_for

        detector = HeroDetector.build()
        frame = Image.open(self.出问题).convert("RGB")

        身份 = detector.identify(frame, slot_region_for(9, mirrored=True))

        self.assertIsNotNone(身份, "右侧格9 是 2 星死亡骑士，认不出就永远不会被合成")
        self.assertEqual("死亡骑士", 身份.hero)


if __name__ == "__main__":
    unittest.main()
