# -*- coding: utf-8 -*-
"""``wechat_helper.cv_matcher`` 的单元测试。

测试图像全部由 numpy/PIL 程序化生成（固定随机种子，保证可复现），
不依赖任何真实游戏截图，确保 CI 环境可稳定重复运行。
"""
import unittest

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import CvImageMatcher, Detection, TemplateMatcher, pil_to_gray_ndarray
from wechat_helper.recognizer import PageSignature, StateRecognizer, create_image_matcher
from wechat_helper.vision import Region


def _pattern_image(width: int, height: int, seed: int) -> Image.Image:
    """生成带纹理的可复现测试图像（避免纯色导致归一化互相关退化为 NaN）。

    先生成一张很小的随机色块网格，再用双三次插值放大到目标尺寸，得到
    平滑但非纯色的“色块”纹理。相比逐像素独立随机噪声，这种低频纹理在
    经过缩放（归一化到统一比较尺寸）后仍能保留可识别的结构，用于验证
    “不同尺寸模板归一化后仍应高分匹配”这一场景；逐像素随机噪声不具备
    这种跨尺度一致性，不适合作为该场景的测试素材。
    """
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, size=(8, 8, 3), dtype=np.uint8)
    small_image = Image.fromarray(small, mode="RGB")
    return small_image.resize((width, height), Image.Resampling.BICUBIC)


def _noise_patch(width: int, height: int, seed: int) -> Image.Image:
    """生成逐像素独立随机噪声图像。

    与 :func:`_pattern_image` 的平滑纹理相反，这里刻意使用高频、逐像素
    独立的噪声：把这种噪声块贴到一张低频平滑背景图上，`cv2.matchTemplate`
    的滑动窗口匹配在贴图位置会形成极其尖锐、唯一的相关性峰值（背景本身
    的低频结构与噪声几乎不相关），非常适合验证“滑动窗口精确定位”功能——
    如果定位到了错误的位置，分数会明显偏低，测试能可靠地区分对错。
    """
    rng = np.random.default_rng(seed)
    array = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    return Image.fromarray(array, mode="RGB")


