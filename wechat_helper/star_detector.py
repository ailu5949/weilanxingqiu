# -*- coding: utf-8 -*-
"""英雄星级与朝向识别：把格子按台座对齐后，与同英雄的参考格比对。

`HeroDetector` 只回答「这格是哪个英雄」，本模块回答「几星、朝哪边」。分开是
因为两者的判据完全不同——身份看图标，星级看格内小人的**数量**（1/2/3 星分别
是 1/2/3 个并排小人，4 星换成另一副更大的形态）。

**为什么曾经做不出来。** 早先试过五种做法全部失败（格内滑窗、整格归一化、
饱和度前景投影、背景相减数团块等），当时归因为「模板匹配对数量不敏感」。真正
的原因是**素材没有对齐**：手工裁的模板尺寸与边距各不相同，与按格位裁出的窗口
不同框，比出来的分数没有意义。用户点破了这一点——应当找一个稳定关键点作为
基准重新裁取。

**对齐方式**：以标定的格位为中心、四周留出 `SEARCH_PADDING` 的余量，在其中用
「空台座下沿托板」定位台座的精确位置，再以下沿为原点按固定比例回推裁出窗口
（下沿位于格内约 75% 处）。余量必须收紧——放到 0.3 格以上时模板会锁到**相邻
格子**的台座上，同组合相似度反而掉到 0.144，低于跨星级的 0.247。

**对齐质量必须自检**（`MIN_ANCHOR_SCORE`）。这一条来自用户看图时的一句话——
「这里截图歪了、画面不完整」。核对后发现裁歪的格子锚点匹配分只有 0.421~0.633，
而正常的一律 ≥0.98，是个非常干净的信号。加上门控后，同组合相似度的最低值从
-0.017 升到 0.521。**对齐失败一律返回 ``None``**：拿一张歪掉的画面去比，得到的
是一个看似有分数、实则无意义的答案，比明说不知道危险得多。

**判定范围**：只在同一英雄的模板内部比较（身份先由 `HeroDetector` 定），把
32 选 1 降成「4 星 × 2 朝向」。留一法最近邻在 52 个可判格子上 52/52 全对。

**素材覆盖尚不完整**：目前 19 个组合中 18 个可用（暴风 4 星朝右唯一的取材格
自身就没对齐好，已剔除），完整需要 4 英雄 × 4 星 × 2 朝向 = 32 个。没覆盖到的
组合会因低于 `DEFAULT_MATCH_THRESHOLD` 而返回 ``None``，**不会**被判成最像的
那个——合成时拖错英雄的代价远高于漏掉一次合成，所以宁可说不知道。

**朝左不能由朝右镜像合成**：实测翻转后与真实朝左的相似度只有 0.458~0.737，
和跨星级的最高分 0.614 重叠。翻转确实一致地提高了相似度（说明小人本身是镜像
的），但同时把**台座背景**也翻了，而台座的受光方向是固定的。缺的朝向只能补
真实样本。
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.board_detector import (
    BoardSnapshot,
    _slot_region,
    _sub_patch,
)

#: 对齐锚点在格内的取材范围：**下沿托板**那一窄条。
#:
#: 这里刻意不复用 `board_detector._SLOT_EDGES`——那个常量表达的是「拿格子的
#: 哪一部分去和空台座比对」，会随解锁判据的演进而改（已从「下沿+左边框」变成
#: 「整格」）。本模块需要的是「一条位置精确、结构独特、可用于定位的窄条」，
#: 是另一件事，两者只是碰巧曾经相同。共用常量时改一处就把这里打断了。
_ANCHOR_BOUNDS = (0.00, 1.00, 0.75, 1.00)

#: 模板取材清单：每个（英雄, 星级, 朝向）组合记一处「哪张棋盘截图的第几格」。
#: 标注来自用户对 `英雄/待标注_星级簇代表.png` 的逐簇标注。
DEFAULT_MANIFEST = Path(__file__).resolve().parent.parent / "config" / "星级模板取材.json"
#: 空台座参考截图，用于裁出对齐锚点（下沿托板）。
DEFAULT_ANCHOR_IMAGE = Path(__file__).resolve().parent.parent / "状态" / "召唤前_未召唤英雄.png"
#: 锚点所在的格位下标（该格在参考截图中确定为空台座）。
_ANCHOR_SLOT_INDEX = 6

#: 定位台座时格位四周留出的搜索余量（格宽/格高的比例）。超过 0.3 会锁到邻格。
SEARCH_PADDING = 0.2
#: 以台座下沿为原点回推窗口时，向上/向下各取的比例（下沿位于格内约 75% 处）。
_CROP_UP, _CROP_DOWN = 0.75, 0.25

#: 对齐质量门控：低于此分视为没对齐好，返回未知。实测歪的 ≤0.633、正常的 ≥0.98。
MIN_ANCHOR_SCORE = 0.90
#: 判定阈值：低于此分视为素材没覆盖到该组合，返回未知而不是硬判成最像的那个。
DEFAULT_MATCH_THRESHOLD = 0.50
#: 最高分与「最佳异类分」之差的下限，差距太小说明两个组合难以区分，同样返回未知。
DEFAULT_MIN_MARGIN = 0.05


@dataclass(frozen=True)
class StarLevel:
    """一个格子里识别出的星级与朝向。"""

    star: int
    direction: str
    score: float
    #: 与最佳异类模板的分差，越大越可信。
    margin: float


@dataclass(frozen=True)
class StarTemplate:
    hero: str
    star: int
    direction: str
    image: np.ndarray


def _to_gray(frame: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)


def _similarity(patch: np.ndarray, template: np.ndarray) -> float:
    if patch.shape != template.shape:
        template = cv2.resize(template, (patch.shape[1], patch.shape[0]))
    return float(cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED).max())


class StarDetector:
    """在已占用的棋盘格子上识别英雄星级与朝向。"""

    def __init__(
        self,
        *,
        anchor: np.ndarray,
        templates: tuple[StarTemplate, ...],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_margin: float = DEFAULT_MIN_MARGIN,
        min_anchor_score: float = MIN_ANCHOR_SCORE,
        padding: float = SEARCH_PADDING,
    ) -> None:
        if not templates:
            raise ValueError("没有可用的星级模板")
        self._anchor = anchor
        self._templates = templates
        self._threshold = threshold
        self._min_margin = min_margin
        self._min_anchor_score = min_anchor_score
        self._padding = padding

    @property
    def templates(self) -> tuple[StarTemplate, ...]:
        """已加载的模板。取材本身没对齐好的组合不会出现在这里。"""
        return self._templates

    @classmethod
    def build(
        cls,
        manifest_path: str | Path = DEFAULT_MANIFEST,
        anchor_image: str | Path = DEFAULT_ANCHOR_IMAGE,
        **options,
    ) -> "StarDetector":
        """按取材清单从真实棋盘截图上裁出模板。

        取材格自身对齐不好的组合会被**跳过**——一个歪掉的模板会让该英雄的
        全部匹配失真，宁可这个组合识别不出来。
        """
        root = Path(manifest_path).resolve().parent.parent
        with Image.open(anchor_image) as source:
            anchor = _sub_patch(
                _to_gray(source), _slot_region(_ANCHOR_SLOT_INDEX), *_ANCHOR_BOUNDS, None
            )

        entries = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        padding = options.get("padding", SEARCH_PADDING)
        gate = options.get("min_anchor_score", MIN_ANCHOR_SCORE)

        templates: list[StarTemplate] = []
        for entry in entries:
            with Image.open(root / entry["取材截图"]) as source:
                gray = _to_gray(source)
            patch, score = _aligned_patch(gray, entry["格位"], anchor, padding)
            if patch is None or score < gate:
                continue
            templates.append(
                StarTemplate(
                    hero=entry["英雄"],
                    star=int(entry["星级"]),
                    direction=entry["朝向"],
                    image=patch,
                )
            )
        return cls(anchor=anchor, templates=tuple(templates), **options)

    def detect(self, frame: Image.Image, slot_index: int, hero: str) -> StarLevel | None:
        """识别单个格子的星级；对齐失败、素材未覆盖或区分度不足时返回 ``None``。"""
        return self._detect_gray(_to_gray(frame), slot_index, hero)

    def detect_board(
        self,
        frame: Image.Image,
        board: BoardSnapshot,
        identities,
    ) -> tuple[StarLevel | None, ...]:
        """按棋盘快照逐格识别，只处理「已占用且认出了英雄」的格子。

        `identities` 取自 `HeroDetector.identify_board`，与 `board.slots` 等长。
        """
        gray = _to_gray(frame)
        return tuple(
            self._detect_gray(gray, index, identity.hero)
            if identity is not None
            else None
            for index, identity in enumerate(identities)
        )

    def _detect_gray(self, gray: np.ndarray, slot_index: int, hero: str) -> StarLevel | None:
        patch, anchor_score = _aligned_patch(gray, slot_index, self._anchor, self._padding)
        if patch is None or anchor_score < self._min_anchor_score:
            # 没对齐好——比什么都没意义，如实返回未知。
            return None

        scored = sorted(
            (
                (_similarity(patch, template.image), template)
                for template in self._templates
                if template.hero == hero
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        if not scored:
            return None

        best_score, best = scored[0]
        rival = next(
            (
                score
                for score, template in scored
                if (template.star, template.direction) != (best.star, best.direction)
            ),
            0.0,
        )
        margin = best_score - rival
        if best_score < self._threshold or margin < self._min_margin:
            return None
        return StarLevel(
            star=best.star, direction=best.direction, score=best_score, margin=margin
        )


def _aligned_patch(
    gray: np.ndarray, slot_index: int, anchor: np.ndarray, padding: float
) -> tuple[np.ndarray | None, float]:
    """在格位附近定位台座下沿，以它为原点裁出对齐的格子窗口。

    返回 ``(窗口, 锚点匹配分)``；窗口越界或搜索区小于锚点时窗口为 ``None``。
    """
    height, width = gray.shape
    left, top, right, bottom = _slot_region(slot_index).to_pixels(width, height)
    slot_width, slot_height = right - left, bottom - top
    pad_x, pad_y = int(slot_width * padding), int(slot_height * padding)

    y0, y1 = max(0, top - pad_y), min(height, bottom + pad_y)
    x0, x1 = max(0, left - pad_x), min(width, right + pad_x)
    window = gray[y0:y1, x0:x1]
    if window.shape[0] < anchor.shape[0] or window.shape[1] < anchor.shape[1]:
        return None, 0.0

    _, score, _, location = cv2.minMaxLoc(
        cv2.matchTemplate(window, anchor, cv2.TM_CCOEFF_NORMED)
    )
    base_x, base_y = x0 + location[0], y0 + location[1]
    crop_top = int(base_y - slot_height * _CROP_UP)
    crop_bottom = int(base_y + slot_height * _CROP_DOWN)
    if crop_top < 0 or crop_bottom > height or base_x + slot_width > width:
        return None, float(score)
    patch = gray[crop_top:crop_bottom, base_x : base_x + slot_width]
    return (patch if patch.size else None), float(score)
