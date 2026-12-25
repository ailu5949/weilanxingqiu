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

    def match_tolerant(
        self,
        frame: Image.Image,
        name: str,
        region: Region,
        *,
        threshold: float,
        padding: float,
        frame_gray: np.ndarray | None = None,
    ) -> Detection | None:
        """在 `region` 四周留出 `padding` 的搜索余量做滑动匹配，模板跟随画面尺度。

        专为**固定位置的页面锚点**设计，弥补另外两个方法各自的盲区：

        - :meth:`match` 把区域与模板一起拉到统一比较尺寸后整体求相关，尺度
          变化无所谓，但没有任何平移容差——实测游戏里 47×29 像素的"波次"
          标签平移 1 像素，得分就从 1.000 掉到 0.485，2 像素掉到 0.068。
          小区域被拉伸后，一个像素的错位会被同比例放大。
        - :meth:`locate` 能滑动，因而容忍平移，但模板保持注册时的原始像素
          尺寸，画面分辨率一变就匹配不上。

        真实采集里两种情况是叠加出现的：画面先从实际客户区尺寸等比缩放到
        参考尺度，缩放取整后与参考图往往还差一两个像素。因此这里先把模板
        缩放到"该锚点区域在本帧中应有的像素尺寸"，再在扩了 `padding`
        （相对画面宽高的比例）的搜索框内滑动取最高分。

        `padding` 是**容错余量而非放开搜索范围**：它只应覆盖像素级抖动，
        取值过大会让锚点在画面里到处找相似图案，反而制造误判。

        返回的 `Detection.box` 是模板在整张 `frame` 中的精确像素框。
        返回 ``None`` 的条件与 :meth:`match` 一致（未注册、区域越界、
        模板比搜索框还大、最高分低于 `threshold`）。

        `frame_gray` 是调用方已经转好的**同一帧**灰度图。同一帧要比很多个锚点时
        必须传它——整帧转灰度比匹配本身贵得多。
        """
        raw_templates = self._raw_templates.get(name)
        if not raw_templates:
            return None

        if frame_gray is None:
            frame_gray = pil_to_gray_ndarray(frame)
        image_height, image_width = frame_gray.shape
        left, top, right, bottom = region.to_pixels(image_width, image_height)

        if left < 0 or top < 0 or right > image_width or bottom > image_height or right <= left or bottom <= top:
            return None  # ROI 越界或退化为空区域，直接判定失败

        # 搜索框 = 锚点区域四周各扩 padding，并夹回画面范围内。
        pad_x = round(padding * image_width)
        pad_y = round(padding * image_height)
        search_left = max(0, left - pad_x)
        search_top = max(0, top - pad_y)
        search_right = min(image_width, right + pad_x)
        search_bottom = min(image_height, bottom + pad_y)
        roi_gray = frame_gray[search_top:search_bottom, search_left:search_right]
        roi_height, roi_width = roi_gray.shape

        # 模板要缩放到的目标尺寸：锚点区域在**本帧**中的实际像素大小。
        target_width = max(1, right - left)
        target_height = max(1, bottom - top)

        best_score = -1.0
        best_box: tuple[int, int, int, int] | None = None
        for template_gray in raw_templates:
            template = template_gray
            if template.shape != (target_height, target_width):
                template = cv2.resize(
                    template_gray, (target_width, target_height), interpolation=cv2.INTER_LINEAR
                )

            if template.shape[0] > roi_height or template.shape[1] > roi_width:
                continue  # 模板比搜索框还大，无法滑动匹配，跳过该模板

            result = cv2.matchTemplate(roi_gray, template, cv2.TM_CCOEFF_NORMED)
            result = np.nan_to_num(result, nan=0.0)
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
            score = max(0.0, min(1.0, float(max_val)))
            if score > best_score:
                loc_x, loc_y = max_loc
                best_score = score
                best_box = (
                    search_left + loc_x,
                    search_top + loc_y,
                    search_left + loc_x + template.shape[1],
                    search_top + loc_y + template.shape[0],
                )

        if best_box is None or best_score < threshold:
            return None
        return Detection(name=name, score=best_score, box=best_box)

    def locate_all(
        self,
        frame: Image.Image,
        name: str,
        region: Region,
        *,
        threshold: float,
        limit: int = 32,
        scale: float = 1.0,
    ) -> tuple[Detection, ...]:
        """把 `region` 内**每一处**匹配都找出来，不只是最高分那一个。

        用于同一个图案在区域里重复出现、而要挑其中特定一个的场景：招募频道里
        每张队伍卡片都有一个一模一样的「加入」按钮，要点的是**最底部**那个
        （列表动态刷新，最新的队伍在最下面），而最底部那个未必得分最高。

        返回的框互不重叠：`cv2.matchTemplate` 在真实匹配位置周围一两个像素处
        分数同样很高，不抑制的话一个按钮会被报成十几个。这里取到一个峰值后就
        把它周围一个模板大小的邻域清零，再找下一个。

        `limit` 是**硬上限**而不是调优项：这是个常驻程序，阈值一旦配低（或
        换了张对比度很低的画面），不封顶就会一次返回上万个框。达到上限时按
        分数从高到低保留。找不到任何匹配返回空元组——招募列表可能真的一个
        队伍都没有，那不是异常。
        """
        raw_templates = self._raw_templates.get(name)
        if not raw_templates or limit <= 0:
            return ()

        frame_gray = pil_to_gray_ndarray(frame)
        image_height, image_width = frame_gray.shape
        left, top, right, bottom = region.to_pixels(image_width, image_height)

        if left < 0 or top < 0 or right > image_width or bottom > image_height or right <= left or bottom <= top:
            return ()

        roi_gray = frame_gray[top:bottom, left:right]
        roi_height, roi_width = roi_gray.shape

        found: list[Detection] = []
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
                continue

            result = cv2.matchTemplate(roi_gray, template, cv2.TM_CCOEFF_NORMED)
            result = np.nan_to_num(result, nan=0.0)

            while len(found) < limit:
                _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                score = max(0.0, min(1.0, float(max_val)))
                if score < threshold:
                    break
                loc_x, loc_y = max_loc
                found.append(
                    Detection(
                        name=name,
                        score=score,
                        box=(
                            left + loc_x,
                            top + loc_y,
                            left + loc_x + template_width,
                            top + loc_y + template_height,
                        ),
                    )
                )
                # 抑制这一处峰值周围一个模板大小的邻域，避免同一个目标被重复报出。
                suppress_left = max(0, loc_x - template_width // 2)
                suppress_top = max(0, loc_y - template_height // 2)
                result[
                    suppress_top : loc_y + template_height // 2 + 1,
                    suppress_left : loc_x + template_width // 2 + 1,
                ] = -1.0

        found.sort(key=lambda detection: detection.score, reverse=True)
        return tuple(found[:limit])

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
