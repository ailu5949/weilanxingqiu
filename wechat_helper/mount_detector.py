# -*- coding: utf-8 -*-
"""战斗页上的坐骑技能：右侧那个六边形图标，以及顶部的波次数。

两件事放在同一个模块，是因为**它们只在一起才有用**——「现在露出来的是哪个
技能」单独拿出来什么也决定不了，得配上「现在第几波」才成一条判据。拆成两个
模块的话，两边的区域常量会各自漂移，而它们量的是同一张页面。

## 为什么可以只认「当前这一个」

坐骑技能的顺序在「国王皮肤设置」里定死，战斗中改不了；而且**用掉第一个，
第二个的图标才会出现**（使用者确认）。所以那个位置任何时刻最多显示一个图标，
它就是「下一个能放的」。四张取材截图各显示一个，正好印证这一点。

## 尺度归一化不是可选项

四张取材图都是 561x1040，与参考尺度 598x1116 差 6.2%。`star_detector` 刚因为
少了这一步而整个失效（锚点分掉到 0.947、偏移估不出来、模板自比只剩 0.55）。
这里从一开始就把画面缩放到参考尺度再裁再比，模板也是在参考尺度下裁的。

## 判据与实测

图标用整块模板互比，取最高分并要求**领先次高分**——四个图标的金色六边形外框
完全相同，只有内容不同，光看绝对分容易在「像但不是」上翻车。实测：

- 四张取材图对角 1.000，非对角最高 0.460（幽冥践踏 ↔ 喜从天降）；
- **非取材**的三张（队员战斗图2/3、美人鱼3星在3号位，都显示「喜从天降」）
  命中 0.911/0.934/0.955，次高 0.420/0.437/0.427，领先 ≥0.474；
- 没有图标的战斗页最高 0.104~0.197。

命中分与「没图标」之间隔着 0.7 的空档，所以阈值 0.70 取得很宽松也很安全。

## 波次那一行

「波次: N」是深底白字，与银币共用同一批字模（`text_recognizer` 默认掩码）。
区域**只取冒号右边那一段**：「波次」两个汉字同样是白色，一起切进来会被当成
字形，整行就读不出了（与「今日可购买」那次的掩码问题不同——那次是掩码不对，
这次是范围不对）。胶囊里的内容居中排布，位数一多整体左移，所以区域按 3 位数
留够：实测 1 位在 x 324~332、2 位在 318~338，区域取 306~350。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.text_recognizer import TextRecognizer
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

#: 图标模板目录。**权威就是素材本身**——有哪几个坐骑技能由这里的文件决定，
#: 不另建清单文件（与英雄、技能卡片同一条）。
DEFAULT_ICON_ROOT = Path(__file__).resolve().parent.parent / "坐骑技能"

#: 图标要比的尺度。**这个图标会「弹一下」**：四张取材截图的客户区尺寸完全一样
#: （561x1040），而六边形在三张里是 68x76、在 `03坐骑技能-仙人天降.png` 里是
#: 77x86——大 13%，那一张正好拍在动画顶点上。
#:
#: 后果极难认（实机 2026-08-29 查明）：那张模板于是只认识「弹到最大」的一帧，
#: 稳态时匹配只有 **0.246**（门槛 0.70）。「仙人天降」从上线起**一次都没被认出来**，
#: 84 张实机战斗帧里它一次都没出现，而使用者看到的是「配了第 7 波却从不释放」，
#: 连报三次都被我按「队列被挡住」误诊。**自比 1.000 什么也证明不了**——这张模板
#: 当初就只做过自比。
#:
#: 只补一张稳态模板挡不住下一次拍在动画中段，所以改成多尺度：模板存稳态（68x76），
#: 往上找到 1.15 倍覆盖顶点。步长 0.05 足够——实测 1.13 倍时按 1.15 比也有 0.94。
ICON_SCALES = (1.0, 1.05, 1.10, 1.15)

#: 图标搜索区域：登记框四周各留约 8~10 像素的滑动余量。
#: 登记框（参考尺度像素）为 x 511~585、y 567~647。
ICON_SEARCH_REGION = Region(503 / 598, 558 / 1116, 91 / 598, 99 / 1116)

#: 波次数字区域：冒号右边、够放 3 位数。
WAVE_REGION = Region(306 / 598, 115 / 1116, 44 / 598, 25 / 1116)

#: 判定为「有图标」的最低分。命中实测 ≥0.911，没图标实测 ≤0.197。
DEFAULT_MATCH_THRESHOLD = 0.70
#: 最高分领先次高分的下限。四个图标外框相同，绝对分不足以区分内容。
DEFAULT_MIN_LEAD = 0.20


@dataclass(frozen=True)
class MountSkillIcon:
    """这一帧露出来的那个坐骑技能。"""

    skill: str
    score: float
    #: 与次高技能的分差。
    lead: float
    #: 图标中心（参考尺度像素）。**取自命中位置而非登记坐标**——图标位置在
    #: 实测里有 ±2 像素的抖动，按登记坐标点会越点越偏。
    point: tuple[int, int]


def _to_reference(frame: Image.Image) -> Image.Image:
    """归一化到参考尺度。见模块头「尺度归一化不是可选项」。"""
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


def _load(path: Path) -> np.ndarray:
    """读一张模板。路径含中文，`cv2.imread` 在 Windows 上读不了，走 imdecode。"""
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def mount_skills(*, icon_root: str | Path = DEFAULT_ICON_ROOT) -> tuple[str, ...]:
    """有哪几个坐骑技能——由模板文件决定，按文件名排序。"""
    root = Path(icon_root)
    if not root.exists():
        return ()
    return tuple(sorted(path.stem for path in root.glob("*.png")))


class MountSkillDetector:
    """认出战斗页右侧那个坐骑技能图标。"""

    def __init__(
        self,
        *,
        templates: dict[str, np.ndarray],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_lead: float = DEFAULT_MIN_LEAD,
        region: Region = ICON_SEARCH_REGION,
    ) -> None:
        #: 图标搜索区域；主线战斗页上它比合作模式靠下。
        self._region = region
        if not templates:
            raise ValueError("没有可用的坐骑技能图标模板")
        self._templates = templates
        self._threshold = threshold
        self._min_lead = min_lead

    @classmethod
    def build(
        cls, *, icon_root: str | Path = DEFAULT_ICON_ROOT, **options
    ) -> "MountSkillDetector":
        root = Path(icon_root)
        templates: dict[str, np.ndarray] = {}
        for path in sorted(root.glob("*.png")):
            image = _load(path)
            if image is not None:
                templates[path.stem] = image
        return cls(templates=templates, **options)

    @property
    def skills(self) -> tuple[str, ...]:
        return tuple(sorted(self._templates))

    def detect(self, frame: Image.Image) -> MountSkillIcon | None:
        """认出当前露出来的技能；没有图标、分太低或分不开时返回 ``None``。

        返回 ``None`` 有三种来源（都放完了 / 没有坐骑 / 认不出），本方法不去
        区分——三者的正确动作完全一样（不放），区分只会多出走不到的分支。
        """
        reference = _to_reference(frame)
        left, top, right, bottom = self._region.to_pixels(*REFERENCE_CLIENT_SIZE)
        window = cv2.cvtColor(
            np.asarray(reference.crop((left, top, right, bottom))), cv2.COLOR_RGB2BGR
        )

        scored = []
        for skill, template in self._templates.items():
            best = None
            # **在一小段尺度里找**：这个图标会「弹一下」，实测六边形在
            # 68x76 ↔ 77x86 之间变（大 13%），而模板匹配没有尺度不变性。见
            # `ICON_SCALES` 的说明——这一条是「仙人天降从上线起从没被认出来」
            # 的根治办法，只补一张模板挡不住下一次动画顶点。
            for scale in ICON_SCALES:
                scaled = (
                    template
                    if scale == 1.0
                    else cv2.resize(
                        template,
                        (
                            max(1, round(template.shape[1] * scale)),
                            max(1, round(template.shape[0] * scale)),
                        ),
                        interpolation=cv2.INTER_LINEAR,
                    )
                )
                if scaled.shape[0] > window.shape[0] or scaled.shape[1] > window.shape[1]:
                    continue
                result = cv2.matchTemplate(window, scaled, cv2.TM_CCOEFF_NORMED)
                _, score, _, location = cv2.minMaxLoc(result)
                if best is None or score > best[0]:
                    best = (float(score), skill, location, scaled.shape)
            if best is not None:
                scored.append(best)
        if not scored:
            return None

        scored.sort(key=lambda item: item[0], reverse=True)
        score, skill, location, shape = scored[0]
        rival = scored[1][0] if len(scored) > 1 else 0.0
        lead = score - rival
        if score < self._threshold or lead < self._min_lead:
            return None
        return MountSkillIcon(
            skill=skill,
            score=score,
            lead=lead,
            point=(
                left + location[0] + shape[1] // 2,
                top + location[1] + shape[0] // 2,
            ),
        )


class WaveReader:
    """读顶部那行「波次: N」。"""

    def __init__(self, *, recognizer: TextRecognizer) -> None:
        self._recognizer = recognizer

    @classmethod
    def build(cls, *, recognizer: TextRecognizer | None = None) -> "WaveReader":
        return cls(recognizer=recognizer or TextRecognizer.build())

    def read(self, frame: Image.Image) -> int | None:
        """读不出返回 ``None``——上层据此一律不放技能，绝不猜。"""
        return self._recognizer.read_int(_to_reference(frame), WAVE_REGION)
