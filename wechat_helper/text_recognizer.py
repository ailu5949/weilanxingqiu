# -*- coding: utf-8 -*-
"""数字识别：把资源区里的数字读成整数。

游戏内的数字是固定位图字体、固定字号、高对比度，因此用**字模模板匹配**即可，
不必引入通用 OCR 引擎（也就不必增加 Tesseract 之类的依赖）。字模在运行时从
已标注的参考截图裁剪得到，与页面锚点、棋盘台座模板是同一套做法——不在代码里
嵌图片，也不预先生成资源文件。

识别流程：

1. 在区域内做掩码，白色数字与红色数字都要保留——买不起时数字会变红
   （见 `resource_detector`），恰恰是关键时刻，不能因此失明；
2. 连通域切分成单个字形，用长宽比与高度一致性滤掉硬币图标、胶囊高光条等
   非数字成分；
3. 每个字形与 0~9 字模比对，取最高分；任一字形匹配不上就整体返回 ``None``。

**缩写值返回 None**：数值超过千位时游戏显示为 ``1.1K``，精确值不可得。
此时返回 ``None`` 而不是猜一个数——`ResourceSnapshot` 的可支付性判断本就
不依赖数值（靠颜色），而需要精确比较的场合宁可没有数据也不能有错数据。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.vision import Region

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: 字模取材：(参考截图, 区域名, 该区域显示的数字)。
#: 覆盖 0~9 全部十个字形；数量或标注对不上时 `build()` 会直接报错。
DIGIT_SAMPLES = (
    ("用户游戏截图/windows图11_战斗页面_银币495.png", "银币", "495"),
    ("英雄/棋盘+英雄/7个英雄_雪姬_1星.png", "银币", "201"),
    ("状态/银币_强化数量不够召唤数量足够强化的银币数量字体红色.png", "银币", "264"),
    ("状态/银币_强化跟召唤数量都不够字体红色.png", "银币", "87"),
    ("状态/召唤前_未召唤英雄.png", "银币", "300"),
)

#: 字形归一化尺寸，抹平不同区域的字号差异（银币比费用略大）。
GLYPH_SIZE = (16, 24)
#: 字形匹配阈值：低于此分视为「读不出」，宁可返回 None 也不猜。
DEFAULT_MATCH_THRESHOLD = 0.55
#: 合法字形的长宽比范围——用于滤掉硬币图标（过高）与胶囊高光条（过宽）。
_MIN_ASPECT, _MAX_ASPECT = 0.20, 1.20
#: 字形高度需与同区域内的中位高度接近，否则视为非数字成分。
_HEIGHT_TOLERANCE = 0.30


@dataclass(frozen=True)
class _Glyph:
    left: int
    image: np.ndarray


def _digit_mask(rgb: np.ndarray) -> np.ndarray:
    """数字像素掩码：白色字（高亮低饱和）或红色字（买不起时）。"""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    value, saturation = hsv[:, :, 2], hsv[:, :, 1]
    white = (value > 170) & (saturation < 90)

    signed = rgb.astype(np.int16)
    red_channel, green, blue = signed[:, :, 0], signed[:, :, 1], signed[:, :, 2]
    red = (red_channel > 120) & (red_channel - green > 60) & (red_channel - blue > 60)
    return (white | red).astype(np.uint8)


def dark_digit_mask(rgb: np.ndarray) -> np.ndarray:
    """**深字浅底**的数字掩码，与 `_digit_mask` 正好相反。

    游戏里有两套数字：战斗页那种深底白字（买不起时变红），和弹框里这种浅底深字
    （「今日可购买 95/99」）。默认掩码只留白字与红字，套到后者上会把整行滤成空白
    ——曾经据此得出「这行读不出来」的结论，那是错的：**是掩码不对，不是字体不行**。
    换成这个掩码后同一行切得干干净净。
    """
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    value, saturation = hsv[:, :, 2], hsv[:, :, 1]
    return ((value < 150) & (saturation < 120)).astype(np.uint8)


def green_digit_mask(rgb: np.ndarray) -> np.ndarray:
    """洗炼页材料行「拥有量」那半——**浅底绿字**，游戏里第三套数字样式。

    游戏里同时有三套数字（深底白/红字、浅底深字、这里的浅底绿字），掩码选错
    整行会被滤成空白——「今日可购买」那次就是拿白字掩码去切深字。加新读数点
    之前先确认该用哪套：这里量的是洗炼页材料行左半截，实测核心像素
    hue≈61~62（PIL 0~255 刻度）、sat 174~195、val 133~139；背景（含金色图标的
    误伤区）hue 114 或 sat<45，都在这个范围之外。门槛按此取，两侧都留了余量。
    """
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    return ((hue > 35) & (hue < 95) & (sat > 80) & (val > 80)).astype(np.uint8)


def _segment(rgb: np.ndarray, mask=None) -> list[_Glyph]:
    """切出区域内的字形，按从左到右排列。"""
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        (mask or _digit_mask)(rgb), connectivity=8
    )
    candidates = []
    for index in range(1, count):
        left, top, width, height, area = stats[index]
        if area < 12 or height < 4:
            continue
        aspect = width / height
        if not (_MIN_ASPECT <= aspect <= _MAX_ASPECT):
            continue  # 硬币图标偏高、胶囊高光条偏宽，都在此滤掉
        candidates.append((left, top, width, height))

    if not candidates:
        return []

    # 同一区域内的数字高度一致；偏离中位高度太多的不是数字。
    median_height = float(np.median([height for *_rest, height in candidates]))
    glyphs = [
        _Glyph(left=left, image=rgb[top : top + height, left : left + width])
        for left, top, width, height in candidates
        if abs(height - median_height) <= median_height * _HEIGHT_TOLERANCE
    ]
    return sorted(glyphs, key=lambda glyph: glyph.left)


def _normalize(glyph: np.ndarray) -> np.ndarray:
    """把字形归一化成统一尺寸的 HSV **明度（V）**图。

    这里刻意不用灰度：白色数字比背景亮，红色数字（买不起时）灰度化后反而比
    背景暗，两者对比极性相反，而归一化互相关不是极性无关的——用灰度会让白字
    字模在红字上得到强负分，恰恰在「买不起」这个关键时刻读不出数。

    也试过改用二值掩码（形状图）来消除颜色影响，但小字形经缩放后内部结构
    丢失，实测把 380 读成 360（8 与 6 混淆）。

    V 通道天然解决这个问题：白字 V≈255、红字 V≈200 同为高值，深色描边 V≈50
    为低值，白字红字对比方向一致，同时保留了字形内部的灰度细节。
    """
    value = cv2.cvtColor(glyph, cv2.COLOR_RGB2HSV)[:, :, 2]
    return cv2.resize(value, GLYPH_SIZE, interpolation=cv2.INTER_LINEAR)


class TextRecognizer:
    """基于字模模板匹配的数字识别器。"""

    def __init__(
        self,
        *,
        templates: dict[str, list[np.ndarray]],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        mask=None,
    ) -> None:
        self._templates = templates
        self._threshold = threshold
        #: 切分用哪套掩码。默认是深底白字那套（战斗页、顶栏钻石数）；
        #: 浅底深字的地方（购买弹框里的「今日可购买」）要传 `dark_digit_mask`。
        self._mask = mask

    @classmethod
    def build(
        cls,
        *,
        samples=DIGIT_SAMPLES,
        project_root: str | Path = _PROJECT_ROOT,
        threshold: float = DEFAULT_MATCH_THRESHOLD,
    ) -> "TextRecognizer":
        """从已标注的参考截图裁出 0~9 字模。

        切分结果与标注长度不符时立即报错——那说明切分规则或标注有问题，
        此时若放任其继续，会得到一套错位的字模，识别结果全盘皆错且难以察觉。
        """
        from wechat_helper.config import load_regions_config

        root = Path(project_root)
        regions = load_regions_config()
        templates: dict[str, list[np.ndarray]] = {}
        for relative_path, region_name, label in samples:
            path = root / relative_path
            if not path.exists():
                raise ValueError(f"字模参考截图不存在：{path}")
            with Image.open(path) as source:
                frame = source.convert("RGB")
            rgb = np.asarray(frame.crop(regions[region_name].to_pixels(*frame.size)))
            glyphs = _segment(rgb)
            if len(glyphs) != len(label):
                raise ValueError(
                    f"字模切分与标注不符：{relative_path} 的「{region_name}」标注为"
                    f"「{label}」（{len(label)} 位），实际切出 {len(glyphs)} 个字形"
                )
            for digit, glyph in zip(label, glyphs):
                templates.setdefault(digit, []).append(_normalize(glyph.image))

        missing = sorted({str(d) for d in range(10)} - templates.keys())
        if missing:
            raise ValueError(f"字模不完整，缺少数字：{'、'.join(missing)}")
        return cls(templates=templates, threshold=threshold)

    def read_int(self, frame: Image.Image, region: Region) -> int | None:
        """读出区域内的整数；读不出或为缩写值（如 1.1K）时返回 ``None``。"""
        rgb = np.asarray(frame.convert("RGB").crop(region.to_pixels(*frame.size)))
        glyphs = _segment(rgb, self._mask)
        if not glyphs:
            return None

        digits = []
        for glyph in glyphs:
            digit = self._match(glyph.image)
            if digit is None:
                # 含读不出的字形（缩写的 K、小数点，或根本不是数字区域）——
                # 一律判定为无法识别，绝不返回一个「差不多」的数。
                return None
            digits.append(digit)
        return int("".join(digits))

    def read_before_slash(self, frame: Image.Image, region: Region) -> int | None:
        """读「750/80」斜杠左边那个数。

        斜杠认不出、拿它当分隔：要求整段**恰好一个**认不出的字形且两边都有数字，
        否则返回 ``None``——左边某一位读不出时绝不能把前半截当成整个数。
        """
        rgb = np.asarray(frame.convert("RGB").crop(region.to_pixels(*frame.size)))
        digits = [self._match(glyph.image) for glyph in _segment(rgb, self._mask)]
        if digits.count(None) != 1:
            return None
        cut = digits.index(None)
        if cut == 0 or cut == len(digits) - 1:
            return None
        return int("".join(digits[:cut]))

    def learn_wave_digit(self, frame: Image.Image, region: Region, digit: str) -> None:
        """拿「波次」行第一个字形补一张字模。

        这行字号下 6 和 5 原字模分不开（实机 6 得 0.606、5 得 0.630，把第 6 波读成 5）。
        """
        rgb = np.asarray(frame.convert("RGB").crop(region.to_pixels(*frame.size)))
        glyph = _segment(rgb, self._mask)[0]
        self._templates = {**self._templates,
                           digit: [*self._templates.get(digit, ()), _normalize(glyph.image)]}

    def read_wave(self, frame: Image.Image, region: Region) -> int | None:
        """读主线顶部「波次: 3/10」里斜杠左边那个数。

        斜杠比数字高一截（实测 15~17 对 13），有时切不出来、有时被认成 7，所以按高度认它；
        切不出来时靠末尾的「10」（主线一关十波）。两样都对不上就返回 ``None``。
        """
        rgb = np.asarray(frame.convert("RGB").crop(region.to_pixels(*frame.size)))
        glyphs = _segment(rgb, self._mask)
        if len(glyphs) < 2:
            return None
        height = glyphs[0].image.shape[0]
        cut = next((i for i, g in enumerate(glyphs) if g.image.shape[0] >= height + 2), None)
        digits = [self._match(g.image) for g in (glyphs if cut is None else glyphs[:cut])]
        if not digits or None in digits:
            return None
        text = "".join(digits)
        if cut is None:
            if len(text) < 3 or not text.endswith("10"):
                return None
            text = text[:-2]
        return int(text)

    def _match(self, glyph: np.ndarray) -> str | None:
        normalized = _normalize(glyph)
        best_digit, best_score = None, 0.0
        for digit, templates in self._templates.items():
            for template in templates:
                score = float(
                    cv2.matchTemplate(normalized, template, cv2.TM_CCOEFF_NORMED).max()
                )
                if score > best_score:
                    best_digit, best_score = digit, score
        return best_digit if best_score >= self._threshold else None
