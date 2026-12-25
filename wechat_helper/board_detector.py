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

**判定顺序是本模块最关键的设计**：先判「有没有英雄」，再判「解锁与否」。

直觉上应该反过来——先确认格子解锁了，再看上面站没站人。旧版本正是这么做的，
结果在用户逐格标注的 48 格上错了 4 格，而且错法相反：

- 有 2~3 个小人的格子被判成**未解锁**（小人把台座挡住，下沿匹配只剩 0.089）；
- 水面（未解锁）被判成**空**（水面纹理恰好让下沿拿到 0.330）。

根因是把最不可靠的信号放在第一步：**只要格子里有英雄，台座就必然被遮挡**，
此时台座匹配分横跨 0.089~0.945，整个区间都覆盖到了，不存在能分开的阈值。

反过来就干净了。关键是那条规则本身——**英雄只能站在已解锁的格子上**，所以
「认出英雄」等价于「认出已解锁」，台座是否被挡完全不影响结论：

1. 上半部明度标准差 ≥ `DEFAULT_OCCUPIED_THRESHOLD` → `OCCUPIED`。
   实测（48 格真值）：有英雄 0.139~0.209，空 0.041~0.054，未解锁 0.016~0.065，
   **非占用最高 0.065 vs 占用最低 0.139，间隔 +0.074**；
2. 剩下的低纹理格子再用**台座下沿**与空台座模板比对，
   ≥ `DEFAULT_UNLOCK_THRESHOLD` → `EMPTY`，否则 `LOCKED`。
   实测：空 0.763~0.945，未解锁 -0.189~0.330，**间隔 +0.433**。

对比旧的「下沿与左边沿取较高者」融合信号：已解锁最低 0.089、未解锁最高 0.330，
**重叠 -0.241**，无论阈值取多少都不可能全对。左边沿判据随之取消——它当初存在
的唯一理由就是补救被小人挡住的台座，而这个问题现在由「纹理优先」从根上解决了。

选信号时试过更直觉的做法并被数据否掉：整格「灰度占比」会把灰色岩石布景
误判成台座（0.813，与真台座相当），「下沿蓝色带」会被蓝色水面骗过。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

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

#: 判定「已解锁」的整格匹配阈值。**只对低纹理（没有英雄）的格子使用**——
#: 有英雄时台座必然被遮挡，该信号不可用，此时格子已由纹理判为 `OCCUPIED`。
#:
#: 在 29 个已确认状态的低纹理格子上校准：空 +0.600~+1.000、未解锁
#: -0.248~+0.119，间隔 +0.481。
#:
#: **阈值刻意取在靠近未解锁一侧（0.20）而不是间隔中点**，理由是物理上不对称：
#: 遮挡只会把空格子的分数**往下压**，绝不会把未解锁格子的分数往上抬。3 星、
#: 4 星英雄体型大，会顶到**上面一格**去挡住那格的台座（用户确认），黄金板
#: 格 0 就是这样只拿到 +0.255——高于全部未解锁格，却够不到空台座的常规区间。
#: 取 0.20 时它判对，而 13 个未解锁格仍有 0.081 的余量。
#:
#: **2026-08-07 下调到 0.15**，同时给 `_SLOT_EDGES` 加了「上 60%」那一路。
#: 实机那一帧（`ScreenShot_2026-08-07_111452_127.png` 格 6）是个空着的已解锁格，
#: 下面格 9 站着两只 2 星安妮，熊头伸进它的下半格——整格只剩 0.105，判成未解锁。
#: 加了上半格那一路之后是 0.210，而**够得着这道闸的**未解锁格最高只有 0.128
#: （那一帧的格 2，饱和度 88.3，差 0.3 就被第一道闸拦下），中间空着 0.082。
#:
#: 门槛取在偏「空」的一侧而不是中点，因为两个方向的代价差得很远：误判成空只是
#: 去点一下召唤、什么都不会发生，而「连着召唤场上英雄数一点没涨就停手」那道闸
#: 接得住；误判成未解锁会让**已解锁格数被低报**，那正是僵局强制合成的触发条件
#: ——僵局通道会让所有合成限制统统让路，代价是一次不可逆的错误合成。
DEFAULT_UNLOCK_THRESHOLD = 0.15
#: 判定「有英雄」的上半部纹理阈值。48 格真值：占用 0.139~0.209，
#: 非占用（空 + 未解锁）最高 0.065，间隔 +0.074。
DEFAULT_OCCUPIED_THRESHOLD = 0.10

