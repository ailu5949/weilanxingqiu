# -*- coding: utf-8 -*-
"""界面状态识别模块。

默认评分器（:class:`ImageMatcher`）基于 Pillow 逐像素差异，实现简单但
对动画、数字变化、特效、轻微压缩噪声与位置偏差较敏感。正式识别改用
:mod:`wechat_helper.cv_matcher` 提供的 OpenCV 归一化模板匹配后端
（:class:`~wechat_helper.cv_matcher.CvImageMatcher`），可通过
:func:`create_image_matcher` 或 `StateRecognizer(..., backend="opencv")`
接入，两种后端遵循相同的 `score(frame, reference, region) -> float`
接口，因此 `StateRecognizer` 本身无需感知具体使用哪种评分算法。
"""
from dataclasses import dataclass
from typing import Iterable

from PIL import Image, ImageChops, ImageStat


@dataclass(frozen=True)
class PageSignature:
    state: str
    reference: Image.Image
    region: tuple[int, int, int, int]
    threshold: float


class ImageMatcher:
    def score(
        self,
        frame: Image.Image,
        reference: Image.Image,
        region: tuple[int, int, int, int],
    ) -> float:
        left, top, right, bottom = region
        frame_crop = frame.crop(region).convert("RGB")
        reference_crop = reference.crop(region).convert("RGB")
        if frame_crop.size != reference_crop.size:
            reference_crop = reference_crop.resize(frame_crop.size, Image.Resampling.BILINEAR)
        difference = ImageChops.difference(frame_crop, reference_crop)
        mean_difference = sum(ImageStat.Stat(difference).mean) / 3
        return max(0.0, min(1.0, 1.0 - mean_difference / 255.0))


def create_image_matcher(backend: str = "pillow"):
    """按 `backend` 创建评分器：`"pillow"` 返回 :class:`ImageMatcher`（逐像素
    差异评分，默认），`"opencv"` 返回 :class:`~wechat_helper.cv_matcher.
    CvImageMatcher`（OpenCV 归一化模板匹配评分，正式识别推荐）。

    延迟导入 `cv_matcher` 是为了让默认（Pillow）路径不强制依赖 `cv2`，
    只有显式选择 OpenCV 后端时才会触发导入。
    """
    if backend == "pillow":
        return ImageMatcher()
    if backend == "opencv":
        from wechat_helper.cv_matcher import CvImageMatcher

        return CvImageMatcher()
    raise ValueError(f"未知的评分器后端：{backend!r}，可选值为 'pillow' 或 'opencv'")


class StateRecognizer:
    def __init__(
        self,
        signatures: Iterable[PageSignature],
        matcher: ImageMatcher | None = None,
        backend: str = "pillow",
    ):
        self.signatures = list(signatures)
        self.matcher = matcher or create_image_matcher(backend)

    def detect(self, frame: Image.Image) -> tuple[str, float]:
        best_state = "UNKNOWN"
        best_score = 0.0
        for signature in self.signatures:
            score = self.matcher.score(frame, signature.reference, signature.region)
            if score >= signature.threshold and score > best_score:
                best_state = signature.state
                best_score = score
        return best_state, best_score
