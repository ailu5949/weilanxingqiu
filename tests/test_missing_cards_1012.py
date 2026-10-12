# -*- coding: utf-8 -*-
"""2026-10-12 整理 `cache/待处理/` 补的两样：中间卡位的技能卡变体、右侧棋盘的妲己。

## 技能卡：库里都有，只是中间那张认不出

60 帧留档、60 个认不出的卡位**全是中间那张**，聚成 11 个技能——强袭 5、妲己 3、死亡骑士 3，
**全都已经有模板**，而且 top-1 全对。分数卡在 0.903~0.919：差一点够不上 0.92 的破例，
领先次高又不到 0.10。中间那张在这批画面里比模板大约 2%（多尺度实测 1.02 倍最好），
左右两张大约 1%。按「模板偏弱要重新取材」，每个技能从中间卡位取一张放进 `提取卡片变体/`，
**不放宽门槛**。留出 49/49 全对。

**多束齐射 / 多束齐射II 只差两个字母**：补了 II 的变体之后，5 帧左侧的「多束齐射」被它抢成
II——确信的错答（2.10.4 狐尾爱心那次的翻版）。所以多束齐射也补一张同批画面的变体，两边各自
有留出帧钉着。血量传承、浮游连携只有一帧，**没有留出**。

## 右侧（当队员）的妲己

右侧只有 1 星身份图、1/2 星星级取材全在左侧，于是 2 星妲己在右侧读不出星级、有时被认成
**剑仙或哪吒**（确信的错答）。补了 `妲己_2星_朝左` 与右侧 1/2 星星级取材。负例语料里得分最高的
那 9 格翻出来看**全是妲己**，真正的别人最高不到 0.51。带爱心光环的 1 星妲己仍有认不出的
（认不出，不是认错）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.star_detector import StarDetector

_ROOT = Path(__file__).resolve().parents[1]
_卡帧 = _ROOT / "用户游戏截图" / "技能卡补充"
_截图 = _ROOT / "用户游戏截图"

#: 留出帧 → {卡位: 期望技能}。这些帧都没参与取材。
_留出 = {
    "20261012_103257": {1: "粒子增幅_强袭"},
    "20261012_090950": {1: "盈天灵珠_妲己"},
    "20261012_091806": {1: "双重打击_死亡骑士"},
    "20261012_092638": {1: "弱点锁定_强袭"},
    "20261012_104957": {1: "传导超载_强袭"},
    "20261012_104454": {1: "爆炸范围_妲己"},
    "20261012_095053": {1: "灵魂剑气_死亡骑士", 0: "多束齐射_强袭"},
    "20261012_100135": {1: "多束齐射II_强袭"},
    "20261012_100059": {1: "狐灵惑心_妲己"},
    "20261012_135148": {0: "多束齐射_强袭"},
}


def _帧(path: Path) -> Image.Image:
    frame = Image.open(path).convert("RGB")
    return frame if frame.size == (598, 1116) else frame.resize((598, 1116), Image.LANCZOS)


class 中间卡位Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.upgrade_detector import UpgradeCardDetector

        cls.detector = UpgradeCardDetector.build()

    def test_留出帧全部认对(self) -> None:
        for 帧名, 卡位 in _留出.items():
            got = {
                c.card_index: f"{c.skill_name}_{c.hero_name}"
                for c in self.detector.detect(_帧(_卡帧 / f"{帧名}.png"))
            }
            for 位, 期望 in 卡位.items():
                with self.subTest(帧=帧名, 卡位=位):
                    self.assertEqual(期望, got.get(位))


class 右侧妲己Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.heroes = HeroDetector.build()
        cls.stars = StarDetector.build()

    def _读(self, 相对: str, 格: int, mirrored: bool = True):
        frame = _帧(_截图 / 相对)
        hero = self.heroes.identify(frame, slot_region_for(格, mirrored=mirrored))
        star = self.stars.detect(frame, 格, "妲己", mirrored=mirrored)
        return hero, star

    def test_两星留出身份与星级都对(self) -> None:
        for 相对, 格 in (
            ("妲己/实机_112713_格4二星_格7一星.png", 4),
            ("雷神/ScreenShot_2026-10-08_174824_132.png", 7),  # 原先认成剑仙
            ("保卫宠物/战斗_第280波.png", 9),  # 原先认成哪吒
            ("保卫宠物/战斗_第4波.png", 9),
            ("死亡骑士/ScreenShot_2026-10-06_101302_423.png", 4),
        ):
            with self.subTest(图=相对, 格=格):
                hero, star = self._读(相对, 格)
                self.assertIsNotNone(hero)
                self.assertEqual("妲己", hero.hero)
                self.assertIsNotNone(star)
                self.assertEqual(2, star.star)

    def test_带光环的一星妲己要么读对要么读不出(self) -> None:
        """光环帧是留出；读不出可以，读成别的英雄或别的星级不行。"""
        for 相对, 格 in (
            ("妲己/实机_112713_格4二星_格7一星.png", 7),
            ("妲己/实机_105350_格5一星带光环.png", 5),
            ("妲己/实机_111152_格4一星带光环.png", 4),
        ):
            with self.subTest(图=相对, 格=格):
                hero, star = self._读(相对, 格)
                if hero is not None:
                    self.assertEqual("妲己", hero.hero)
                if star is not None:
                    self.assertEqual(1, star.star)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