class TemplateMatcherTests(unittest.TestCase):
    def test_same_template_matches_itself_with_score_near_one(self):
        matcher = TemplateMatcher()
        template = _pattern_image(40, 40, seed=1)
        matcher.register("按钮_开始战斗", template)

        detection = matcher.match(template, "按钮_开始战斗", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsInstance(detection, Detection)
        self.assertGreaterEqual(detection.score, 0.99)
        self.assertEqual(detection.name, "按钮_开始战斗")
        self.assertEqual(detection.box, (0, 0, 40, 40))

    def test_clearly_different_template_scores_below_threshold(self):
        matcher = TemplateMatcher()
        template = _pattern_image(32, 32, seed=2)
        frame = _pattern_image(32, 32, seed=3)
        matcher.register("弹窗_胜利结算", template)

        detection = matcher.match(frame, "弹窗_胜利结算", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsNone(detection)

    def test_differently_sized_template_still_matches_after_normalization(self):
        matcher = TemplateMatcher()
        source = _pattern_image(64, 64, seed=4)
        # 同一素材的不同尺寸切图（例如美术导出的缩略图），归一化后应仍能高分匹配。
        small_template = source.resize((20, 30), Image.Resampling.BILINEAR)
        matcher.register("技能标题_千刃横飞", small_template)

        detection = matcher.match(source, "技能标题_千刃横飞", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsNotNone(detection)
        self.assertGreaterEqual(detection.score, 0.9)

    def test_roi_out_of_bounds_returns_none_without_raising(self):
        matcher = TemplateMatcher()
        template = _pattern_image(10, 10, seed=5)
        frame = _pattern_image(20, 20, seed=5)
        matcher.register("英雄图标_暴风", template)
        # x + width = 0.8 + 0.5 = 1.3，换算像素后超出 20x20 画面右边界。
        out_of_bounds_region = Region(0.8, 0.8, 0.5, 0.5)

        detection = matcher.match(frame, "英雄图标_暴风", out_of_bounds_region, threshold=0.5)

        self.assertIsNone(detection)

    def test_multiple_templates_registered_take_highest_score(self):
        matcher = TemplateMatcher()
        matching_template = _pattern_image(30, 30, seed=6)
        decoy_template = _pattern_image(30, 30, seed=7)
        frame = matching_template
        matcher.register_many(
            "英雄图标_雪姬",
            [decoy_template, matching_template],
        )

        detection = matcher.match(frame, "英雄图标_雪姬", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsNotNone(detection)
        self.assertGreaterEqual(detection.score, 0.99)

    def test_unregistered_name_returns_none(self):
        matcher = TemplateMatcher()
        frame = _pattern_image(20, 20, seed=8)

        detection = matcher.match(frame, "未注册的名字", Region(0.0, 0.0, 1.0, 1.0), threshold=0.5)

        self.assertIsNone(detection)

    def test_supports_multiple_categories_button_skill_hero_dialog(self):
        # 覆盖 brief 要求的四类目标：按钮、技能标题、英雄图标、弹窗，
        # 每类各注册两张模板，验证互不干扰且各自取最高分。
        matcher = TemplateMatcher()
        categories = {
            "按钮_确认": (_pattern_image(24, 24, seed=10), _pattern_image(24, 24, seed=11)),
            "技能标题_暴风连击": (_pattern_image(24, 24, seed=12), _pattern_image(24, 24, seed=13)),
            "英雄图标_暴风": (_pattern_image(24, 24, seed=14), _pattern_image(24, 24, seed=15)),
            "弹窗_失败结算": (_pattern_image(24, 24, seed=16), _pattern_image(24, 24, seed=17)),
        }
        for name, (decoy, target) in categories.items():
            matcher.register_many(name, [decoy, target])

        for name, (_decoy, target) in categories.items():
            detection = matcher.match(target, name, Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)
            self.assertIsNotNone(detection, msg=f"{name} 应能匹配到自身模板")
            self.assertGreaterEqual(detection.score, 0.99)


class PilToGrayNdarrayTests(unittest.TestCase):
    def test_converts_to_two_dimensional_gray_array(self):
        image = _pattern_image(12, 8, seed=20)

        gray = pil_to_gray_ndarray(image)

        self.assertEqual(gray.shape, (8, 12))
        self.assertEqual(gray.dtype, np.uint8)


class CvImageMatcherTests(unittest.TestCase):
    def test_identical_reference_region_has_score_near_one(self):
        image = _pattern_image(20, 20, seed=30)
        matcher = CvImageMatcher()

        score = matcher.score(image, image, (0, 0, 20, 20))

        self.assertGreaterEqual(score, 0.99)

    def test_different_reference_region_has_lower_score(self):
        image = _pattern_image(20, 20, seed=31)
        other = _pattern_image(20, 20, seed=32)
        matcher = CvImageMatcher()

        score = matcher.score(image, other, (0, 0, 20, 20))

        self.assertLess(score, 0.5)

    def test_recognizer_can_use_opencv_backend_and_returns_highest_matching_state(self):
        image = _pattern_image(20, 20, seed=33)
        other = _pattern_image(20, 20, seed=34)
        recognizer = StateRecognizer(
            [
                PageSignature("MAIN_CITY", image, (0, 0, 20, 20), 0.95),
                PageSignature("COOP_IDLE", other, (0, 0, 20, 20), 0.95),
            ],
            matcher=create_image_matcher("opencv"),
        )

        state, score = recognizer.detect(image)

        self.assertEqual(state, "MAIN_CITY")
        self.assertGreaterEqual(score, 0.95)


class TemplateMatcherLocateTests(unittest.TestCase):
    """`TemplateMatcher.locate` 的滑动窗口精确定位测试。

    覆盖“大区域中定位小图标/按钮”场景（宝箱识别、强化卡片分割等）：
    `Detection.box` 必须是模板在区域内的精确匹配子位置，而不是整个
    搜索区域的外框。
    """

    def test_locate_returns_precise_sub_position_in_large_region(self):
        matcher = TemplateMatcher()
        background = _pattern_image(200, 150, seed=40)
        template = _noise_patch(30, 20, seed=41)
        frame = background.copy()
        paste_x, paste_y = 70, 55
        frame.paste(template, (paste_x, paste_y))
        matcher.register("弹窗_宝箱", template)

        detection = matcher.locate(frame, "弹窗_宝箱", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsInstance(detection, Detection)
        left, top, right, bottom = detection.box
        self.assertAlmostEqual(left, paste_x, delta=2)
        self.assertAlmostEqual(top, paste_y, delta=2)
        self.assertAlmostEqual(right, paste_x + 30, delta=2)
        self.assertAlmostEqual(bottom, paste_y + 20, delta=2)
        self.assertGreaterEqual(detection.score, 0.9)

    def test_locate_returns_none_when_template_larger_than_search_region(self):
        matcher = TemplateMatcher()
        big_template = _noise_patch(300, 300, seed=42)
        frame = _pattern_image(100, 100, seed=43)
        matcher.register("弹窗_宝箱", big_template)

        detection = matcher.locate(frame, "弹窗_宝箱", Region(0.0, 0.0, 1.0, 1.0), threshold=0.5)

        self.assertIsNone(detection)

    def test_locate_returns_none_when_template_absent_from_frame(self):
        matcher = TemplateMatcher()
        template = _noise_patch(20, 20, seed=44)
        # 画面中并未真正出现该模板，最高相关性应远低于阈值。
        frame = _pattern_image(120, 80, seed=45)
        matcher.register("按钮_确认", template)

        detection = matcher.locate(frame, "按钮_确认", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsNone(detection)

    def test_locate_multiple_templates_returns_highest_scoring_position(self):
        matcher = TemplateMatcher()
        background = _pattern_image(150, 120, seed=46)
        decoy_template = _noise_patch(20, 20, seed=47)
        matching_template = _noise_patch(20, 20, seed=48)
        frame = background.copy()
        paste_x, paste_y = 90, 60
        frame.paste(matching_template, (paste_x, paste_y))
        matcher.register_many("英雄图标_雪姬", [decoy_template, matching_template])

        detection = matcher.locate(frame, "英雄图标_雪姬", Region(0.0, 0.0, 1.0, 1.0), threshold=0.9)

        self.assertIsInstance(detection, Detection)
        left, top, right, bottom = detection.box
        self.assertAlmostEqual(left, paste_x, delta=2)
        self.assertAlmostEqual(top, paste_y, delta=2)
        self.assertGreaterEqual(detection.score, 0.9)

    def test_locate_returns_none_for_unregistered_name(self):
        matcher = TemplateMatcher()
        frame = _pattern_image(60, 60, seed=49)

        detection = matcher.locate(frame, "未注册的名字", Region(0.0, 0.0, 1.0, 1.0), threshold=0.5)

        self.assertIsNone(detection)


class TemplateMatcherTolerantTests(unittest.TestCase):
    """`TemplateMatcher.match_tolerant`：既容忍平移，又跟随画面尺度。

    `match` 把区域和模板一起拉到 64×64 后整体求相关，尺度变了没问题，但
    **一个像素的位移就足以让小区域崩掉**——实测游戏里 47×29 的「波次」标签
    平移 1 像素得分从 1.000 掉到 0.485，2 像素掉到 0.068。
    `locate` 反过来：能滑动所以容忍平移，但模板保持原始像素尺寸，画面分辨率
    一变就匹配不上。

    真实采集两种情况同时存在（先等比缩放，再差个一两像素），所以需要一个
    同时处理二者的方法：模板按"该区域在本帧中应有的像素尺寸"缩放，再在
    区域四周留出余量滑动。
    """

    def test_tolerates_a_few_pixels_of_shift(self):
        matcher = TemplateMatcher()
        background = _pattern_image(200, 160, seed=60)
        template = _noise_patch(24, 18, seed=61)
        nominal = Region(0.35, 0.40, 0.12, 0.1125)  # → 像素 (70, 64) 起，24×18
        matcher.register("锚点_波次", template)

        for offset in (-3, -1, 1, 3):
            frame = background.copy()
            frame.paste(template, (70 + offset, 64 + offset))
            with self.subTest(位移=offset):
                detection = matcher.match_tolerant(
                    frame, "锚点_波次", nominal, threshold=0.9, padding=0.03
                )
                self.assertIsInstance(detection, Detection)
                self.assertGreaterEqual(detection.score, 0.9)

    def test_follows_the_frame_scale(self):
        """画面整体等比缩放后，同一套模板仍要认得出来。

        这里的锚点刻意用**低频**图案而非逐像素噪声：真实锚点是文字与图标，
        缩放后结构仍在；高频噪声经过一次重采样就面目全非（见
        :func:`_pattern_image` 的说明），拿它测跨尺度只会测出重采样算法的
        差异，测不出本方法该负责的事。
        """
        matcher = TemplateMatcher()
        background = _pattern_image(200, 160, seed=62)
        reference = background.copy()
        reference.paste(_pattern_image(24, 18, seed=63), (70, 64))
        nominal = Region(0.35, 0.40, 0.12, 0.1125)
        matcher.register("锚点_波次", reference.crop((70, 64, 94, 82)))

        scaled = reference.resize((160, 128), Image.Resampling.LANCZOS)

        detection = matcher.match_tolerant(
            scaled, "锚点_波次", nominal, threshold=0.7, padding=0.03
        )

        self.assertIsInstance(detection, Detection)

    def test_does_not_find_what_is_not_there(self):
        """容忍平移不等于放松判定——画面里没有的东西照样不能命中。"""
        matcher = TemplateMatcher()
        frame = _pattern_image(200, 160, seed=64)
        matcher.register("锚点_波次", _noise_patch(24, 18, seed=65))

        detection = matcher.match_tolerant(
            frame, "锚点_波次", Region(0.35, 0.40, 0.12, 0.1125), threshold=0.9, padding=0.03
        )

        self.assertIsNone(detection)

    def test_search_stays_within_the_padding(self):
        """余量是容错，不是全画面搜索：贴到远处的同款图案不得被认成命中。"""
        matcher = TemplateMatcher()
        background = _pattern_image(200, 160, seed=66)
        template = _noise_patch(24, 18, seed=67)
        frame = background.copy()
        frame.paste(template, (150, 130))  # 离标称位置 (70, 64) 很远
        matcher.register("锚点_波次", template)

        detection = matcher.match_tolerant(
            frame, "锚点_波次", Region(0.35, 0.40, 0.12, 0.1125), threshold=0.9, padding=0.03
        )

        self.assertIsNone(detection)

    def test_returns_none_for_unregistered_name(self):
        matcher = TemplateMatcher()
        frame = _pattern_image(60, 60, seed=68)

        detection = matcher.match_tolerant(
            frame, "未注册的名字", Region(0.0, 0.0, 1.0, 1.0), threshold=0.5, padding=0.03
        )

        self.assertIsNone(detection)


if __name__ == "__main__":
    unittest.main()
