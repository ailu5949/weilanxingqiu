# -*- coding: utf-8 -*-
"""工作流页面状态跟踪。

把 `wechat_helper.page_signatures` 提供的两层能力串联成一条开箱即用的
流水线：

1. 加载 `config/page_signatures.json` 中的多锚点页面签名，并从
   `用户游戏截图/` 目录裁剪锚点模板，构建
   :class:`~wechat_helper.page_signatures.AnchorPageClassifier`
   （见 :func:`build_page_recognizer`）；
2. 用 :class:`WorkflowStateTracker` 包装“单帧多锚点识别 + 连续帧确认”，
   每次截图只需调用一次 :meth:`WorkflowStateTracker.observe`，即可得到
   已过滤掉单帧抖动的当前页面状态。

`min_state_confidence` 默认取自 `wechat_helper.config.load_runtime_config`
（`config/runtime.json`），体现 Task 3 对 Task 1 配置模块的依赖；页面状态
若在 `config/page_signatures.json` 中显式声明了 `min_confidence`，则以
该声明为准。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, load_runtime_config
from wechat_helper.page_signatures import (
    DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
    DEFAULT_SCREENSHOT_ROOT,
    UNKNOWN_STATE,
    AnchorPageClassifier,
    ContinuousStateConfirmer,
    PageDetectionResult,
    PageStateSignature,
    build_anchor_matcher,
    load_page_signatures,
)


def build_page_recognizer(
    config_path: str | Path = DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
    screenshot_root: str | Path = DEFAULT_SCREENSHOT_ROOT,
    runtime_config_path: str | Path = DEFAULT_RUNTIME_CONFIG_PATH,
) -> tuple[AnchorPageClassifier, dict[str, PageStateSignature]]:
    """加载页面锚点配置并构建分类器。

    返回 `(分类器, 状态签名字典)`；状态签名字典可继续传给
    :class:`~wechat_helper.page_signatures.ContinuousStateConfirmer`
    （:class:`WorkflowStateTracker` 内部已经这样做）。
    """
    runtime_config = load_runtime_config(runtime_config_path)
    signatures = load_page_signatures(
        config_path, default_min_confidence=runtime_config.min_state_confidence
    )
    matcher = build_anchor_matcher(signatures, screenshot_root=Path(screenshot_root))
    return AnchorPageClassifier(signatures, matcher), signatures


class WorkflowStateTracker:
    """封装“单帧多锚点识别 + 连续帧确认”的完整页面状态跟踪流程。"""

    def __init__(self, classifier: AnchorPageClassifier, signatures: dict[str, PageStateSignature]):
        self._classifier = classifier
        self._confirmer = ContinuousStateConfirmer(signatures)
        self._last_detection = PageDetectionResult(
            state=UNKNOWN_STATE, confidence=0.0, anchor_hits={}
        )

    @classmethod
    def build(
        cls,
        config_path: str | Path = DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
        screenshot_root: str | Path = DEFAULT_SCREENSHOT_ROOT,
        runtime_config_path: str | Path = DEFAULT_RUNTIME_CONFIG_PATH,
    ) -> "WorkflowStateTracker":
        """按默认配置路径构建，供 `wechat_helper.app` 等调用方直接使用。"""
        classifier, signatures = build_page_recognizer(config_path, screenshot_root, runtime_config_path)
        return cls(classifier, signatures)

    @property
    def confirmed_state(self) -> str:
        """当前已确认（经过连续帧验证）的页面状态。"""
        return self._confirmer.confirmed_state

    @property
    def last_detection(self) -> PageDetectionResult:
        """最近一帧的**单帧**识别结果，含置信度。

        与 :attr:`confirmed_state` 的区别：本属性是「这一帧看起来像哪一页」，
        而 `confirmed_state` 是「连续多帧确认后认定的页面」。页面切换过程中
        两者会不一致，主循环据此判断状态是否已确认到位；动作意图携带的
        置信度也必须来自本属性，否则会把上一页的置信度安到新页面上。
        """
        return self._last_detection

    def observe(self, frame: Image.Image, timestamp_ms: float) -> str:
        """处理一帧截图：先做单帧多锚点识别，再喂给连续帧确认器。

        返回连续帧确认后的当前状态，而不是本帧的单帧识别结果——两者在
        状态刚发生切换的前 `confirm_frames - 1` 帧内可能不同。
        """
        result = self._classifier.classify(frame)
        self._last_detection = result
        return self._confirmer.update(result.state, timestamp_ms)

    def diagnostic_lines(self) -> list[str]:
        return self._classifier.diagnostic_lines()
