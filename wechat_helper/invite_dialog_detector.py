# -*- coding: utf-8 -*-
"""组队邀请窗的识别：现在在哪个页签、指定好友在哪一行、能不能点。

只产出数据，判定在 `policy/captain_invite_policy`。

## 两个页签，底部按钮不同

    推荐页签  [发布招募]  [一键邀请]
    好友页签  [公会招募]  [一键邀请]

**左边那颗是这一页的权威**：右边那颗两页都叫「一键邀请」，拿它当判据分不出来。
两页的左按钮**框完全相同**（x 94~275、y 930~992），差别只在框里的字，所以
用同尺寸整块互比——与队员等待页那三张脸（准备／取消准备／等待队长）同一路数，
不做子串搜索。

区域收窄到**只含文字**：含按钮外框时非对角从 0.741 升到 0.805（外框两页一模
一样，占比越大越是在比外框），这与 `MemberWaitingDetector.BUTTON_REGION` 刻意
不含边框是同一条经验。实测收窄后对角 1.000、非对角 0.741、不是邀请窗时 ≈ −0.22。

## 好友列表：弹框不动，动的是列表

实测 `新好友名单.png` 与 `03` 的底部按钮**像素级相同**（1.000），而行内容整体
差了约 6~8 像素——弹框本身是固定的，滚动的是里面的列表。所以行位置**不能按
固定行框去取**，要在一条竖带里滑动搜索，再由命中位置反推那一行的按钮在哪。

## 指定好友：名字截图当模板

程序没有中文 OCR，认不出任意中文名，所以由使用者提供 `好友/{名字}.png`
（见 `friend_catalog`）。用 `locate` 在名字列那条竖带里滑动搜——**不能用
`match_tolerant`**：后者会把模板缩放到「区域应有的像素尺寸」，而这里的区域是
整条竖带，模板会被放大成整条竖带，什么都匹配不上（结算页那次踩过）。

阈值取 0.85。实测**在名单里 0.970~1.000、不在名单里 ≤0.498**，中间空着 0.47：

    模板 \\ 截图        03（取材）    新好友名单（留出集）
    灭霸（两屏都有）      1.000        0.970   ← 行号从第 4 变成第 2
    根号C（只在新名单）    0.484        1.000
    半生缘／少艾／呐喊的豌豆  1.000        0.498／0.432／0.291

**留出验证是必须做的**：取材图上的分数全是自比，自比 1.000 什么也证明不了。

这里**不再另设「领先次高」门槛**（与队员等待页那三张脸不同）：那边是三张脸争
同一个位置、必须比出高下，这边是拿一个名字去整条竖带里找它自己，唯一的风险是
认到别人头上，而实测最高的错认也只有 0.498——阈值本身就隔开了。何况使用者可能
只放了一张图，那时根本没有「次高」可比。

## 能不能点：看颜色，两者互斥

点过之后按钮变成灰底的「（51S）」。实测（`03` 全部可邀请、`04` 少艾冷却中）：

    可邀请：黄占比 0.181~0.230，灰占比 0.000
    冷却中：黄占比 0.000，       灰占比 0.208

没有中间地带。**两个都不成立时按「冷却」处理**——认不准就不点，与「认不出就
不点准备」同一条：不点只是这一轮不邀他，点错是点在一个不知道是什么的东西上。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import logging
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.friend_catalog import friend_template_path, has_template
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 取材截图目录。模板现裁不另存 PNG，与页面签名同源。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "组队当队长邀请公会或者指定好友"

#: 参考尺度（598×1116）下量出来的几何。**全部量自 `03`**。
_REFERENCE_WIDTH, _REFERENCE_HEIGHT = 598, 1116

#: 底部左边那颗按钮里的文字。两页的按钮框完全相同，差别只在这块。
_TAB_TEXT_BOX = Region(110 / 598, 945 / 1116, 150 / 598, 35 / 1116)
#: 两个页签各自的取材截图。
_TAB_SOURCES = {
    "推荐": "02点击邀请的弹出窗.png",
    "好友": "03组队邀请掏出床底部切换至好友页签.png",
}
#: 页签判定的分数线与领先门槛。实测对角 1.000、非对角 0.741、不是邀请窗 ≈ −0.22。
_TAB_THRESHOLD = 0.85
_TAB_MIN_LEAD = 0.15

#: 名字所在的竖带：x 从头像右边缘到按钮左边缘，y 覆盖整个可见列表。
_NAME_BAND = Region(165 / 598, 210 / 1116, (430 - 165) / 598, (830 - 210) / 1116)
#: 名字模板的分数线。实测在名单里 0.970~1.000、不在 ≤0.498。
_NAME_THRESHOLD = 0.85

#: 那一行右侧的按钮（「邀请」或灰底的「（51S）」）横向范围。
_BUTTON_LEFT, _BUTTON_RIGHT = 430, 510
#: 按钮纵向取名字中心上下各这么多像素。行高约 50，取 19 不会咬到相邻行。
_BUTTON_HALF_HEIGHT = 19
#: 判「可邀请」还是「冷却」的颜色占比。实测两者互斥，门槛取在正中。
_COLOUR_RATIO = 0.10

#: 行距。拖动一次走一行。
ROW_PITCH = 118.7
#: 拖动手势的横坐标：在名字一侧，**离邀请按钮远远的**——万一这一下被当成点击
#: 而不是拖动，落在按钮上就会误邀请。
_SCROLL_X = 250
#: 拖动起点的纵坐标（列表中部偏下，往上拖一行）。
_SCROLL_FROM_Y = 500


class InviteTab(Enum):
    """组队邀请窗的两个页签。"""

    RECOMMEND = "推荐"
    FRIENDS = "好友"


@dataclass(frozen=True)
class FriendRow:
    """好友列表里的一行。坐标是**这一帧画面上的像素**，由调用方换算回客户区。"""

    name: str
    invite_point: tuple[int, int]
    #: 那一行的按钮是不是灰底的「（51S）」。**认不准时为真**——不点只是少邀一次。
    on_cooldown: bool


@dataclass(frozen=True)
class InviteDialogSnapshot:
    """这一帧邀请窗上的可操作内容。"""

    tab: InviteTab | None = None
    #: 配置里那个指定好友这一屏在不在。`None` = 不在这一屏（或没配、或没有图）。
    named_friend: FriendRow | None = None
    #: 拖动列表的起止点。**纯几何、永远给**——这一页的出路是拖动，
    #: 「读不出就不给坐标」等于永久卡死（难度弹框那一课）。
    scroll_from: tuple[int, int] | None = None
    scroll_to: tuple[int, int] | None = None


def _crop(path: Path, region: Region) -> Image.Image:
    with Image.open(path) as image:
        frame = image.convert("RGB")
    if frame.size != (_REFERENCE_WIDTH, _REFERENCE_HEIGHT):
        frame = frame.resize((_REFERENCE_WIDTH, _REFERENCE_HEIGHT), Image.LANCZOS)
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


class InviteDialogDetector:
    """认组队邀请窗：哪个页签、指定好友在哪一行、那一行点不点得了。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        friend_root: Path | None = None,
        friend_name: str = "",
    ) -> None:
        self._friend_name = friend_name.strip()
        self._friend_root = friend_root
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        for tab, filename in _TAB_SOURCES.items():
            self._matcher.register(f"页签_{tab}", _crop(root / filename, _TAB_TEXT_BOX))

        #: 名字模板单独一个匹配器：它的尺寸随名字长短而变，与页签那两张不是一类。
        self._name_matcher = TemplateMatcher()
        self._has_name_template = has_template(self._friend_name, friend_root)
        if self._has_name_template:
            with Image.open(friend_template_path(self._friend_name, friend_root)) as image:
                self._name_matcher.register("指定好友", image.convert("RGB"))

    def detect(self, frame: Image.Image) -> InviteDialogSnapshot:
        tab = self._read_tab(frame)
        return InviteDialogSnapshot(
            tab=tab,
            named_friend=self._find_named_friend(frame) if tab is InviteTab.FRIENDS else None,
            scroll_from=self._scroll_point(frame, _SCROLL_FROM_Y),
            scroll_to=self._scroll_point(frame, _SCROLL_FROM_Y - ROW_PITCH),
        )

    # ------------------------------------------------------------------ 页签

    def _read_tab(self, frame: Image.Image) -> InviteTab | None:
        scores: list[tuple[float, InviteTab]] = []
        for tab in InviteTab:
            detection = self._matcher.match_tolerant(
                frame, f"页签_{tab.value}", _TAB_TEXT_BOX, threshold=0.0, padding=0.012
            )
            scores.append((detection.score if detection is not None else 0.0, tab))
        scores.sort(reverse=True)
        best_score, best = scores[0]
        runner_up = scores[1][0]
        if best_score < _TAB_THRESHOLD or best_score - runner_up < _TAB_MIN_LEAD:
            # 不是邀请窗，或者两页分数太近。**认不出就说不知道**——在一个看不懂
            # 的弹框上点「公会招募」和点「发布招募」是两件完全不同的事。
            return None
        return best

    # -------------------------------------------------------------- 指定好友

    def _find_named_friend(self, frame: Image.Image) -> FriendRow | None:
        if not self._has_name_template:
            # 没配名字、或者配了但没有图。**不是识别失败**，不记警告——该说话的
            # 是配置层（`--check` 与界面会点名缺图这件事）。
            return None
        detection = self._name_matcher.locate(
            frame,
            "指定好友",
            _NAME_BAND,
            threshold=_NAME_THRESHOLD,
            scale=frame.width / _REFERENCE_WIDTH,
        )
        if detection is None:
            return None
        _left, top, _right, bottom = detection.box
        centre_y = (top + bottom) // 2
        scale = frame.width / _REFERENCE_WIDTH
        point = (round((_BUTTON_LEFT + _BUTTON_RIGHT) / 2 * scale), centre_y)
        return FriendRow(
            name=self._friend_name,
            invite_point=point,
            on_cooldown=self._button_on_cooldown(frame, centre_y),
        )

    def _button_on_cooldown(self, frame: Image.Image, centre_y: int) -> bool:
        """那一行的按钮是「邀请」还是灰底的「（51S）」。

        **两个都不成立时返回 True**（当作冷却）：认不准就不点，这一轮少邀一个人
        而已；点错则是点在一个不知道是什么的东西上。
        """
        scale = frame.width / _REFERENCE_WIDTH
        left = round(_BUTTON_LEFT * scale)
        right = round(_BUTTON_RIGHT * scale)
        top = max(0, centre_y - _BUTTON_HALF_HEIGHT)
        bottom = min(frame.height, centre_y + _BUTTON_HALF_HEIGHT)
        patch = np.asarray(frame.crop((left, top, right, bottom)), dtype=int)
        if patch.size == 0:
            return True
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        yellow = ((red > 190) & (green > 150) & (blue < 140) & (red > blue + 70)).mean()
        grey = (
            (abs(red - green) < 18) & (abs(green - blue) < 18) & (red > 140) & (red < 215)
        ).mean()
        if yellow > _COLOUR_RATIO and grey <= _COLOUR_RATIO:
            return False
        if grey > _COLOUR_RATIO and yellow <= _COLOUR_RATIO:
            return True
        logger.warning(
            "好友「%s」那一行的按钮看不出是「邀请」还是冷却（黄 %.3f、灰 %.3f），"
            "这一轮不邀他",
            self._friend_name,
            yellow,
            grey,
        )
        return True

    # ---------------------------------------------------------------- 拖动

    @staticmethod
    def _scroll_point(frame: Image.Image, y: float) -> tuple[int, int]:
        """拖动手势的一个端点。**纯几何，不依赖读到了什么**。"""
        scale_x = frame.width / _REFERENCE_WIDTH
        scale_y = frame.height / _REFERENCE_HEIGHT
        return (round(_SCROLL_X * scale_x), round(y * scale_y))
