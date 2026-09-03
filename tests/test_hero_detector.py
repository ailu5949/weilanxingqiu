# -*- coding: utf-8 -*-
"""``wechat_helper.hero_detector`` 的单元测试，用真实棋盘截图验证。

标注来源是棋盘截图的文件名：`三星暴风完整棋盘图` 意味着该局棋盘上至少有一个
三星暴风，`7个英雄_雪姬_1星` 意味着有一星雪姬。这类标注只能验证「认出了什么」，
不能验证每一格分别是什么（没有逐格标注），因此断言写成「该英雄必须出现在
识别结果中」，而不是「第几格是什么」。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.board_detector import BoardDetector
from wechat_helper.hero_detector import HeroDetector

BOARD_DIR = "英雄/棋盘+英雄"
HIGH_STAR_DIR = f"{BOARD_DIR}/三星四星完整棋盘图"


def _identify(path: str):
    frame = Image.open(path)
    board = BoardDetector.build().detect(frame)
    return HeroDetector.build().identify_board(frame, board)


class HeroIdentityTests(unittest.TestCase):
    """英雄身份：取该英雄全部模板的跨星级最高分，星级不参与身份判定。"""

    def test_recognises_baofeng_on_its_own_board(self):
        heroes = {hit.hero for hit in _identify(f"{HIGH_STAR_DIR}/三星暴风完整棋盘图.png") if hit}

        self.assertIn("暴风", heroes)

    def test_recognises_bingji_on_its_own_board(self):
        heroes = {hit.hero for hit in _identify(f"{BOARD_DIR}/7个英雄_雪姬_1星.png") if hit}

        self.assertIn("雪姬", heroes)

    def test_recognises_multiple_distinct_heroes_on_a_mixed_board(self):
        """混编棋盘上应当认出不止一种英雄，而不是把所有格子都判成同一个。"""
        heroes = {hit.hero for hit in _identify(f"{BOARD_DIR}/7个英雄_雪姬_1星.png") if hit}

        self.assertGreaterEqual(len(heroes), 2)


class StarLevelIsNotReportedTests(unittest.TestCase):
    """星级刻意不由本模块给出——模板匹配判不了小人数量。

    两种基于模板的判法都被数据否掉：格内滑窗时小模板匹配局部会赢过大模板
    匹配整体（三星格子被判成一二星）；整格归一化比对得分只有 0.18~0.53，
    星级同样随机。与其给一个调用方无从判断真假的数字，不如不给。
    """

    def test_identity_carries_no_star_field(self):
        hits = [hit for hit in _identify(f"{HIGH_STAR_DIR}/三星暴风完整棋盘图.png") if hit]

        self.assertTrue(hits)
        self.assertFalse(hasattr(hits[0], "star"))

    def test_identity_still_works_on_four_star_board(self):
        """四星是另一副形态，身份识别仍须认得出是同一个英雄。"""
        heroes = {hit.hero for hit in _identify(f"{HIGH_STAR_DIR}/四星暴风向左完整棋盘图.png") if hit}

        self.assertIn("暴风", heroes)


class UnoccupiedSlotTests(unittest.TestCase):
    def test_empty_and_locked_slots_yield_no_identity(self):
        """未占用的格子不做识别，直接给 None——空台座上没有英雄可认。"""
        path = "状态/召唤前_未召唤英雄.png"

        hits = _identify(path)

        self.assertTrue(all(hit is None for hit in hits), msg=f"空棋盘不应识别出英雄：{hits}")


if __name__ == "__main__":
    unittest.main()


class 一星美人鱼要认得出Tests(unittest.TestCase):
    """1 星美人鱼的精灵图长期是坏的，而它同时毒到两条路。

    使用者 2026-08-07 13:08 那一帧（队员那半边）格 3 与格 8 各站着一个 1 星
    美人鱼，两格的**身份都认不出**——库里那两张 `美人鱼_1星_朝*.png` 打出来
    只有 0.161~0.227，而门槛是 0.45。认不出就不算美人鱼，两个凑不成一对，
    日志只写「没有可合的一对」，使用者看到的是「两个美人鱼为什么不合成」。

    **同一张坏图还毒到了星级**：`star_detector._synthesise_missing` 在缺真实
    取材时会拿精灵图合成星级模板，1 星美人鱼正是这么来的（`--check` 里写着
    「由手工精灵图合成」），于是星级也只有 0.423/0.459，门槛 0.60。
    一张图坏在两个地方，而两处的表现都是「安静地什么都不做」。

    这一帧同时给了**取材**（格 3）与**留出**（格 8）：自比 1.000 什么也证明
    不了，格 8 才是判据。
    """

    _SHOT = "用户游戏截图/测试/队员-1星美人鱼两个_格3格8.png"
    #: 另一局的另一帧，同时给出两种朝向：格 4 朝右、格 11 朝左。
    _OTHER = "用户游戏截图/测试/队员-1星美人鱼朝右_格4_朝左_格11.png"

    def _identities(self, shot=None):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        frame = Image.open(shot or self._SHOT).convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        board = BoardDetector.build().detect(frame, mirrored=True)
        return HeroDetector.build().identify_board(frame, board, mirrored=True)

    def test_取材格认得出(self):
        got = self._identities()[3]

        self.assertIsNotNone(got, "格 3 的 1 星美人鱼认不出")
        self.assertEqual(got.hero, "美人鱼")

    def test_留出格也认得出(self):
        """格 8 不参与取材——它才证明这套模板不是只认得自己那一帧。"""
        got = self._identities()[8]

        self.assertIsNotNone(got, "格 8 的 1 星美人鱼认不出")
        self.assertEqual(got.hero, "美人鱼")

    def test_另一局的留出帧也认得出(self):
        """朝左那张模板只裁自一帧，换一局仍要认得出——实测 0.778。"""
        got = self._identities(self._OTHER)[11]

        self.assertIsNotNone(got, "另一局的 1 星美人鱼（朝左）认不出")
        self.assertEqual(got.hero, "美人鱼")

    def test_另一个朝向也认得出(self):
        """**两种朝向不是镜像关系**：手持的竖琴大小、头发甩向都不同，
        拿朝左那张翻转过来只有 0.354（门槛 0.45），够不着。所以两个朝向
        各要一张真素材，而不是「裁一张、镜像一张」。
        """
        got = self._identities(self._OTHER)[4]

        self.assertIsNotNone(got, "朝右的 1 星美人鱼认不出")
        self.assertEqual(got.hero, "美人鱼")


class 暴风一列要认得住Tests(unittest.TestCase):
    """使用者逐格确认：这一帧右侧棋盘的格 5/7/9/10 **全是暴风**，没有剑仙。

    加这一条不是因为它现在判错了——四格都判对。加它是因为**余量薄**：
    绝对分 0.478~0.511，门槛 0.45，只剩 0.03~0.06；领先剑仙 0.055~0.140。
    这一带正是「换个动画帧就翻」的地方，而翻过去的两种后果都不响：
    掉到门槛下 = 那一格对程序不存在（`hero_count` 少一个）；
    翻成剑仙 = 拿别人的合成规则去配对（使用者的方案里剑仙配着「最少保留 4、
    棋盘未满不合成」，暴风配的是另一套）。

    所以这条守的是**结论**而不是分数：分数会随素材微调而变，判成谁不能变。
    """

    _SHOT = "用户游戏截图/测试/队员-1星美人鱼朝右_格4_朝左_格11.png"
    #: 使用者标注（2026-08-07）。星级由 `star_detector` 独立判据复核：
    #: 格 5 是 2 星，其余三格是 3 星。
    _STORM_SLOTS = (5, 7, 9, 10)

    def _identities(self):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        frame = Image.open(self._SHOT).convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        board = BoardDetector.build().detect(frame, mirrored=True)
        return HeroDetector.build().identify_board(frame, board, mirrored=True)

    def test_四格都认成暴风(self):
        identities = self._identities()

        for slot in self._STORM_SLOTS:
            with self.subTest(格=slot):
                got = identities[slot]

                self.assertIsNotNone(got, f"格 {slot} 认不出，这一格对程序就不存在了")
                self.assertEqual(got.hero, "暴风")

    def test_一个都不许认成剑仙(self):
        """认错人的后果是拿另一套合成规则去配对，而日志上看一切正常。"""
        identities = self._identities()

        认成剑仙 = [s for s in self._STORM_SLOTS
                    if identities[s] is not None and identities[s].hero == "剑仙"]

        self.assertEqual(认成剑仙, [])

    def test_三星那三格要认成三星暴风(self):
        """余量薄的根子在模板：`暴风_3星_朝左` 原先 51x50，把台座一起裁了进去。

        台座每一格都有，共用内容对谁都高——所以它既抬不高自己、又抬高了别人。
        换成贴着格子上沿的 47x36 之后，两个**留出格**（格 7、格 10，都是 3 星）
        从 0.478/0.484 升到 0.611/0.974，而非暴风的格子最高只有 0.312。
        """
        from wechat_helper.star_detector import StarDetector
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        frame = Image.open(self._SHOT).convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        star = StarDetector.build()

        for slot in (7, 10):
            with self.subTest(格=slot):
                got = star.detect(frame, slot, "暴风", mirrored=True)

                self.assertIsNotNone(got)
                self.assertEqual(got.star, 3)

    def test_三星暴风的留出格分数要够高(self):
        """守的是**余量**：门槛 0.45，原先只剩 0.03，一个动画帧就能翻掉。"""
        import cv2
        import numpy as np

        from wechat_helper.board_detector import slot_region_for
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        frame = Image.open(self._SHOT).convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        gray = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY)
        detector = HeroDetector.build()

        for slot in (7, 10):
            with self.subTest(格=slot):
                window = detector._search_window(  # noqa: SLF001
                    gray, slot_region_for(slot, mirrored=True)
                )
                best = max(
                    float(cv2.matchTemplate(window, t.image, cv2.TM_CCOEFF_NORMED).max())
                    for t in detector._templates  # noqa: SLF001
                    if t.hero == "暴风"
                    and t.image.shape[0] <= window.shape[0]
                    and t.image.shape[1] <= window.shape[1]
                )

                self.assertGreaterEqual(best, 0.55, msg="余量太薄，换个动画帧就翻")


class 皮肤子目录Tests(unittest.TestCase):
    """`英雄/{英雄}/{皮肤}/` —— 同一个英雄的多套皮肤各占一个子目录。

    **程序把所有皮肤一起加载，不看配置。** 判定本来就是「取该英雄全部模板的
    最高分」（见模块说明），多一套皮肤就是多几张候选，穿哪套都认得出。

    不做「配置指定皮肤、只比那一套」是因为两者的失效方式不对称：配错了的表现
    不是「认不出」，而是**认成另一个人**（别的英雄的模板可能刚好越过 0.45），
    然后整局按错误身份去合成，而日志上完全看不出来。实测多加一倍模板只多花
    28 ms／帧（41→82 张，54→82 ms），而截图间隔是 800~1600 ms——省下的那点
    时间买不到这个风险。真要收窄，把不用的皮肤目录挪走即可，**素材在不在就是
    唯一权威**，物理上配不错。
    """

    def test_皮肤子目录里的模板会被加载(self):
        import numpy as np

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "海王" / "圣诞老人").mkdir(parents=True)
            块 = np.zeros((20, 20, 3), dtype=np.uint8)
            块[5:15, 5:15] = 255
            Image.fromarray(块).save(root / "海王" / "圣诞老人" / "海王_1星_朝左.png")

            detector = HeroDetector.build(root)

            self.assertEqual(
                ["海王"], sorted({t.hero for t in detector._templates})
            )

    def test_棋盘参考图不会被当成英雄模板(self):
        """`build` 从一层 glob 改成递归之后，`棋盘+英雄/` 就落进搜索范围了——
        那个目录里是整幅棋盘图，混进单格模板会让每一格都拿它去比。
        """
        detector = HeroDetector.build()

        self.assertNotIn("棋盘+英雄", {t.hero for t in detector._templates})
