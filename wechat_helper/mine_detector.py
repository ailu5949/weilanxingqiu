# -*- coding: utf-8 -*-
"""矿区按钮与主城气泡的识别。只产出数据，不做任何判定——判定在 `policy/mine_policy`。

## 模板从实机截图现裁，不另存素材文件

与页面签名同一种做法（`page_signatures.build_anchor_matcher`）：模板是「某张截图的
某块区域」，两样东西都已经在库里了，再导出一份 PNG 只会多出一份会漂移的副本。

## 两处判据都带领先阈值

分最高还不够，还要比次高分领先 `_MIN_LEAD`。理由与 `UpgradeCardDetector._match`
完全一样：「一键收矿」与「一键雇佣」共用同一块气泡背景，整颗按钮比下来两者能到
0.83 对 1.00——差距只有 0.17，够近的画面就会抖着选错，而选错的后果是点了本不该
点的那颗。裁掉背景只留图标之后差距拉到 0.31~0.35，再加这道门槛就稳了。

## 主城气泡有四种图标，不是一种

使用者给的四张「样式」截图其实是四种不同的气泡：矿石、白银罗盘、黄金罗盘、
彩虹探测仪。前者表示有采完的矿，后三者都表示有空坑可以雇佣。只登记一张模板的话，
另外三种会被当成「没有气泡」——明明有空坑却永远不进去，而且不会有任何一处报错。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.mine_policy import MineAction, MineBadge, MineSnapshot
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 参考截图目录。取材与页面签名同源。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "矿鼠之家"

#: 矿区底部那颗按钮的**图标部分**。刻意不含下方文字与气泡边框：
#: 那些两张脸完全一样，带上只会稀释差异（实测领先差从 0.31 掉到 0.11）。
BUTTON_REGION = Region(0.440, 0.823, 0.120, 0.042)

#: 主城「矿鼠之家」标签上方那个气泡。矿石气泡比罗盘气泡偏左下，区域取两者的并集。
BADGE_REGION = Region(0.100, 0.430, 0.200, 0.080)

#: 点击落点用整颗按钮的中心，不是图标的中心——图标只是用来认脸的。
BUTTON_CLICK_REGION = Region(0.425, 0.815, 0.150, 0.080)

#: 认脸的分数线。实测：认得出时 0.92~1.00，认不出时（底栏没有这颗按钮）最高 0.55。
_MIN_SCORE = 0.85
#: 领先次高分至少这么多才算数。实测两张脸的差距是 0.31~0.35，留足余量。
_MIN_LEAD = 0.10

#: 气泡的分数线。实测：认得出时 1.00，没有气泡时那块地方是个**雪人**，
#: 对各模板能打到 0.73——阈值松一点点就会天天误报「有矿可收」，白跑一趟。
_BADGE_MIN_SCORE = 0.85

#: 搜索余量。两种窗口尺寸（561×1040 与 598×1116）宽高比差 0.7%，靠它吸收。
_PADDING = 0.02

#: `{模板名: 取材截图}`。按钮两张脸。
_BUTTON_SOURCES = {
    MineAction.COLLECT: "有没有收的矿，需要一键收矿.png",
    MineAction.HIRE: "有闲置没有开采的矿，需要一键雇佣.png",
}

#: 气泡四种图标。罗盘那三种都归到 `COMPASS`——含义相同，区分它们没有用处。
_BADGE_SOURCES = (
    (MineBadge.ORE, "矿石", "有矿已经采集完了.png"),
    (MineBadge.COMPASS, "白银罗盘", "有矿空着没采（样式1）.png"),
    (MineBadge.COMPASS, "黄金罗盘", "有矿空着没采（样式2）.png"),
    (MineBadge.COMPASS, "黄金罗盘小", "有矿空着没采（样式2-1）.png"),
    (MineBadge.COMPASS, "彩虹探测仪", "有矿空着没采（样式2-2）.png"),
)


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


class MineDetector:
    """认矿区底部那颗按钮是「一键收矿」「一键雇佣」还是根本没有。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        min_score: float = _MIN_SCORE,
        min_lead: float = _MIN_LEAD,
    ) -> None:
        self._min_score = min_score
        self._min_lead = min_lead
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        for action, filename in _BUTTON_SOURCES.items():
            self._matcher.register(action.value, _crop(root, filename, BUTTON_REGION))

    def detect(self, frame: Image.Image) -> MineSnapshot:
        scores: dict[MineAction, float] = {}
        for action in _BUTTON_SOURCES:
            detection = self._matcher.match_tolerant(
                frame, action.value, BUTTON_REGION, threshold=0.0, padding=_PADDING
            )
            scores[action] = detection.score if detection is not None else 0.0

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0

        if best_score < self._min_score:
            # 没有这颗按钮 = 这一轮没事可做。**不是识别失败**，不记警告：
            # 7 个矿都在挖是最常见的局面，记警告会把日志淹掉。
            return MineSnapshot(button=None, button_point=None)
        if best_score - runner_up < self._min_lead:
            logger.warning(
                "矿区按钮两张脸分数太近（%s %.3f vs %.3f），这一帧不点——"
                "宁可什么都不做，也不点一颗认不准的按钮",
                best.value,
                best_score,
                runner_up,
            )
            return MineSnapshot(button=None, button_point=None)

        left, top, right, bottom = BUTTON_CLICK_REGION.to_pixels(frame.width, frame.height)
        point = ((left + right) // 2, (top + bottom) // 2)
        return MineSnapshot(button=best, button_point=point)


class MainCityBadgeDetector:
    """认主城「矿鼠之家」图标上那个气泡：矿石 / 罗盘 / 没有。

    气泡只决定「要不要进去」。认错的代价是白跑一趟或少跑一趟，都不严重——
    因此这里**不带领先阈值**，只要有一张模板过线就算数。矿石与罗盘的图案差得远
    （实测互相只有 0.50~0.60），不存在认混的风险。
    """

    def __init__(
        self, *, shot_root: Path | None = None, min_score: float = _BADGE_MIN_SCORE
    ) -> None:
        self._min_score = min_score
        self._matcher = TemplateMatcher()
        self._badges: list[tuple[MineBadge, str]] = []
        root = shot_root or DEFAULT_SHOT_ROOT
        for badge, name, filename in _BADGE_SOURCES:
            key = f"气泡_{name}"
            self._matcher.register(key, _crop(root, filename, BADGE_REGION))
            self._badges.append((badge, key))

    def detect(self, frame: Image.Image) -> MineBadge:
        best_badge = MineBadge.NONE
        best_score = self._min_score
        for badge, key in self._badges:
            detection = self._matcher.match_tolerant(
                frame, key, BADGE_REGION, threshold=0.0, padding=_PADDING
            )
            score = detection.score if detection is not None else 0.0
            if score >= best_score:
                best_badge, best_score = badge, score
        return best_badge
