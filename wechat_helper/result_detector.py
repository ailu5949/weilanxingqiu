# -*- coding: utf-8 -*-
"""结算页底部那一条的识别：「双倍奖励」在不在，「返回」在哪，宝箱在哪。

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

## 双倍奖励按钮：也只认那四个字，理由与「返回」一样

**按钮里那张券的图标会换**（取材那张是深蓝色，实机上还有紫色的「双倍」券），
所以整颗按钮不能当模板。实机 2026-08-16 14:27 就栽在这里：彩虹1层打赢了、
按钮明明在画面上，整颗按钮的分数被那张紫券拖到 **0.7997**，而当时门槛正好
0.80——**差 0.0003**，程序直接点了「返回」，那一局的双倍白丢。

翻遍 282 张实机结算留档，有按钮的 219 张里整颗按钮最低 0.7991，**本来就已经
低于自己的门槛**——不是第一次漏，只是以前没人对着日志查。

改成只取四个字之后：有按钮的 219 张 0.8447~1.000，没按钮的 63 张 ≤0.3680，
中间空着 0.48，**276 张实机留档一张都没落进灰色地带**。

**门槛按两簇之间的空隙取（0.60），不贴着任何一边。** 旧的 0.80 是按当时手上
那三个数（1.000／0.961／0.361）贴着正例最低分往下 0.16 定的——而「已知正例
最低分」本来就会随新样本往下走，贴着它定必然迟早被穿。

**认不出双倍奖励是正常状态，不是识别失败**，不记警告——次数用完本来就该看不见。
反过来「返回」认不出才值得记一笔：那一页唯一的出路就是它。

## 宝箱：只判断「有没有」，落点不查模板匹配到的位置，两侧都给

彩虹层打赢时自己头像下面会多一个宝箱。**己方在左还是在右取决于当队长还是
当队员**（与棋盘、英雄身份、星级、合成拖动坐标共用同一个判据），而这里拿
不到那个判据——识别层不该关心「现在是队长还是队员」。所以不去猜哪一侧才是
自己的：两侧的搜索带只要有一侧命中模板就认为「这一局有宝箱」，命中之后把
**两侧的几何落点**（不是模板匹配到的坐标）都算出来交给调用方，两个都点一遍。
点到队友那一侧没有任何副作用（使用者确认）。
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

#: 「双倍奖励」**那四个字**，不含左边那张券的图标。
#:
#: 原先取的是整颗按钮，理由写着「它不挪位置——只会整个消失——所以按钮体当模板
#: 没问题」。**没挪位置是对的，会变的是按钮里那张券**：取材那张是深蓝色的，
#: 实机上还有紫色的「双倍」券。整颗按钮当模板时那一张把分数从 1.000 拖到
#: **0.7997**，而门槛正好 0.80——**差 0.0003**，于是彩虹1层那一局明明看得见
#: 按钮却直接点了「返回」（实机 2026-08-16 14:27:35）。
#:
#: 翻遍 282 张实机结算留档：有按钮的 219 张里，整颗按钮当模板最低只有 0.7991
#: ——**已经低于自己的门槛**，也就是说这不是第一次漏，只是以前没人对着日志查。
#: 改成只取四个字之后，那 219 张最低 0.8447、没按钮的 63 张最高 0.3680。
#:
#: 与「返回」认两个字不认整颗按钮是同一条：**认那几个不会变的字**。落点因此是
#: 字的中心而不是按钮的正中心，但字本来就在按钮里，点得中。
_DOUBLE_REWARD_TEXT_BOX = Region(0.240, 0.918, 0.200, 0.046)
#: 「返回」**两个字**。整颗按钮在两种版式里尺寸不同，字却一样。
_BACK_TEXT_BOX = Region(0.672, 0.925, 0.118, 0.033)

#: 宝箱。**彩虹层打赢才有**，就在自己头像的下面。
#: 不先开它，点「返回」没有任何反应（使用者实测）。
#:
#: **左侧**——取材图里实际显示的那一侧。
_CHEST_BOX_LEFT = Region(100 / 598, 500 / 1116, 132 / 598, 112 / 1116)
#: 宝箱的搜索带（左侧）。
_CHEST_BAND_LEFT = Region(60 / 598, 470 / 1116, 240 / 598, 180 / 1116)


def _mirror(region: Region) -> Region:
    """按屏幕竖直中线镜像。y/height 不变，x 换算成从右边数的对称位置。

    队员那一侧是队长那一侧的镜像（与棋盘、英雄身份、星级、合成拖动坐标
    共用同一个判据），宝箱落点也不例外。
    """
    return Region(1.0 - region.x - region.width, region.y, region.width, region.height)


#: 宝箱（右侧），由左侧镜像得出——不用另外取材。
_CHEST_BOX_RIGHT = _mirror(_CHEST_BOX_LEFT)
#: 宝箱的搜索带（右侧）。
_CHEST_BAND_RIGHT = _mirror(_CHEST_BAND_LEFT)
#: 宝箱的分数线。实测有箱 1.000、没箱 0.266~0.294，中间空着 0.7。
_CHEST_THRESHOLD = 0.70

#: 点赞的大拇指：头像那一行最右边的圆形图标（合作结算 `Windows图9_胜利结算.png`
#: 上取，保卫宠物结算 `34766dd2…png` 上同一位置、同一图案）。搜索带取整条头像行。
_LIKE_SHOT = "Windows图9_胜利结算.png"
_LIKE_BOX = Region(512 / 598, 446 / 1116, 38 / 598, 38 / 1116)
_LIKE_BAND = Region(0.45, 0.36, 0.55, 0.11)
_LIKE_THRESHOLD = 0.80

#: 底部搜索带。按钮会在这条带子里左右挪，所以搜索范围必须横跨整幅。
#: 上下沿实测：三种画面的黄色按钮都落在 y 0.915~0.972。
_BOTTOM_BAND = Region(0.0, 0.895, 1.0, 0.095)

#: 双倍奖励的分数线。**取在两簇中间，不贴着任何一边。**
#:
#: 282 张实机结算留档实测：有按钮的 219 张 0.8447~1.000，没按钮的 63 张
#: ≤0.3680，中间空着 0.48。取 0.60 两边各留约 0.24。
#:
#: 旧值 0.80 是按「在 1.000／0.961，不在 0.361」这三个数定的——**只看了三张，
#: 而且贴着正例最低分往下 0.16 就收手**。后来出现的紫色券把正例压到 0.7991，
#: 正好从这条线底下漏过去。这类门槛要按**两簇之间的空隙**取，不是按「离已知
#: 正例最低分留多少」取：已知正例最低分本来就会随新样本往下走。
_DOUBLE_REWARD_THRESHOLD = 0.60
#: 「返回」的分数线。实测 0.950~1.000。
_BACK_THRESHOLD = 0.85


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


class ResultDetector:
    """读结算页底部：双倍奖励按钮在不在、「返回」在哪、宝箱在不在。"""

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
        self._matcher.register(
            "双倍奖励按钮", _crop(root, _SOURCE_SHOT, _DOUBLE_REWARD_TEXT_BOX)
        )
        self._matcher.register("返回文字", _crop(root, _SOURCE_SHOT, _BACK_TEXT_BOX))
        self._matcher.register("宝箱", _crop(root, _CHEST_SHOT, _CHEST_BOX_LEFT))
        self._matcher.register("点赞", _crop(root, _LIKE_SHOT, _LIKE_BOX))

    def detect(self, frame: Image.Image) -> ResultSnapshot:
        chest_left, chest_right = self._chest_points(frame)
        return ResultSnapshot(
            double_reward_point=self._locate(
                frame, "双倍奖励按钮", self._double_reward_threshold
            ),
            back_point=self._locate(frame, "返回文字", self._back_threshold),
            chest_point_left=chest_left,
            chest_point_right=chest_right,
            like_point=self._locate(frame, "点赞", _LIKE_THRESHOLD, band=_LIKE_BAND),
        )

    def _chest_points(
        self, frame: Image.Image
    ) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """宝箱在不在这一局：任一侧的搜索带命中模板就算「有」。

        **落点不是模板匹配到的坐标，是两侧登记区域的几何中心**——识别层拿
        不到「现在是队长还是队员」这个判据，分不清哪一侧才是自己的，索性
        两个都给、两个都点一遍。「有没有」和「点哪」因此是两件事：前者仍靠
        模板匹配确认这一局确实是彩虹层胜利，后者不依赖匹配到的具体位置。
        """
        found = (
            self._locate(frame, "宝箱", _CHEST_THRESHOLD, band=_CHEST_BAND_LEFT)
            is not None
            or self._locate(frame, "宝箱", _CHEST_THRESHOLD, band=_CHEST_BAND_RIGHT)
            is not None
        )
        if not found:
            return None, None
        return (
            self._region_center(frame, _CHEST_BOX_LEFT),
            self._region_center(frame, _CHEST_BOX_RIGHT),
        )

    @staticmethod
    def _region_center(frame: Image.Image, region: Region) -> tuple[int, int]:
        left, top, right, bottom = region.to_pixels(frame.width, frame.height)
        return ((left + right) // 2, (top + bottom) // 2)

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
