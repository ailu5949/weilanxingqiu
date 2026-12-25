# -*- coding: utf-8 -*-
"""公会那几页的识别：任务行那颗按钮是哪张脸、砍价按钮还能不能点。

两处都**看颜色不看字**，与「可支付性看颜色不看数值」「星球矿场剩余次数」同一条：

- 公会任务每一行右边那颗按钮，**「领取」是金黄的、「前往」是青绿的**。
  实测黄 0.86 对青 0.00，反过来一样，中间什么都没有。
  **这一条是必须的，不是省事**：「前往」点下去会跳到别的页面（去打公会 BOSS、
  去洗装备……），那是有后果的误点，而「领取」只是领奖。
- 砍价页那颗按钮砍完之后变成「我要购买」——**那一下绝不能点**（使用者拍板：
  砍完直接返回）。两张脸的底色都是金黄，所以这里改用模板互比，与遗迹夺宝那颗
  「扫荡／挑战」同一路数。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.vision import Region

REFERENCE_CLIENT_SIZE = (598, 1116)

#: 取材根目录。与各识别器一致。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 公会任务弹窗里一屏能看到的行数，以及每一行那颗按钮的中心 y（参考尺度）。
#: 第 5 行只露出一个角，点不着。
TASK_ROW_Y = (0.4215, 0.5265, 0.6315, 0.7365)
#: 按钮的横向范围。
TASK_BUTTON_X = (0.68, 0.87)
#: 判成「黄」或「青」要占到多少。两簇是 0.86 对 0.00，取 0.30 只是留足余量。
TASK_COLOUR_RATIO = 0.30

#: 砍价页那颗按钮。
BARGAIN_BUTTON = Region(0.345, 0.540, 0.31, 0.058)
BARGAIN_THRESHOLD = 0.70

_BARGAIN_SOURCES = (
    ("砍价", "工会任务/工会任务​-右下角美人鱼砍价点击弹出窗口，点击砍价.png"),
    ("我要购买", "工会任务/工会任务​-右下角美人鱼砍价完成后，直接返回，不要点我要购买.png"),
)


def _to_reference(frame: Image.Image) -> Image.Image:
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


@dataclass(frozen=True)
class GuildTasksSnapshot:
    """公会任务弹窗这一帧读出来的东西。"""

    #: 每一行那颗按钮是不是「领取」。读不出的那一行是 `None`——**不是 False**：
    #: 一个该去补素材，一个是真的还没做完。两者都不点，但日志要说得出区别。
    #:
    #: **按钮其实有第三张脸：做完并领过之后变成浅底绿字的「已完成」**（实机
    #: 2026-10-06 17:21 四行里有两行是它）。黄、青两种占比都不够，所以它读成
    #: `None`——**这是预期之内的，不是缺素材**。刻意不为它再做一套判据：这一段
    #: 对它和对「前往」要做的事完全一样（都不点），多认一样就多一处会坏，与
    #: 「不认那条喂养上限横幅」同一条。
    claimable: tuple[bool | None, ...]

    def next_row(self) -> int | None:
        """从上往下第一个能领的行号；一个都没有就是 `None`。"""
        for i, 能领 in enumerate(self.claimable):
            if 能领:
                return i
        return None


@dataclass(frozen=True)
class GuildBargainSnapshot:
    #: 那颗按钮现在是「砍价」（True）还是「我要购买」（False）；读不出是 `None`。
    can_bargain: bool | None


class GuildDetector:
    def __init__(self, *, shot_root: Path | None = None) -> None:
        root = shot_root or DEFAULT_SHOT_ROOT
        self._matcher = TemplateMatcher()
        from wechat_helper.maze_detector import MazeDetector

        self._maze = MazeDetector(shot_root=root)
        for 脸, 文件 in _BARGAIN_SOURCES:
            with Image.open(root / 文件) as source:
                frame = _to_reference(source.convert("RGB"))
            self._matcher.register(f"砍价按钮_{脸}", frame.crop(BARGAIN_BUTTON.to_pixels(*frame.size)))

    def tasks(self, frame: Image.Image) -> GuildTasksSnapshot:
        ref = _to_reference(frame)
        out: list[bool | None] = []
        for y in TASK_ROW_Y:
            box = (
                round(TASK_BUTTON_X[0] * 598), round((y - 0.0175) * 1116),
                round(TASK_BUTTON_X[1] * 598), round((y + 0.0175) * 1116),
            )
            a = np.asarray(ref.crop(box)).astype(int)
            if a.size == 0:
                out.append(None)
                continue
            r, g, b = a[..., 0], a[..., 1], a[..., 2]
            黄 = float(((r > 170) & (g > 140) & (b < 120)).mean())
            青 = float(((g > 150) & (b > 140) & (r < 170)).mean())
            if 黄 >= TASK_COLOUR_RATIO and 黄 > 青:
                out.append(True)
            elif 青 >= TASK_COLOUR_RATIO and 青 > 黄:
                out.append(False)
            else:
                out.append(None)
        return GuildTasksSnapshot(claimable=tuple(out))

    def maze_tasks(self, frame: Image.Image):
        """迷宫寻宝任务页（`maze_detector`）。"""
        return self._maze.tasks(frame)

    def maze_track(self, frame: Image.Image):
        """迷宫寻宝奖励进度条面板（`maze_detector`）。"""
        return self._maze.track(frame)

    def maze_map(self, frame: Image.Image):
        """迷宫寻宝探索页地图上还没翻开的方块（`maze_detector`）。"""
        return self._maze.map(frame)

    def maze_gift(self, frame: Image.Image):
        """迷宫寻宝礼包页（`maze_detector`）。"""
        return self._maze.gift(frame)

    def bargain(self, frame: Image.Image) -> GuildBargainSnapshot:
        ref = _to_reference(frame)
        分 = {}
        for 脸 in ("砍价", "我要购买"):
            found = self._matcher.locate(ref, f"砍价按钮_{脸}", BARGAIN_BUTTON, threshold=0.0)
            分[脸] = found.score if found is not None else 0.0
        高 = max(分, key=分.get)
        if 分[高] < BARGAIN_THRESHOLD:
            return GuildBargainSnapshot(can_bargain=None)
        return GuildBargainSnapshot(can_bargain=高 == "砍价")