#: 与空台座模板比对的区域（格内比例），**取各路的最高分**：整格 + 上 60%。
#:
#: 演进过程：最早是「下沿托板 + 左边框取高者」，为的是补救被 2 星小人挡住
#: 边框的格子；改成纹理优先后，左边框失去理由被移除；再后来发现只看下沿会被
#: 下方 3/4 星英雄顶上来挡住（黄金板格 0 只有 +0.126），于是扩到整格——
#: 既然这一步只处理没有英雄的格子，整格本就应当处处像空台座，用得越全越抗遮挡。
#: 实测间隔从只看下沿的 +0.344 提高到整格的 +0.481。
#:
#: **但整格不是「越全越好」的终点：遮挡越重，被拖下水的干净像素也越多。**
#: 实机 2026-08-07 那一帧，空格 6 的下半格被下面那两只熊顶满，整格只剩 0.105
#: （门槛当时 0.20），而它的**上半格是干净的**。加「上 60%」这一路正是利用这个
#: 不对称：**遮挡只从下面来**（英雄画得比格子高，往上溢出到上一格），所以上半格
#: 永远是这一格自己的台座。两路取高分之后 0.105 → 0.210。
#:
#: 反方向不吃亏：多一路只会把两类的分数都往上抬，而未解锁格抬到最高也只有
#: 0.128（且它们几乎都在第一道闸就被饱和度拦下了，根本走不到这里）。
_SLOT_EDGES = (
    (0.00, 1.00, 0.00, 1.00),
    (0.00, 1.00, 0.00, 0.60),
)
#: 上半部子区域（格内比例）：英雄所在位置。
_BODY_Y0, _BODY_Y1 = 0.05, 0.70

#: 整格平均饱和度到这个数就判「还没解锁」（0~255，HSV 的 S 通道）。
#:
#: 合作模式里未解锁的格子**什么都不画**，露出背后的水面与蓝色机关塔；个人模式则
#: 盖一块深色板。两者都比棋盘本身鲜艳得多，而**台座是灰的**——这就是分界线。
#:
#: 72 个有标注的格子实测：已解锁的（空的或站着人）30.5~79.0，未解锁的 96.6~110.9，
#: 中间空着 17.6 且完全不重叠，取中点附近的 88。
#:
#: 为什么非要多这一步：下一步的「纹理够高就是有英雄」对布景无能为力——蓝色机关塔
#: 纹理 0.143~0.145，真英雄 0.129~0.168，**区间重叠，不是调阈值能解决的**。
DEFAULT_SCENERY_SATURATION = 88.0

#: 整格里「亮的暖色饱和像素」（金、橙、粉紫）占比到这个数，就说明站着一个鲜艳的精灵，
#: **不能当布景**。
#:
#: 饱和度那道闸的前提是「台座是灰的，英雄顶多把整格拉到 79」。**雷神打破了它**
#: （2026-10-08）：金发橙衣加电弧光效，整格平均饱和度 75~123，与未解锁的水面
#: 96.6~110.9 重叠——实测 21 个已知雷神格有 15 个被判成未解锁，于是场上英雄数少算、
#: 雷神永远合不了。分开它们的是**颜色**：水面与机关塔是蓝的，暖色亮像素占比最高
#: 0.03（三种地图 27 个未解锁格）；雷神最低 0.20，间隔 0.17，取 0.10。
#:
#: 误判方向是安全的一侧：真布景若混进暖色而被当成「有英雄」，会在 runner 那条
#: 「整局认不出身份的占用格按布景算」里被兜住（`SCENERY_UNIDENTIFIED_FRAMES`）。
DEFAULT_WARM_SPRITE_RATIO = 0.10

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


