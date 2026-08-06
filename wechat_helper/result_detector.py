# -*- coding: utf-8 -*-
"""结算页底部那一条的识别：「双倍奖励」在不在，「返回」在哪。

## 这一页有两种版式，而且**按钮会挪位置**

双倍奖励每天有领取次数（页面上写着「今日剩余次数：2/2」）。次数用完之后那颗
按钮整个消失，「返回」从右侧挪到正中并且变大：

    版式 A（还有次数）  [双倍奖励]        [返回]        返回按钮 x 0.565~0.870
    版式 B（次数用完）           [   返回   ]           返回按钮 x 0.348~0.652

固定坐标点不中两种版式：登记值的中心在 x≈0.725，而版式 B 的按钮只到 0.652。
所以这里**量出「返回」两个字的位置**再点，而不是照登记坐标点。

## 认「返回」两个字，不认整颗按钮

两种版式的按钮**尺寸不一样**（B 更宽更大），整颗按钮当模板会因尺寸差掉分；
而「返回」两个字本身是一样的。实测同一张模板：版式 A 1.000、版式 B 0.950、
失败页 0.974。

## 双倍奖励按钮：在与不在分得很开

同一张模板在版式 A 是 1.000、失败页 0.961，而版式 B（按钮已经不在）只有
0.361。阈值取 0.80 落在中间，两边余量都很宽。

**认不出双倍奖励是正常状态，不是识别失败**，不记警告——次数用完本来就该看不见。
反过来「返回」认不出才值得记一笔：那一页唯一的出路就是它。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.result_policy import ResultSnapshot
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 取材截图目录。与页面签名同源，模板现裁不另存 PNG。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 取材图：两颗按钮都在的那一版（胜利结算）。
_SOURCE_SHOT = "Windows图9_胜利结算.png"
#: 彩虹层的胜利结算：头像下面多一个宝箱。宝箱模板取自它。
_CHEST_SHOT = "彩虹关卡胜利结算，需要先开宝箱.png"

#: 「双倍奖励」整颗按钮。它不挪位置——只会整个消失——所以按钮体当模板没问题。
_DOUBLE_REWARD_BOX = Region(0.138, 0.915, 0.309, 0.051)
#: 「返回」**两个字**。整颗按钮在两种版式里尺寸不同，字却一样。
_BACK_TEXT_BOX = Region(0.672, 0.925, 0.118, 0.033)

#: 宝箱。**彩虹层打赢才有**，就在自己头像的下面。
#: 不先开它，点「返回」没有任何反应（使用者实测）。
_CHEST_BOX = Region(100 / 598, 500 / 1116, 132 / 598, 112 / 1116)
#: 宝箱的搜索带：只在自己那一侧找，别把队友那边的东西也算进来。
_CHEST_BAND = Region(60 / 598, 470 / 1116, 240 / 598, 180 / 1116)
#: 宝箱的分数线。实测有箱 1.000、没箱 0.266~0.294，中间空着 0.7。
_CHEST_THRESHOLD = 0.70

#: 底部搜索带。按钮会在这条带子里左右挪，所以搜索范围必须横跨整幅。
#: 上下沿实测：三种画面的黄色按钮都落在 y 0.915~0.972。
_BOTTOM_BAND = Region(0.0, 0.895, 1.0, 0.095)

#: 双倍奖励的分数线。实测在 1.000／0.961，不在 0.361。
_DOUBLE_REWARD_THRESHOLD = 0.80
#: 「返回」的分数线。实测 0.950~1.000。
_BACK_THRESHOLD = 0.85


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


class ResultDetector:
    """读结算页底部：双倍奖励按钮在不在、「返回」在哪。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        double_reward_threshold: float = _DOUBLE_REWARD_THRESHOLD,
        back_threshold: float = _BACK_THRESHOLD,
    ) -> None:
        self._double_reward_threshold = double_reward_threshold
        self._back_threshold = back_threshold
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        with Image.open(root / _SOURCE_SHOT) as image:
            #: 取材图自己的宽度。`locate` 的模板不随画面缩放，要按
            #: 「本帧宽度 / 取材图宽度」把模板缩到本帧的尺度（与
            #: `RecruitDetector._join_point` 同一处理）。
            self._reference_width = image.width
        self._matcher.register("双倍奖励按钮", _crop(root, _SOURCE_SHOT, _DOUBLE_REWARD_BOX))
        self._matcher.register("返回文字", _crop(root, _SOURCE_SHOT, _BACK_TEXT_BOX))
        self._matcher.register("宝箱", _crop(root, _CHEST_SHOT, _CHEST_BOX))

    def detect(self, frame: Image.Image) -> ResultSnapshot:
        return ResultSnapshot(
            double_reward_point=self._locate(
                frame, "双倍奖励按钮", self._double_reward_threshold
            ),
            back_point=self._locate(frame, "返回文字", self._back_threshold),
            chest_point=self._locate(
                frame, "宝箱", _CHEST_THRESHOLD, band=_CHEST_BAND
            ),
        )

    def _locate(
        self,
        frame: Image.Image,
        key: str,
        threshold: float,
        *,
        band: Region | None = None,
    ) -> tuple[int, int] | None:
        """在底部整条带子里找它，返回中心点；找不到返回 ``None``。

        搜索范围给的是整条带子而不是登记位置加余量——按钮会横向挪将近半屏，
        余量式的搜索根本够不着（这正是原先固定坐标失效的原因）。

        **用 `locate` 而不是 `match_tolerant`**：后者会把模板缩放到「区域应有的
        像素尺寸」，而这里的区域是整条带子，模板会被放大到整条带子那么大，
        什么都匹配不上。`locate` 保持模板原尺寸滑动，正是「大区域里找小按钮」
        这一类的用法。
        """
        detection = self._matcher.locate(
            frame,
            key,
            band if band is not None else _BOTTOM_BAND,
            threshold=threshold,
            scale=frame.width / self._reference_width,
        )
        if detection is None:
            return None
        left, top, right, bottom = detection.box
        return ((left + right) // 2, (top + bottom) // 2)
