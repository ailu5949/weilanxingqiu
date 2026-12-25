# -*- coding: utf-8 -*-
"""队员等待页底部那颗大按钮的识别。只产出数据，判定在 `policy/member_policy`。

## 这颗按钮是这一页的权威

同一位置轮流显示三张脸：非彩虹层「等待队长进入挑战」、彩虹层未准备「准备」、
彩虹层已准备「取消准备」。与矿区底部那颗按钮完全同类——**跟着按钮走，不去推算
「现在是不是彩虹层」**。推算需要读出层名，而层名在这一页上是艺术字，认不认得出
另说；按钮却是必然存在、必然只有三种的。

## 「准备」是「取消准备」的子串，这是本模块唯一真正的风险

拿一个只含「准备」二字的窄模板去搜，已准备页必然也命中——点掉「取消准备」→ 退回
未准备 → 下一帧再点「准备」→ 再被取消，无限 toggle，永远开不了局，而日志上看不出
任何异常。这与「`MINE_HIRE_DIALOG` 写成关掉它」导致的开→关→再开是同一类失效。

三道闸：

1. **同尺寸整块按钮互比**，不做子串搜索。实测对角 1.000、非对角最高 0.309；
2. **领先阈值**（与 `MineDetector`、`UpgradeCardDetector._match` 同一套路），挡的是
   「两张脸分数接近」；
3. **「取消准备」过线就一律不判成「准备」**，不看谁分更高。第 2 条挡不住「取消准备
   也过线、但准备恰好更高」这一种，两道闸挡的不是同一件事。

## 区域必须收窄到只含文字

放宽到含按钮外框（`0.26,0.858,0.49,0.086`）后非对角升到 0.52~0.74——外框三张脸完全
一样，占比越大越是在比外框。这与 `MineDetector.BUTTON_REGION` 刻意不含气泡边框是
同一条经验。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.member_policy import MemberWaitingSnapshot, ReadyButton
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 取材截图目录。与页面签名同源，模板现裁不另存 PNG。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 按钮的**文字部分**。三个模板都从这同一个区域裁，因此尺寸一致、可直接互比。
BUTTON_REGION = Region(0.300, 0.870, 0.410, 0.062)

#: 点击落点用整颗按钮的中心；上面那块只是用来认脸的。
BUTTON_CLICK_REGION = Region(0.260, 0.860, 0.490, 0.086)

#: 认脸的分数线。实测认得出时 1.000，不是这一页时（战斗页那个位置）远低于此。
_MIN_SCORE = 0.85
#: 领先次高分至少这么多。实测非对角最高 0.309，余量 0.69，取 0.20 足够宽。
_MIN_LEAD = 0.20
#: 搜索余量。两种窗口尺寸（561×1040 与 598×1116）宽高比差 0.7%，靠它吸收。
_PADDING = 0.02

#: `{哪张脸: 取材截图}`。三张都取自实机截图。
_BUTTON_SOURCES = {
    ReadyButton.READY: "组队当队员/彩虹2层，队员未准备状态.png",
    ReadyButton.CANCEL_READY: "组队当队员/彩虹2层当队员已准备.png",
    ReadyButton.WAITING_CAPTAIN: "组队当队员/加入队伍后.png",
}


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


class MemberWaitingDetector:
    """认队员等待页底部那颗按钮是「准备」「取消准备」还是「等待队长进入挑战」。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        min_score: float = _MIN_SCORE,
        min_lead: float = _MIN_LEAD,
        button_region: Region = BUTTON_REGION,
        click_region: Region = BUTTON_CLICK_REGION,
        sources=_BUTTON_SOURCES,
    ) -> None:
        self._min_score = min_score
        self._min_lead = min_lead
        self._button_region = button_region
        self._click_region = click_region
        self._sources = dict(sources)
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        for button, filename in self._sources.items():
            self._matcher.register(button.value, _crop(root, filename, button_region))

    def detect(self, frame: Image.Image) -> MemberWaitingSnapshot:
        scores: dict[ReadyButton, float] = {}
        for button in self._sources:
            detection = self._matcher.match_tolerant(
                frame, button.value, self._button_region, threshold=0.0, padding=_PADDING
            )
            scores[button] = detection.score if detection is not None else 0.0

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0

        if best_score < self._min_score:
            # 不是这一页，或按钮被挡住了。**不是识别失败**，不记警告。
            return MemberWaitingSnapshot()
        if best_score - runner_up < self._min_lead:
            logger.warning(
                "队员等待页的按钮分数太近（%s %.3f vs %.3f），这一帧不点",
                best.value,
                best_score,
                runner_up,
            )
            return MemberWaitingSnapshot()
        if (
            best is ReadyButton.READY
            and scores.get(ReadyButton.CANCEL_READY, 0.0) >= self._min_score
        ):
            # 第三道闸。「取消准备」自己就过线时，无论「准备」分多高都不点——
            # 点错这一张的后果是准备→取消→准备的死循环，而且日志上安静。
            logger.warning(
                "「取消准备」也过线（%.3f），这一帧不点准备——宁可干等，"
                "也不冒无限取消准备的风险",
                scores[ReadyButton.CANCEL_READY],
            )
            return MemberWaitingSnapshot()

        left, top, right, bottom = self._click_region.to_pixels(frame.width, frame.height)
        point = ((left + right) // 2, (top + bottom) // 2)
        return MemberWaitingSnapshot(button=best, button_point=point)
