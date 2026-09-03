# -*- coding: utf-8 -*-
"""``wechat_helper.mount_detector``：战斗页右侧的坐骑技能图标 + 顶部波次。

素材来自 `用户游戏截图/战斗技能/` 那四张（每张显示一个技能，正好印证「用了
前一个后一个才出现」）。四张都是 561x1040，与参考尺度差 6.2%——星级模板那个
bug 刚栽在这上面，所以这里从一开始就归一化，并且**用非取材截图验证**。

实测（模板对四张取材图对角 1.000；下面这些是非取材的独立样本）：

  队员战斗图2.png        喜从天降 0.911  次高 幽冥践踏 0.420
  队员战斗图3.png        喜从天降 0.934  次高 幽冥践踏 0.437
  美人鱼3星在3号位.png    喜从天降 0.955  次高 幽冥践踏 0.427

没有图标的战斗页最高分 0.104~0.197，与命中分之间隔着 0.7 的空档。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.mount_detector import MountSkillDetector, WaveReader


def _frame(path: str) -> Image.Image:
    with Image.open(path) as source:
        return source.convert("RGB")


class MountIconTests(unittest.TestCase):
    """图标识别。**测试用的截图一律不是取材那一张**，否则只是拿模板和自己比。"""

    _HELD_OUT = (
        "用户游戏截图/测试/队员战斗图2.png",
        "用户游戏截图/测试/队员战斗图3.png",
        "用户游戏截图/测试/美人鱼3星在3号位.png",
    )
    _NO_ICON = (
        "用户游戏截图/组队当队员/右侧队员1号位是4星美人鱼.png",
        "英雄/棋盘+英雄/7个英雄_雪姬_2星.png",
        "状态/战斗胜利.png",
    )

    def test_recognises_the_icon_on_held_out_screenshots(self):
        detector = MountSkillDetector.build()

        for path in self._HELD_OUT:
            with self.subTest(path):
                icon = detector.detect(_frame(path))
                self.assertIsNotNone(icon, msg="这张图上有坐骑技能图标")
                self.assertEqual(icon.skill, "喜从天降")

    def test_says_nothing_when_no_icon_is_showing(self):
        """认错的代价是白放一个技能（一局只有一次），所以宁可说没有。"""
        detector = MountSkillDetector.build()

        for path in self._NO_ICON:
            with self.subTest(path):
                self.assertIsNone(detector.detect(_frame(path)))

    def test_every_source_screenshot_is_recognised_as_itself(self):
        """四张取材图各认各的——这一条守的是「取材没裁错技能」。

        星级模板栽过这个跟头：格位错一格，模板拍的是别的英雄却贴着正确标签，
        自比照样 1.000。这里四个技能互相之间也要比，对角必须是自己。
        """
        detector = MountSkillDetector.build()
        cases = {
            "01坐骑技能-幽冥践踏.png": "幽冥践踏",
            "02坐骑技能-喜从天降.png": "喜从天降",
            "03坐骑技能-仙人天降.png": "仙人天降",
            "04坐骑技能-雄鹦出击.png": "雄鹦出击",
        }

        for name, skill in cases.items():
            with self.subTest(skill):
                icon = detector.detect(_frame(f"用户游戏截图/战斗技能/{name}"))
                self.assertIsNotNone(icon)
                self.assertEqual(icon.skill, skill)

    def test_图标弹动画放大时照样认得出(self):
        """**这个图标会「弹一下」，尺寸在 68x76 ↔ 77x86 之间变。**

        实机 2026-08-29 查出来的：四张取材图里三张的六边形是 68x76，唯独
        `03坐骑技能-仙人天降.png` 是 77x86（大 13%），而四张的客户区尺寸完全一样
        （561x1040）——所以不是缩放，是动画顶点。

        后果极难认：那张模板从建立起就只认识「弹到最大」的那一帧，稳态时匹配
        只有 **0.246**（门槛 0.70）。于是「仙人天降」从上线起**一次都没被认出来**，
        84 张实机战斗帧里它一次都没出现过——而使用者看到的是「配了第 7 波却从不
        释放」，连报三次。**自比 1.000 什么也证明不了**，这是同一课的第 N 次。

        模板匹配没有尺度不变性，所以识别器要在一小段尺度范围里找。
        """
        detector = MountSkillDetector.build()

        for name, skill in (
            ("03坐骑技能-仙人天降.png", "仙人天降"),   # 动画顶点那一帧
            ("02坐骑技能-喜从天降.png", "喜从天降"),   # 稳态
        ):
            with self.subTest(skill):
                icon = detector.detect(_frame(f"用户游戏截图/战斗技能/{name}"))
                self.assertIsNotNone(icon, "认不出来")
                self.assertEqual(skill, icon.skill)

    def test_the_click_point_lands_on_the_icon(self):
        """点击点是命中位置的中心，不是登记的固定坐标。"""
        icon = MountSkillDetector.build().detect(_frame(self._HELD_OUT[0]))

        self.assertIsNotNone(icon)
        x, y = icon.point
        self.assertTrue(500 < x < 596, msg=f"横坐标落在图标外：{x}")
        self.assertTrue(560 < y < 660, msg=f"纵坐标落在图标外：{y}")


class WaveTests(unittest.TestCase):
    """顶部「波次: N」。数字是深底白字，与银币那套共用同一批字模。

    区域刻意只取冒号右边那一段：「波次」两个汉字同样是白色，一起切进来会被
    当成字形，整行就读不出了。胶囊里的内容是**居中**的，所以位数一多就整体
    左移——区域按 3 位数留够（实测 1 位在 x 324~332、2 位在 318~338）。
    """

    def test_reads_a_single_digit_wave(self):
        reader = WaveReader.build()

        self.assertEqual(
            reader.read(_frame("用户游戏截图/战斗技能/01坐骑技能-幽冥践踏.png")), 1
        )

    def test_reads_a_two_digit_wave(self):
        reader = WaveReader.build()

        self.assertEqual(
            reader.read(_frame("用户游戏截图/测试/美人鱼3星在3号位.png")), 11
        )

    def test_reads_the_same_wave_from_a_differently_sized_capture(self):
        """整窗截图（多出顶上 40 像素标题栏）裁成客户区后照样读得出。"""
        with Image.open("用户游戏截图/组队当队员/右侧队员1号位是4星美人鱼-2.png") as source:
            frame = source.convert("RGB").crop((0, 40, 561, 1080))

        self.assertIsNotNone(WaveReader.build().read(frame))


if __name__ == "__main__":
    unittest.main()