def recover_occupied_slots(
    frame: Image.Image, board: BoardSnapshot, star_detector, *, mirrored: bool = False,
) -> BoardSnapshot:
    """用整格英雄与星级的联合匹配纠正布景误判，不放宽颜色或纹理门槛。

    蓝色死骑与水面一样鲜艳，不能仅凭饱和度认作未解锁。只接受整格匹配
    至少 0.80、领先其他英雄星级至少 0.15 的证据；普通身份滑窗可能匹配到
    邻格溢出的半个英雄，不能拿来解锁格子。沿用装配好的识别器避免重复加载。
    """
    if star_detector is None:
        return board
    states = list(board.slots)
    for index, state in enumerate(states):
        if state is not SlotState.LOCKED:
            continue
        result = star_detector.identify(frame, index, mirrored=mirrored)
        if result is not None and result.score >= 0.80 and result.margin >= 0.15:
            states[index] = SlotState.OCCUPIED
    return BoardSnapshot(slots=tuple(states))


def _slot_region(index: int) -> Region:
    row, column = CANDIDATE_SLOTS[index]
    return Region(
        x=BOARD_COLUMNS[column],
        y=BOARD_ROWS[row],
        width=SLOT_WIDTH,
        height=SLOT_HEIGHT,
    )


def slot_region_for(index: int, *, mirrored: bool = False) -> Region:
    """第 `index` 个候选格位的相对区域；`mirrored=True` 取右侧（队员自己那块）。

    独立成模块级函数，是因为**棋盘、英雄、星级三个检测器都要用同一份几何**。
    各自算各自的话，只要有一处漏了镜像，读到的就是队友的棋盘，而三者的单测
    可以全绿——本项目已经在这类接缝上栽过好几次。
    """
    region = _slot_region(index)
    if not mirrored:
        return region
    return Region(
        x=1.0 - region.x - region.width,
        y=region.y,
        width=region.width,
        height=region.height,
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
        scenery_saturation: float = DEFAULT_SCENERY_SATURATION,
        warm_sprite_ratio: float = DEFAULT_WARM_SPRITE_RATIO,
    ) -> None:
        self._edge_templates = edge_templates
        self._unlock_threshold = unlock_threshold
        self._occupied_threshold = occupied_threshold
        self._scenery_saturation = scenery_saturation
        self._warm_sprite_ratio = warm_sprite_ratio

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

    def slot_region(self, index: int, *, mirrored: bool = False) -> Region:
        """第 `index` 个候选格位的相对区域（行优先，0 起）。

        `mirrored=True` 返回**水平镜像**后的位置：当队员时自己的棋盘在右侧，
        与队长那一侧完全镜像。

        镜像的是**格位**而不是画面。两种做法在几何上等价（实测逐张命中数完全
        相同），但镜像画面会把英雄的朝向一起翻过来——实机截图里队员自己棋盘上
        的英雄同样朝左，翻完就成了朝右，身份识别得改用另一套模板，还得保证每个
        英雄每个星级两个朝向的模板都齐。镜像格位则什么都不动。
        """
        return slot_region_for(index, mirrored=mirrored)

    def has_body(self, frame: Image.Image, index: int, *, mirrored: bool = False) -> bool:
        """这一格上半部有没有东西（与「占用」同一条纹理判据，不看颜色）。"""
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        gray = cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
        body = _sub_patch(
            gray, self.slot_region(index, mirrored=mirrored), 0.0, 1.0, _BODY_Y0, _BODY_Y1, None)
        return float((body.astype(np.float32) / 255.0).std()) >= self._occupied_threshold

    def detect(self, frame: Image.Image, *, mirrored: bool = False) -> BoardSnapshot:
        """判定 12 个候选格位的状态。`mirrored=True` 读右侧（队员自己的棋盘）。

        右侧的格 0 与格 1 曾经长期判不准：格 0 在镜像位置上压着蓝色机关塔，纹理
        0.143~0.145 与真英雄的 0.129~0.168 **区间重叠**，当时的结论是「不是调阈值
        能解决的」。实机后果是 `hero_count` 每帧偏大 1——配了「场上英雄数下限 5」
        却只召唤到 4 个就转去强化。

        现在靠**饱和度**分开了（见 `DEFAULT_SCENERY_SATURATION`）：未解锁的格子
        露出的是水面与机关塔，鲜艳；台座是灰的。五张队员实机截图 60 格全对，
        格 0、格 1 也在内。

        **进来先缩到参考尺度 598×1116**，与 `star_detector._to_gray` 同一条：
        空台座模板是按参考尺度的像素裁的，而 `_sub_patch` 只是把待比区域拉伸到
        模板尺寸——那不是归一化，只是事后补救，小图放大之后细节已经糊掉了。
        实测同一帧（`ScreenShot_2026-08-07_111452_127.png` 格 6）：561 宽下上半格
        只有 0.143，缩到 598 之后是 0.210，而门槛是 0.15——**一个尺度判错、
        另一个判对**。运行时 `runner` 本来就会缩放，所以这条只在直接喂原图的
        调用方身上发作（测试就是这么喂的），但正因如此它更容易漏。
        """
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        rgb = np.array(frame.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        saturation = hsv[:, :, 1]
        hue, value = hsv[:, :, 0], hsv[:, :, 2]
        warm = (
            ((hue <= 35) | (hue >= 140)) & (saturation > 90) & (value > 150)
        ).astype(np.float32)
        states = tuple(
            self._classify(
                gray, saturation, self.slot_region(index, mirrored=mirrored), warm
            )
            for index in range(len(CANDIDATE_SLOTS))
        )
        return BoardSnapshot(slots=states)

    def _classify(self, gray, saturation, region: Region, warm=None) -> SlotState:
        # **先看饱和度**：合作模式里还没解锁的格子什么都不画，直接露出背后的水面
        # 与蓝色机关塔，而分类器下一步的「纹理够高就是有英雄」分不开它们——塔楼
        # 纹理 0.143~0.145，真英雄 0.129~0.168，区间重叠，调阈值无解（模块说明里
        # 早有这句）。实机后果是 hero_count 每帧偏大 1：配了「下限 5」却只召唤到
        # 4 个就转去强化。
        #
        # 饱和度能分开是因为**台座是灰的**：72 个有标注的格子上，已解锁的（空的
        # 或站着人）最高 79.0，未解锁的最低 96.6，中间空着 17.6，没有重叠。
        sat = float(_sub_patch(saturation, region, 0.0, 1.0, 0.0, 1.0, None).mean())
        if sat >= self._scenery_saturation:
            # 鲜艳的精灵（雷神）也会把整格饱和度拉过线，靠暖色亮像素占比分开，
            # 见 `DEFAULT_WARM_SPRITE_RATIO`。没传 `warm` 时与从前逐字相同。
            if warm is None or float(
                _sub_patch(warm, region, 0.0, 1.0, 0.0, 1.0, None).mean()
            ) < self._warm_sprite_ratio:
                return SlotState.LOCKED

        body = _sub_patch(gray, region, 0.0, 1.0, _BODY_Y0, _BODY_Y1, None)
        texture = float((body.astype(np.float32) / 255.0).std())
        if texture >= self._occupied_threshold:
            # 有英雄。英雄只能站在已解锁格上，因此无需再看台座——而且此时
            # 台座正被小人挡着，看了反而会把格子误判成未解锁（见模块说明）。
            return SlotState.OCCUPIED

        # 没有英雄，台座没被遮挡，此时下沿匹配才是可靠的解锁判据。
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
        return SlotState.EMPTY if score >= self._unlock_threshold else SlotState.LOCKED
