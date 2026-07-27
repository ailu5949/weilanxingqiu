# -*- coding: utf-8 -*-
"""OpenCV 模板匹配视觉适配器。

游戏画面中存在动画、数字变化、特效、轻微压缩噪声与位置偏差，逐像素
差异评分（见 :mod:`wechat_helper.recognizer` 中的 Pillow 实现）容易
在这些场景下误判。本模块改用 OpenCV 的归一化模板匹配
（`cv2.matchTemplate` + `cv2.TM_CCOEFF_NORMED`）作为更鲁棒的正式识别
方案，并提供：

- :class:`TemplateMatcher`：支持为同一目标（按钮、技能标题、英雄图标、
  弹窗等）注册多个模板，取所有模板中的最高分；不同尺寸的模板会先
  归一化到统一比较尺寸再参与匹配（:meth:`TemplateMatcher.match`）；
  相对区域（:class:`~wechat_helper.vision.Region`）换算为像素后一旦
  越界，直接返回失败，不抛异常、不做裁剪凑合；对于“大区域中定位小
  图标/按钮精确位置”的场景（宝箱识别、强化卡片分割等），还提供
  :meth:`TemplateMatcher.locate`：保持模板原始尺寸（不缩放搜索图），
  用 `cv2.matchTemplate` 滑动窗口 + `cv2.minMaxLoc` 求出模板在区域内
  的精确匹配子位置；
- :class:`CvImageMatcher`：与 :class:`wechat_helper.recognizer.
  ImageMatcher` 接口兼容的评分器，可作为 `StateRecognizer` 的替代
  后端；
- :func:`pil_to_gray_ndarray`：统一处理 PIL 图像与 OpenCV ndarray 之间
  的转换（含 RGB→BGR→灰度的通道顺序转换）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import cv2
import numpy as np
from PIL import Image

from wechat_helper.vision import Region

# 不同尺寸的模板/ROI 在参与匹配前统一缩放到的比较尺寸。
# 尺寸越大，细节保留越多但计算越慢；64x64 对按钮/图标/弹窗类小图已足够。
_DEFAULT_NORMALIZE_SIZE = (64, 64)


def pil_to_gray_ndarray(image: Image.Image) -> np.ndarray:
    """将 PIL 图像转换为 OpenCV 灰度 ndarray（形状为 `(height, width)`）。

    PIL 图像的像素通道默认按 RGB 顺序排列，而 OpenCV 的灰度转换系数
    （`cv2.COLOR_BGR2GRAY`／`cv2.COLOR_RGB2GRAY`）对红蓝通道的加权不同。
    这里先显式转换为 RGB，再走 `cv2.cvtColor(..., COLOR_RGB2GRAY)` 一步
    转灰度，避免把 RGB 数组误当 BGR 处理导致的通道错位。
    """
    rgb_array = np.array(image.convert("RGB"))
    gray_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2GRAY)
    return gray_array


def _normalized_cross_correlation_score(source_gray: np.ndarray, template_gray: np.ndarray) -> float:
    """对两张已归一化到相同尺寸的灰度图做 `TM_CCOEFF_NORMED` 匹配，返回单一分值。

    两张输入尺寸相同时，`cv2.matchTemplate` 的结果是 1x1 矩阵，取其唯一
    元素即为整幅图之间的归一化互相关系数。若模板或图像区域接近纯色
    （方差趋近于 0），OpenCV 可能返回 NaN，这里统一钳制为 0 分并把结果
    裁剪到 [0, 1] 区间，避免异常分值污染后续的“取最高分”逻辑。
    """
    result = cv2.matchTemplate(source_gray, template_gray, cv2.TM_CCOEFF_NORMED)
    score = float(np.nan_to_num(result, nan=0.0).max())
    return max(0.0, min(1.0, score))


@dataclass(frozen=True)
class Detection:
    """一次模板匹配的结果。"""

    name: str
    score: float
    box: tuple[int, int, int, int]  # 匹配区域的像素坐标 (left, top, right, bottom)


class TemplateMatcher:
    """基于 OpenCV 归一化模板匹配的多模板匹配器。

    可以为同一个目标名称（例如 `"按钮_开始战斗"`、`"技能标题_千刃横飞"`、
    `"英雄图标_暴风"`、`"弹窗_胜利结算"`）注册任意多个模板：不同皮肤、
    不同分辨率截图、不同压缩质量导出的素材都可以一起注册，匹配时自动
    取所有模板中的最高分作为最终结果。
    """

    def __init__(self, *, normalize_size: tuple[int, int] = _DEFAULT_NORMALIZE_SIZE):
        self._normalize_size = normalize_size
        self._templates: dict[str, list[np.ndarray]] = {}
        # 保留未缩放的原始灰度模板，供 :meth:`locate` 做滑动窗口精确定位使用；
        # `match`（整体归一化比较）与 `locate`（原始尺寸滑动匹配）用途不同，
        # 因此两份数据都保留，注册一次同时写入。
        self._raw_templates: dict[str, list[np.ndarray]] = {}

    def register(self, name: str, template: Image.Image) -> None:
        """为 `name` 注册一个模板图像（可多次调用为同一名称注册多个模板）。"""
        gray = pil_to_gray_ndarray(template)
        normalized = cv2.resize(gray, self._normalize_size, interpolation=cv2.INTER_LINEAR)
        self._templates.setdefault(name, []).append(normalized)
        self._raw_templates.setdefault(name, []).append(gray)

    def register_many(self, name: str, templates: Iterable[Image.Image]) -> None:
        """批量为 `name` 注册多个模板，等价于多次调用 :meth:`register`。"""
        for template in templates:
            self.register(name, template)

    def match(
        self,
        frame: Image.Image,
        name: str,
        region: Region,
        *,
        threshold: float,
    ) -> Detection | None:
        """在 `frame` 的 `region`（相对坐标）内查找 `name` 对应的最佳模板匹配。

        返回 ``None`` 的情况：

        - `name` 尚未注册任何模板；
        - `region` 换算为像素后越界（超出 `frame` 尺寸）或宽高非正——
          此时直接判定失败，不抛异常，也不会裁剪凑合出一个更小的区域；
        - 所有已注册模板中的最高分仍低于 `threshold`。
        """
        templates = self._templates.get(name)
        if not templates:
            return None

        frame_gray = pil_to_gray_ndarray(frame)
        image_height, image_width = frame_gray.shape
        left, top, right, bottom = region.to_pixels(image_width, image_height)

        if left < 0 or top < 0 or right > image_width or bottom > image_height or right <= left or bottom <= top:
            return None  # ROI 越界或退化为空区域，直接判定失败

        roi_gray = frame_gray[top:bottom, left:right]
        roi_normalized = cv2.resize(roi_gray, self._normalize_size, interpolation=cv2.INTER_LINEAR)

        best_score = max(
            _normalized_cross_correlation_score(roi_normalized, template) for template in templates
        )

        if best_score < threshold:
            return None
        return Detection(name=name, score=best_score, box=(left, top, right, bottom))

    def locate(
        self,
        frame: Image.Image,
        name: str,
        region: Region,
        *,
        threshold: float,
        scale: float = 1.0,
    ) -> Detection | None:
        """在 `frame` 的 `region`（相对坐标）内滑动窗口精确定位模板子位置。

        与 :meth:`match` 的“整体缩放到统一尺寸再比较”不同，本方法不缩放
        搜索区域，模板保持原始尺寸参与匹配（可选通过 `scale` 对模板本身
        等比缩放，默认为 1.0 即不缩放），用
        `cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)` 在 ROI
        内滑动，再用 `cv2.minMaxLoc` 取相关性最高的位置，返回的
        `Detection.box` 是模板在整张 `frame` 中的精确像素框（而非整个
        ROI），适用于“大区域中定位小图标/按钮”的场景（宝箱识别、强化
        卡片分割、区域内多个可点击按钮定位等）。

        同一 `name` 注册了多个模板时，取所有模板中相关性最高的匹配位置。

        返回 ``None`` 的情况：

        - `name` 尚未注册任何模板；
        - `region` 换算为像素后越界或退化为空区域（判定逻辑与 :meth:`match`
          一致）；
        - 所有已注册模板（按 `scale` 缩放后）均大于 ROI，无法滑动匹配；
        - 最高分仍低于 `threshold`。
        """
        raw_templates = self._raw_templates.get(name)
        if not raw_templates:
            return None

        frame_gray = pil_to_gray_ndarray(frame)
        image_height, image_width = frame_gray.shape
        left, top, right, bottom = region.to_pixels(image_width, image_height)

        if left < 0 or top < 0 or right > image_width or bottom > image_height or right <= left or bottom <= top:
            return None  # ROI 越界或退化为空区域，直接判定失败

        roi_gray = frame_gray[top:bottom, left:right]
        roi_height, roi_width = roi_gray.shape

        best_score = -1.0
        best_box: tuple[int, int, int, int] | None = None
        for template_gray in raw_templates:
            template = template_gray
            if scale != 1.0:
                scaled_width = max(1, round(template_gray.shape[1] * scale))
                scaled_height = max(1, round(template_gray.shape[0] * scale))
                template = cv2.resize(
                    template_gray, (scaled_width, scaled_height), interpolation=cv2.INTER_LINEAR
                )

            template_height, template_width = template.shape
            if template_height > roi_height or template_width > roi_width:
                continue  # 模板比搜索区域还大，无法滑动匹配，跳过该模板

            result = cv2.matchTemplate(roi_gray, template, cv2.TM_CCOEFF_NORMED)
            result = np.nan_to_num(result, nan=0.0)
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
            score = max(0.0, min(1.0, float(max_val)))
            if score > best_score:
                loc_x, loc_y = max_loc
                best_score = score
                best_box = (
                    left + loc_x,
                    top + loc_y,
                    left + loc_x + template_width,
                    top + loc_y + template_height,
                )

        if best_box is None or best_score < threshold:
            return None
        return Detection(name=name, score=best_score, box=best_box)


class CvImageMatcher:
    """与 :class:`wechat_helper.recognizer.ImageMatcher` 接口兼容的 OpenCV 评分器。

    实现相同的 `score(frame, reference, region) -> float` 签名（`region`
    为像素坐标元组 `(left, top, right, bottom)`），可直接替换
    `StateRecognizer` 的评分后端，使状态识别对游戏动画、数字变化、
    特效与轻微压缩噪声更鲁棒，而不需要改动 `StateRecognizer` 的调用方式。
    """

    def __init__(self, *, normalize_size: tuple[int, int] = _DEFAULT_NORMALIZE_SIZE):
        self._normalize_size = normalize_size

    def score(
        self,
        frame: Image.Image,
        reference: Image.Image,
        region: tuple[int, int, int, int],
    ) -> float:
        frame_gray = pil_to_gray_ndarray(frame.crop(region))
        reference_gray = pil_to_gray_ndarray(reference.crop(region))

        if frame_gray.size == 0 or reference_gray.size == 0:
            return 0.0  # 空区域（宽或高为 0）直接判定不相似，避免传给 OpenCV 触发异常

        # PIL 的 crop 会按给定 box 尺寸返回结果（越界部分自动补黑边），
        # 因此两者尺寸理论上总是一致；这里仍保留归一化缩放作为防御性处理，
        # 兼容未来直接传入不同尺寸图像的调用方式。
        frame_normalized = cv2.resize(frame_gray, self._normalize_size, interpolation=cv2.INTER_LINEAR)
        reference_normalized = cv2.resize(reference_gray, self._normalize_size, interpolation=cv2.INTER_LINEAR)

        return _normalized_cross_correlation_score(frame_normalized, reference_normalized)
