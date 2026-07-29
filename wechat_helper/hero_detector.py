# -*- coding: utf-8 -*-
"""英雄识别：判断已占用格子里站的是哪个英雄、几星。

**星级的表示方式**（经用户确认并在截图上验证）：1~3 星是格内并排小人的**数量**
（1 星 1 个、2 星 2 个、3 星 3 个呈三角排列），**4 星换成另一副更大的形态**。
英雄图标只用于区分身份，不承担星级信息。

因此本模块**只识别身份，不识别星级**：取该英雄全部模板（跨星级）的最高分。
既然各星级只是同一个角色的不同摆法，任何一张都能证明「这格是这个英雄」。

**星级为何不在这里做**：试过两种基于模板的判法，都被数据否掉——

- 格内滑窗取最高分：小模板匹配局部会赢过大模板匹配整体（三星格子被判成
  一星或二星），这是滑窗的固有问题；
- 整格归一化比对：得分普遍只有 0.18~0.53，星级判定同样随机。

原因是各星级模板画的是同一个角色，差别只在小人**数量**，而模板匹配对数量
并不敏感。星级应当按用户所述去**数格内小人个数**（4 星另有变身形态），这需要
单独的计数算法，且需要逐格标注的验证集才能确认准确率——现有棋盘截图只标了
「这局有三星暴风」，没标「第几格是三星」。该部分留待后续，见进度文档。

在此之前 :class:`HeroIdentity` 不提供星级字段，而不是给一个不可靠的数字——
调用方拿到 `star` 却不知道它可能是错的，比拿不到更危险。

**搜索窗口要比格子大**：单人模板（如 55x47）比格子（47x47）还大，直接在格内
滑窗会因模板大于搜索区而被整张跳过——这正是早先测出「模板只有 0.2~0.6、素材
不可用」的原因，实际是测量方式错了。四周各扩 `SEARCH_PADDING` 后，得分升到
0.46~1.00。

只对 `BoardSnapshot` 中标为 `OCCUPIED` 的格子做识别：空台座与未解锁格上没有
英雄，硬去识别只会得到噪声。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image

from wechat_helper.board_detector import BoardSnapshot, SlotState, slot_region_for
from wechat_helper.vision import Region

#: 单格英雄模板目录（每个英雄一个子目录），与 `assets.catalog` 使用同一份素材。
DEFAULT_HERO_ROOT = Path(__file__).resolve().parent.parent / "英雄"
#: `英雄/` 下不是英雄模板的子目录（棋盘参考图供测试与标定使用，不含单格模板）。
_NON_HERO_DIRS = frozenset({"棋盘+英雄"})

#: 搜索窗口相对格子四周各扩这一比例——模板可能比格子本身还大。
SEARCH_PADDING = 0.35
#: 识别阈值：低于此分视为认不出，返回 ``None`` 而不是勉强给一个英雄。
DEFAULT_MATCH_THRESHOLD = 0.45

_TEMPLATE_NAME = re.compile(r"^(?P<hero>.+)_(?P<star>[1-4])星_(?:朝左|朝右)\.png$")


@dataclass(frozen=True)
class HeroIdentity:
    """一个格子里识别出的英雄。

    刻意不含星级：星级需要数格内小人个数，模板匹配做不到（见模块说明）。
    """

    hero: str
    score: float


@dataclass(frozen=True)
class _Template:
    hero: str
    star: int
    image: np.ndarray


class HeroDetector:
    """在已占用的棋盘格子上识别英雄身份与星级。"""

    def __init__(
        self,
        *,
        templates: tuple[_Template, ...],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        padding: float = SEARCH_PADDING,
    ) -> None:
        if not templates:
            raise ValueError("没有可用的英雄模板")
        self._templates = templates
        self._threshold = threshold
        self._padding = padding

    @classmethod
    def build(
        cls,
        hero_root: str | Path = DEFAULT_HERO_ROOT,
        **options,
    ) -> "HeroDetector":
        """加载 `英雄/<英雄名>/<英雄名>_<星级>星_<朝向>.png` 全部模板。

        命名不合规的文件会被跳过——这类文件在 `assets.catalog` 中同样不会被
        索引（河掌柜素材曾因写成「向左」而被静默忽略），因此此处也不做兼容，
        保持「命名即契约」。
        """
        root = Path(hero_root)
        templates: list[_Template] = []
        for hero_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            if hero_dir.name in _NON_HERO_DIRS:
                continue
            for path in sorted(hero_dir.glob("*.png")):
                match = _TEMPLATE_NAME.match(path.name)
                if match is None:
                    continue
                gray = cv2.imdecode(
                    np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE
                )
                templates.append(
                    _Template(hero=match.group("hero"), star=int(match.group("star")), image=gray)
                )
        return cls(templates=tuple(templates), **options)

    def identify(self, frame: Image.Image, slot: Region) -> HeroIdentity | None:
        """识别单个格子里的英雄；认不出时返回 ``None``。"""
        gray = cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
        return self._identify_gray(gray, slot)

    def identify_board(
        self, frame: Image.Image, board: BoardSnapshot, *, mirrored: bool = False
    ) -> tuple[HeroIdentity | None, ...]:
        """按 `BoardSnapshot` 逐格识别，只处理标为 `OCCUPIED` 的格子。

        `mirrored=True` 读右侧（当队员时自己的棋盘）。**必须与传给
        `BoardDetector.detect` 的那个值一致**，否则会拿一侧的格子状态去指导
        另一侧的识别。
        """
        gray = cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
        return tuple(
            self._identify_gray(gray, slot_region_for(index, mirrored=mirrored))
            if state is SlotState.OCCUPIED
            else None
            for index, state in enumerate(board.slots)
        )

    def _identify_gray(self, gray: np.ndarray, slot: Region) -> HeroIdentity | None:
        window = self._search_window(gray, slot)
        best: HeroIdentity | None = None
        for template in self._templates:
            if (
                template.image.shape[0] > window.shape[0]
                or template.image.shape[1] > window.shape[1]
            ):
                continue
            score = float(
                cv2.matchTemplate(window, template.image, cv2.TM_CCOEFF_NORMED).max()
            )
            if best is None or score > best.score:
                best = HeroIdentity(hero=template.hero, score=score)
        if best is None or best.score < self._threshold:
            return None
        return best

    def _search_window(self, gray: np.ndarray, slot: Region) -> np.ndarray:
        height, width = gray.shape
        left, top, right, bottom = slot.to_pixels(width, height)
        pad_x = int((right - left) * self._padding)
        pad_y = int((bottom - top) * self._padding)
        return gray[
            max(0, top - pad_y) : min(height, bottom + pad_y),
            max(0, left - pad_x) : min(width, right + pad_x),
        ]
