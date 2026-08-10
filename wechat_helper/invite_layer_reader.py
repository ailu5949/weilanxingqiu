# -*- coding: utf-8 -*-
"""读「战斗邀请」弹框里每一条的层数（`第N层` / `彩虹N层`）。

## 为什么要单独做一套字模

这里的层数是游戏里的**第三套数字**——浅底棕字，更粗更圆。现成的两套都认不出：

- 战斗页那套（深底白字）：实测「1」最像「7」0.345，次高「1」0.326，几乎并列；
  「3」最像「9」**−0.048**。完全不可用；
- 难度弹框那 25 层：那边做的是**整块层名**的模板，字形也是另一种。

## 为什么按数字切，而不是照难度弹框那样按整块层名做模板

难度弹框那 25 层是**同一个列表滚出来的**，把它滚一遍拍六张就全了。邀请弹框只
显示**别人恰好邀请你去的那些层**，滚不出别的——挂机两天只碰到 9 种。按数字切
之后，10 个字模就能拼出全部 25 层（`第1~12层` + `彩虹1~13层`）。

## 结构是规整的，靠宽窄就分得开

实测 16 张素材共 19 行，连通块的形态只有三种：

    宽窄宽    第N层     宽度 [17, 9~11, 17]
    宽窄窄宽  第NN层    宽度 [17, 9~11, 9~11, 17]
    宽宽窄宽  彩虹N层   宽度 [17, 17, 9, 17]

汉字恒 17 宽、数字 9~11 宽，中间空着一大截。**所以「彩虹」不需要模板**——数一下
前面有几个宽块就知道前缀是哪个。少做一样模板就少一处会坏，而这一处的信息量
（一个二选一）本来就用不着模板去承载。

## 掩码门槛必须放宽到 200

`text_recognizer.dark_digit_mask` 是 `value < 150`，而这行字的 value 中位是 **159**
——150 会把「彩」切成三块、把笔画切断（实测 `彩虹1层` 在 150 下切出 5 块碎片）。
放到 200 之后 16 张全部落进上面那三种形态。这与「今日可购买」那次是同一类问题的
不同侧面：那次是**掩码选错了**（拿白字掩码去切深字），这次是**门槛卡得太紧**。

## 还缺两个数字

素材里没碰到过 **4** 和 **6**，所以 `第4层`/`第6层`/`彩虹4层`/`彩虹6层` 目前读不
出来。按使用者拍板的规则「层数读不出就跳过那一条」，这四层的邀请会被跳过——
**这是一次静默失效**，与「配了没有卡片模板的技能」同类，所以 `layers_without_glyphs`
要把它报出来，`--check` 与界面上都得点名。碰到一张带 4 或 6 的邀请截图就能补齐。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.vision import Region

#: 取材截图目录。这些图是挂机时自动攒的（`runner._collect_invite_sample`），
#: 挑出来的这几张搬进了仓库——`cache/` 不进版本库，而字模要靠它们现裁。
DEFAULT_SHOT_ROOT = (
    Path(__file__).resolve().parents[1] / "用户游戏截图" / "接受组队邀请" / "难度层"
)

#: 参考尺度。**裁与比都在这上面做**，与 `star_detector`／`recruit_detector` 同一条：
#: 运行时每帧都会缩放到这里，取材图却是各种原生尺寸，不归一化就是拿两个尺度互比。
REFERENCE_CLIENT_SIZE = (598, 1116)

#: 第一条那个层名标题条（参考尺度像素）。取满整条，字在里面居中，位置由切块自己定。
HEADER_REGION = Region(210 / 598, 218 / 1116, 180 / 598, 34 / 1116)

#: 相邻两条的行距。与 `invite_detector._ROW_STEP` 是**同一个行距**——它们量的是
#: 同一份列表的同一批行，两处各写一个数迟早会漂。
ROW_STEP = 0.156

#: 一屏最多几条。
MAX_ROWS = 3

#: 宽块 = 汉字，窄块 = 数字。实测汉字恒 17、数字 9~11，14 落在中间那段空隙里。
WIDE_MIN_WIDTH = 14

#: 掩码门槛，见模块说明。
_MASK_VALUE_MAX = 200
_MASK_SATURATION_MAX = 120

#: 连通块的最小面积与合理高度。滤掉描边碎点与整条分隔线。
_MIN_AREA = 30
_MIN_HEIGHT, _MAX_HEIGHT = 8, 24

#: 字模归一化尺寸。与 `text_recognizer.GLYPH_SIZE` 无关——那套是另一种字形。
GLYPH_SIZE = (16, 24)

#: 分数线。**实测留出集（没参与裁字模的 8 个数字）正解 0.964~1.000，次高 ≤0.643**，
#: 中间空着 0.32，门槛取在偏低一侧留足余量。
MIN_GLYPH_SCORE = 0.75

#: 领先次高多少才算数。难度弹框那次的教训：五个候选挤在 0.73~0.84、彼此差
#: 0.002~0.03，行位一偏就翻出一个**确定的错层名**。这里实测最小领先 0.335，
#: 门槛 0.08 只是兜底——真出现挤在一起的情况，宁可读不出。
MIN_GLYPH_MARGIN = 0.08

#: 裁字模用的行。**每一条的标签都逐一放大核对过**——取材标错一格就是拿别的
#: 数字当模板、还贴上正确的标签，而这种错误不会报错（星级模板那次的原话）。
_SAMPLES = (
    ("20260808_020527_战斗邀请.png", 0, "第7层"),
    ("20260808_021806_战斗邀请.png", 0, "第12层"),
    ("20260808_041706_战斗邀请.png", 0, "第5层"),
    ("20260808_065234_战斗邀请.png", 0, "第8层"),
    ("20260809_145300_战斗邀请.png", 0, "彩虹3层"),
    ("20260809_165201_战斗邀请.png", 0, "第9层"),
    ("20260809_165201_战斗邀请.png", 1, "第10层"),
)

#: 素材里还没碰到过的数字。见模块说明。
MISSING_DIGITS = ("4", "6")


def _digits_of(layer: str) -> str:
    """从层名里取出数字部分：`第10层` → `10`、`彩虹3层` → `3`。"""
    return "".join(char for char in layer if char.isdigit())


def layers_without_glyphs(layers) -> tuple[str, ...]:
    """这些配置的层里，哪些因为缺字模而**永远读不出来**，保持原顺序。

    与 `skill_catalog.skills_without_templates`、`difficulty_catalog` 是同一类：
    配了、程序照跑、日志安静，只是那一条永远轮不到。必须能被问出来。
    """
    return tuple(
        layer
        for layer in layers
        if any(digit in MISSING_DIGITS for digit in _digits_of(layer))
    )


def _mask(rgb: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    value, saturation = hsv[:, :, 2], hsv[:, :, 1]
    return (
        (value < _MASK_VALUE_MAX) & (saturation < _MASK_SATURATION_MAX)
    ).astype(np.uint8)


@dataclass(frozen=True)
class _Block:
    left: int
    top: int
    width: int
    height: int

    @property
    def wide(self) -> bool:
        return self.width >= WIDE_MIN_WIDTH


def _blocks(rgb: np.ndarray) -> list[_Block]:
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        _mask(rgb), connectivity=8
    )
    found = []
    for index in range(1, count):
        left, top, width, height, area = stats[index]
        if area < _MIN_AREA or not (_MIN_HEIGHT <= height <= _MAX_HEIGHT):
            continue
        found.append(_Block(left=left, top=top, width=width, height=height))
    return sorted(found, key=lambda block: block.left)


def _normalize(glyph: np.ndarray) -> np.ndarray:
    """归一化成统一尺寸的明度图。

    与 `text_recognizer._normalize` 同一条理由：不用灰度是因为归一化互相关
    不是极性无关的。这里字是深色、底是浅色，明度图上字低底高，方向一致。
    """
    value = cv2.cvtColor(glyph, cv2.COLOR_RGB2HSV)[:, :, 2]
    return cv2.resize(value, GLYPH_SIZE, interpolation=cv2.INTER_LINEAR)


class InviteLayerReader:
    """读邀请弹框里每一条的层名。读不出来返回 ``None``，**绝不猜**。"""

    SAMPLES = _SAMPLES

    def __init__(self, *, templates: dict[str, list[np.ndarray]]) -> None:
        self._templates = templates

    # ------------------------------------------------------------------ 装配

    @classmethod
    def build(cls, *, shot_root: Path | None = None) -> "InviteLayerReader":
        """从取材截图现裁字模。

        **切出来的数字个数与标注不符就当场报错。** 放任下去会得到一套错位的
        字模——识别结果全盘皆错，而且自比照样满分、完全看不出来。
        """
        root = Path(shot_root or DEFAULT_SHOT_ROOT)
        templates: dict[str, list[np.ndarray]] = {}
        for name, row, layer in _SAMPLES:
            path = root / name
            if not path.exists():
                raise FileNotFoundError(f"邀请层数字模取材截图不存在：{path}")
            rgb = _row_patch(_reference(path), row)
            narrow = [block for block in _blocks(rgb) if not block.wide]
            expected = _digits_of(layer)
            if len(narrow) != len(expected):
                raise ValueError(
                    f"字模切分与标注不符：{name} 第 {row} 行标注为「{layer}」"
                    f"（{len(expected)} 位数字），实际切出 {len(narrow)} 个窄块"
                )
            for digit, block in zip(expected, narrow):
                patch = rgb[
                    block.top : block.top + block.height,
                    block.left : block.left + block.width,
                ]
                templates.setdefault(digit, []).append(_normalize(patch))

        missing = tuple(sorted({str(d) for d in range(10)} - templates.keys()))
        if missing != MISSING_DIGITS:
            # 这不是「素材不全」——那是已知的、写在 `MISSING_DIGITS` 里的。
            # 对不上说明取材清单被改过而这个常量没跟着改，两者必须一起动。
            raise ValueError(
                f"取材裁出的数字是 {sorted(templates)}，缺 {missing}，"
                f"而 MISSING_DIGITS 写着 {MISSING_DIGITS}——两者必须一致"
            )
        return cls(templates=templates)

    # ------------------------------------------------------------------ 识别

    def read_layers(self, frame: Image.Image) -> tuple[str, ...]:
        """整屏读一遍，自上而下。

        **碰到第一个读不出的就停**：一屏的邀请是连续排的，中间不会空一行，
        继续往下试只会把背景噪声当成第 3 条。
        """
        layers: list[str] = []
        for row in range(MAX_ROWS):
            layer = self.read_row(frame, row)
            if layer is None:
                break
            layers.append(layer)
        return tuple(layers)

    def read_row(self, frame: Image.Image, row: int) -> str | None:
        """读第 `row` 条的层名。读不出返回 ``None``。"""
        rgb = _row_patch(_to_reference(frame), row)
        blocks = _blocks(rgb)
        if not blocks:
            return None

        prefix = _prefix_of(blocks)
        if prefix is None:
            return None
        narrow = [block for block in blocks if not block.wide]
        if not narrow:
            return None

        digits = []
        for block in narrow:
            patch = rgb[
                block.top : block.top + block.height,
                block.left : block.left + block.width,
            ]
            digit = self._match(patch)
            if digit is None:
                # 含读不出的字形就整条作废。**绝不返回一个「差不多」的层名**
                # ——读出一个确定的错层名，比读不出来危险得多。
                return None
            digits.append(digit)
        return f"{prefix}{''.join(digits)}层"

    def _match(self, glyph: np.ndarray) -> str | None:
        normalized = _normalize(glyph)
        scores: list[tuple[float, str]] = []
        for digit, templates in self._templates.items():
            best = max(
                float(cv2.matchTemplate(normalized, template, cv2.TM_CCOEFF_NORMED).max())
                for template in templates
            )
            scores.append((best, digit))
        scores.sort(reverse=True)
        best_score, best_digit = scores[0]
        if best_score < MIN_GLYPH_SCORE:
            return None
        if len(scores) > 1 and best_score - scores[1][0] < MIN_GLYPH_MARGIN:
            # 领先不够就当读不出。一位数那次五个候选挤在 0.73~0.84，行位一偏
            # 就翻——而翻出来的是一个**确定的错层名**。
            return None
        return best_digit


def _prefix_of(blocks: list[_Block]) -> str | None:
    """按形态判前缀：前面 1 个宽块是「第」，2 个是「彩虹」。

    形态不是「若干宽块 + 若干窄块 + 恰好一个宽块（层）」就返回 ``None``——
    那说明这一行根本不是层名标题（空行、动画中途、弹框位置抖了）。
    """
    leading = 0
    for block in blocks:
        if not block.wide:
            break
        leading += 1
    if leading not in (1, 2):
        return None
    trailing = blocks[leading:]
    if len(trailing) < 2 or not trailing[-1].wide:
        return None
    if any(block.wide for block in trailing[:-1]):
        return None
    return "第" if leading == 1 else "彩虹"


def _reference(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return _to_reference(image.convert("RGB"))


def _to_reference(frame: Image.Image) -> Image.Image:
    """缩到参考尺度。**这一步在模块内部做，不交给调用方**——取材是模块自己
    发起的，而 `star_detector` 那次正是因为取材路径绕过了归一化才出的事。"""
    if frame.size == REFERENCE_CLIENT_SIZE:
        return frame
    return frame.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


def _row_patch(frame: Image.Image, row: int) -> np.ndarray:
    region = Region(
        HEADER_REGION.x,
        HEADER_REGION.y + row * ROW_STEP,
        HEADER_REGION.width,
        HEADER_REGION.height,
    )
    return np.asarray(frame.crop(region.to_pixels(*frame.size)))
