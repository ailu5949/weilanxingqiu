# -*- coding: utf-8 -*-
"""战斗棋盘格子识别：判断己方 12 个候选格位各自是 locked / empty / occupied。

只扫描己方（左侧）棋盘区域，绝不扫描右侧队友的棋盘（见 CLAUDE.md 战斗规则）。

**格位模型**：候选位置构成 3 列 x 4 行的固定网格；开局固定解锁 7 格
（顶部中列 + 中间两行各 3 格），此后每召唤 5 次随机解锁 1 格，最多 12 格。
「随机」指的是**哪一个候选位被解锁**，而不是位置本身会漂移——第 8 格在实测
截图中正好出现在网格内的既有候选位上。因此本模块按 12 个候选位逐格判定
状态，而不是去猜哪几格已解锁。

其中开局 7 格的坐标是在真实截图上逐个画框标定的（`config/regions.json` 的
`英雄格子_01~07`），另外 5 个由网格外推得到——`tests/test_board_detector.py`
有一条测试把外推结果锁在标定值上，网格常数一旦改歪立刻失败。

**判定信号**（均在两张真实截图上实测选定，见提交说明）：

- 是否解锁：格子**下沿**与**左边沿**分别与空台座模板比对，取较高者。
  台座的下沿托板与左边框都是独特的灰色结构，水面、岩石布景都不像。
  之所以要两处取其一：英雄站在台座上，2 星形态是并排两个小人，会把左边框
  盖住（实测某格左沿只剩 0.221，几乎掉到未解锁区间），而下沿仍有 0.89。
  四张真实棋盘截图上实测：已解锁最低 0.663、未解锁最高 0.211，阈值取 0.40；
- 空 / 占用：格子**上半部分**的明度标准差。空台面平整（实测 ≤0.079），
  站了英雄则明暗结构明显（实测 ≥0.140），阈值取 0.10。

选信号时试过更直觉的做法并被数据否掉：整格「灰度占比」会把灰色岩石布景
误判成台座（0.813，与真台座相当），「下沿蓝色带」会被蓝色水面骗过，
只用左边沿则会漏掉被 2 星英雄挡住边框的格子。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.vision import Region

#: 棋盘的列与行（相对坐标），共 6 行 3 列。
#: 第 2~6 行沿用 `config/regions.json` 中逐格画框标定的坐标（`英雄格子_01~07`
#: 与第 8 格），第 1 行按行距 0.043 向上外推。
BOARD_COLUMNS = (0.142, 0.222, 0.302)
BOARD_ROWS = (0.513, 0.556, 0.599, 0.644, 0.686, 0.728)
#: 单个格子的相对宽高。
SLOT_WIDTH, SLOT_HEIGHT = 0.078, 0.042

#: 12 个候选格位 `(行下标, 列下标)`，按行优先排列。
#:
#: **棋盘是 6 行的菱形，不是满格矩形**——每行格数依次为 1、2、2、3、3、1，
#: 合计 12，与「最多解锁 12 格」的规则正好吻合。该布局由用户对一张四星棋盘的
#: 逐格描述确定，并与此前在 8 张截图上做的台座统计相互印证。
#:
#: 此前两版模型都错了：先按 3 列 × 4 行（漏掉上方两行，又多算三个从不存在的
#: 位置），后改 3 列 × 5 行（仍漏最上面一行）。教训是**不能从「解锁得最少的
#: 截图」反推整体布局**——开局只解锁 7 格，边缘那几个候选位根本没显形。
CANDIDATE_SLOTS = (
    (0, 0),
    (1, 0), (1, 1),
    (2, 0), (2, 1),
    (3, 0), (3, 1), (3, 2),
    (4, 0), (4, 1), (4, 2),
    (5, 1),
)

#: 判定「已解锁」的匹配阈值。在三张有把握标注的棋盘（共 36 格）上校准：
#: 12 格全解锁盘（用户逐格描述）、开局 7 格盘、7 格 + 底部新解锁盘。
#:
#: **注意间隔很窄**：已解锁最低 0.297、未解锁最高 0.289，只差 0.008。取 0.29
#: 能让三张全对，但余量极小——遇到新画面出现误判时，应当去改进信号本身
#: （例如给被英雄遮挡的格子补一个独立判据），而不是继续微调这个阈值。
DEFAULT_UNLOCK_THRESHOLD = 0.29
#: 判定「有英雄」的上半部纹理阈值（实测空 ≤0.079、占用 ≥0.140）。
DEFAULT_OCCUPIED_THRESHOLD = 0.10

#: 台座结构子区域（格内比例）：下沿托板与左边框，两处取匹配度较高者。
_SLOT_EDGES = (
    (0.00, 1.00, 0.75, 1.00),  # 下沿：英雄站其上，最不易被遮
    (0.00, 0.22, 0.10, 0.95),  # 左边框：下沿被特效覆盖时的备份
)
#: 上半部子区域（格内比例）：英雄所在位置。
_BODY_Y0, _BODY_Y1 = 0.05, 0.70

#: 空台座模板的取材截图与格位（该格在此截图中确定为空）。
DEFAULT_TEMPLATE_IMAGE = Path(__file__).resolve().parent.parent / "状态" / "召唤前_未召唤英雄.png"
_TEMPLATE_SLOT_INDEX = 6  # 第 4 行中列，在参考截图中确定为空台座


class SlotState(Enum):
    """单个格位的状态。"""

    LOCKED = "locked"
    EMPTY = "empty"
    OCCUPIED = "occupied"


@dataclass(frozen=True)
class BoardSnapshot:
    """一帧画面中己方 12 个候选格位的状态，按「行优先」排列。"""

    slots: tuple[SlotState, ...]

    @property
    def locked_count(self) -> int:
        return sum(1 for state in self.slots if state is SlotState.LOCKED)

    @property
    def empty_count(self) -> int:
        return sum(1 for state in self.slots if state is SlotState.EMPTY)

    @property
    def occupied_count(self) -> int:
        return sum(1 for state in self.slots if state is SlotState.OCCUPIED)

    @property
    def unlocked_count(self) -> int:
        """已解锁格数（空 + 占用），对应 `slot_unlocked`。"""
        return len(self.slots) - self.locked_count


def _slot_region(index: int) -> Region:
    row, column = CANDIDATE_SLOTS[index]
    return Region(
        x=BOARD_COLUMNS[column],
        y=BOARD_ROWS[row],
        width=SLOT_WIDTH,
        height=SLOT_HEIGHT,
    )


def _sub_patch(gray, region: Region, x0: float, x1: float, y0: float, y1: float, size):
    height, width = gray.shape
    left, top, right, bottom = region.to_pixels(width, height)
    sub = gray[
        round(top + (bottom - top) * y0):round(top + (bottom - top) * y1),
        round(left + (right - left) * x0):round(left + (right - left) * x1),
    ]
    if size is not None and sub.shape != size:
        # 相对坐标取整会带来 1 像素误差，统一缩放到模板尺寸再比较。
        sub = cv2.resize(sub, (size[1], size[0]))
    return sub


class BoardDetector:
    """在战斗画面上判定己方 12 个候选格位的状态。"""

    #: 开局固定解锁的 7 格在 `CANDIDATE_SLOTS` 中的下标：
    #: 第 3 行中列 + 第 4、5 行各三列。顺序与 `config/regions.json` 的
    #: `英雄格子_01~07` 一一对应。
    INITIAL_SLOT_INDEXES = (4, 5, 6, 7, 8, 9, 10)

    def __init__(
        self,
        *,
        edge_templates: tuple[np.ndarray, ...],
        unlock_threshold: float = DEFAULT_UNLOCK_THRESHOLD,
        occupied_threshold: float = DEFAULT_OCCUPIED_THRESHOLD,
    ) -> None:
        self._edge_templates = edge_templates
        self._unlock_threshold = unlock_threshold
        self._occupied_threshold = occupied_threshold

    @classmethod
    def build(
        cls,
        template_image: str | Path = DEFAULT_TEMPLATE_IMAGE,
        **thresholds: float,
    ) -> "BoardDetector":
        """从参考截图中裁出空台座的左边沿作为模板。"""
        path = Path(template_image)
        if not path.exists():
            raise ValueError(f"棋盘模板参考截图不存在：{path}")
        with Image.open(path) as source:
            frame = source.convert("RGB")
        gray = cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2GRAY)
        region = _slot_region(_TEMPLATE_SLOT_INDEX)
        templates = tuple(
            _sub_patch(gray, region, *bounds, None) for bounds in _SLOT_EDGES
        )
        return cls(edge_templates=templates, **thresholds)

    def slot_region(self, index: int) -> Region:
        """第 `index` 个候选格位的相对区域（行优先，0 起）。"""
        return _slot_region(index)

    def detect(self, frame: Image.Image) -> BoardSnapshot:
        """判定 12 个候选格位的状态。"""
        gray = cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
        states = tuple(
            self._classify(gray, _slot_region(index)) for index in range(len(CANDIDATE_SLOTS))
        )
        return BoardSnapshot(slots=states)

    def _classify(self, gray, region: Region) -> SlotState:
        score = max(
            float(
                cv2.matchTemplate(
                    _sub_patch(gray, region, *bounds, template.shape),
                    template,
                    cv2.TM_CCOEFF_NORMED,
                ).max()
            )
            for bounds, template in zip(_SLOT_EDGES, self._edge_templates)
        )
        if score < self._unlock_threshold:
            return SlotState.LOCKED

        body = _sub_patch(gray, region, 0.0, 1.0, _BODY_Y0, _BODY_Y1, None)
        texture = float((body.astype(np.float32) / 255.0).std())
        return SlotState.OCCUPIED if texture >= self._occupied_threshold else SlotState.EMPTY
