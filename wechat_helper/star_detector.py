# -*- coding: utf-8 -*-
"""英雄星级与朝向识别：把格子按台座对齐后，与同英雄的参考格比对。

`HeroDetector` 只回答「这格是哪个英雄」，本模块回答「几星、朝哪边」。分开是
因为两者的判据完全不同——身份看图标，星级看格内小人的**数量**（1/2/3 星分别
是 1/2/3 个并排小人，4 星换成另一副更大的形态）。

**为什么曾经做不出来。** 早先试过五种做法全部失败（格内滑窗、整格归一化、
饱和度前景投影、背景相减数团块等），当时归因为「模板匹配对数量不敏感」。真正
的原因是**素材没有对齐**：手工裁的模板尺寸与边距各不相同，与按格位裁出的窗口
不同框，比出来的分数没有意义。用户点破了这一点——应当找一个稳定关键点作为
基准重新裁取。

**对齐分两级：整盘定位 + 局部滑动。**

第一级是**整盘一个偏移**（:meth:`StarDetector.estimate_offset`）。棋盘是刚性
网格，同一帧里所有格子的偏移必然相同——实测 77 个对齐良好的格子 dx 完全一致、
dy 相差 ≤2 像素。因此用「空台座下沿托板」在各格附近找锚点，只采信高分格
（`MIN_ANCHOR_SCORE`），取其中位数作为整盘偏移。

**逐格各找各的是错的**，这是走过的弯路：被 2~4 个小人挡住台座的格子会把锚点
锁到别的东西上，实测偏出 dy -16~-19 像素——不是分数低而已，是位置根本错了。
而它们恰恰是最需要对齐的格子。用户看图时那句「这里截图歪了、画面不完整」
指的就是这种格子。改用整盘偏移后，它们直接沿用其它格子给出的正确位置，
可用格子从 41/47 变成 47/47。

第二级是比对时在整盘偏移附近滑动 `MATCH_TOLERANCE` 像素。整盘偏移给的是正确
的**大致**位置，各格相对它仍有 ≤2 像素残差，而在 47x47 的小块上 2 像素足以把
相似度从 0.7 打到 0.38（`三星暴风完整棋盘图` 格 2 实测）。搜索余量必须小：
早先用 0.3 格的余量做逐格搜索时，模板会锁到**相邻格子**的台座上，同类相似度
反而掉到 0.144，低于跨星级的 0.247。

无法估出整盘偏移（可信格少于 `MIN_ANCHOR_SLOTS`）时一律返回 ``None``——拿一块
位置存疑的画面去比，会得到一个看似有分数、实则无意义的答案，比明说不知道
危险得多。

**类别是 (英雄, 星级)，不含朝向。** 这一条来自用户的一句话——「无论左右，只要
星级一样就能合成……左右对我来说都无所谓，因为都是镜像翻转而已」。此前把朝向
当成类别的一部分，等于在解一个不存在的问题：类别数从 32 降到 16，素材覆盖率
当即从 18/32 变成 14/16。

**镜像增广因此重新可用。** 早先测过「用 cv2.flip 把朝右模板当作朝左模板」，
被数据否掉：翻转后与真实朝左只有 0.458~0.737，和跨星级的最高分 0.614 重叠
（翻转把台座背景也翻了，而台座受光方向固定）。但那是拿翻转图去**冒充另一个
类别**。类别 collapse 之后，翻转图只是同一个类的**又一个候选模板**——翻转不
改变星级，逻辑上安全。实测留一法覆盖率 83% → 88%，准确率维持 100%。

**判定范围**：只在同一英雄的模板内部比较（身份先由 `HeroDetector` 定），
16 选 1 进一步降成 4 选 1。

**留一法评估**（48 个标注格子，逐格标注由用户给出）：判对 42、**判错 0**、
未知 6，有效识别率 88%。

**素材缺口用合成模板补齐**（`_synthesise_missing`）。用户手上没有含 4 星河掌柜的
战斗截图，只有一张手工裁的单格精灵图。手工图不能直接当模板——尺寸与边距各不
相同（39×50 ~ 64×60），与按格位裁出的窗口不同框，这正是早期五次失败的根因。
但把精灵**贴到空台座的对齐窗口上**就能造出同框的伪模板；贴合参数由那些
「既有手工图又有真实样本」的 20 个组合网格搜索得出（全局一组，非逐例微调）。

有效性由实测给出而非推理：**只用合成模板去分类 48 个真实格子，判对 45、
判错 0、未知 3**——比真实模板留一法的 42/0/6 还好，因为合成覆盖了全部朝向
组合而真实样本有缺口。合成只用来**补缺口**，某类一旦有真实样本就不再合成，
将来补上真图会自动接管。

**当前 16/16 类全覆盖**（其中河掌柜 4 星靠合成）。仍然认不出的格子会因低于
`DEFAULT_MATCH_THRESHOLD` 返回 ``None``，**不会**被判成最像的那个——合成时
拖错英雄的代价远高于漏掉一次合成，所以宁可说不知道。
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image

from wechat_helper.board_detector import (
    CANDIDATE_SLOTS,
    BoardSnapshot,
    SlotState,
    _slot_region,
    slot_region_for,
    _sub_patch,
)
from wechat_helper.hero_detector import color_excluded
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

#: 对齐锚点在格内的取材范围：**下沿托板**那一窄条。
#:
#: 这里刻意不复用 `board_detector._SLOT_EDGES`——那个常量表达的是「拿格子的
#: 哪一部分去和空台座比对」，会随解锁判据的演进而改（已从「下沿+左边框」变成
#: 「整格」）。本模块需要的是「一条位置精确、结构独特、可用于定位的窄条」，
#: 是另一件事，两者只是碰巧曾经相同。共用常量时改一处就把这里打断了。
_ANCHOR_BOUNDS = (0.00, 1.00, 0.75, 1.00)

#: 模板取材清单：每个（英雄, 星级, 朝向）组合记一处「哪张棋盘截图的第几格」。
#: 可选字段「镜像」：为真表示格位下标按**右侧棋盘**（队员视角）解释。
#: 标注来自用户对 `英雄/待标注_星级簇代表.png` 的逐簇标注。
DEFAULT_MANIFEST = Path(__file__).resolve().parent.parent / "config" / "星级模板取材.json"
#: 空台座参考截图，用于裁出对齐锚点（下沿托板）。
DEFAULT_ANCHOR_IMAGE = Path(__file__).resolve().parent.parent / "状态" / "召唤前_未召唤英雄.png"
#: 锚点所在的格位下标（该格在参考截图中确定为空台座）。
_ANCHOR_SLOT_INDEX = 6

#: 定位台座时格位四周留出的搜索余量（格宽/格高的比例）。超过 0.3 会锁到邻格。
SEARCH_PADDING = 0.2
#: 比对时允许在整盘偏移附近滑动的像素数。整盘偏移只给出正确的大致位置，
#: 各格相对它仍有 ≤2 像素残差（实测），取 3 像素刚好覆盖并留一点余量。
MATCH_TOLERANCE = 3
#: 以台座下沿为原点回推窗口时，向上/向下各取的比例（下沿位于格内约 75% 处）。
_CROP_UP, _CROP_DOWN = 0.75, 0.25

#: 单格锚点可信度门控：只有分数不低于此值的格子才参与**整盘偏移**的估计。
#: 实测被遮挡的格子 0.270~0.849，未被遮挡的一律 ≥0.98。
MIN_ANCHOR_SCORE = 0.90
#: 估计整盘偏移所需的最少可信格数。低于此数说明画面根本不像棋盘，返回未知。
MIN_ANCHOR_SLOTS = 3

#: 高分那条路走不通时，要几个格子**互相印证**出同一个偏移才采信（见
#: `_largest_consistent` 与 `estimate_offset` 的说明）。比 `MIN_ANCHOR_SLOTS` 更严：
#: 单格证据更弱，就得多要几个。
MIN_CONSISTENT_SLOTS = 4

#: 两个格子的偏移差到多少以内算「同一个答案」。实测同一帧里对齐的格子 dx 完全相同、
#: dy 相差 ≤2 像素，而被挡住的格子偏出 16~40 像素——中间空得很开。
CONSISTENT_TOLERANCE = 2
#: 手工单格精灵图的目录（每个英雄一个子目录），与 `HeroDetector` 共用同一批素材。
DEFAULT_SPRITE_ROOT = Path(__file__).resolve().parent.parent / "英雄"
#: 合成模板时，精灵中心在格子窗口中的相对位置，以及相对原尺寸的缩放。
#:
#: 由那些「既有手工精灵图、又有真实棋盘样本」的 20 个组合网格搜索得出——是
#: 全局一组参数，不是逐例微调，因此过拟合风险很低。实测与真实样本的平均
#: 相似度 0.717，与真实模板之间的同类相似度中位数 0.73 基本相当。
SPRITE_CENTER = (0.50, 0.40)
SPRITE_SCALE = 1.10
#: 合成模板取材用的空台座格位（在 `DEFAULT_ANCHOR_IMAGE` 中确定为空）。
_EMPTY_SLOT_INDEX = 6

#: 判定阈值：低于此分视为素材没覆盖到该类，返回未知而不是硬判成最像的那个。
#:
#: 留一法在 0.50 / 0.55 / 0.60 三档下结果**完全相同**（判对 42、判错 0、未知 5），
#: 说明正确答案与拒绝线之间有很宽的余量。既然收紧不损失召回，就取最严的一档——
#: 素材还缺河掌柜 2 星与 4 星，阈值越高，这两类被误判成别的星级的风险越小。
DEFAULT_MATCH_THRESHOLD = 0.60
#: 最高分与「最佳异星级分」之差的下限，差距太小说明两个星级难以区分，返回未知。
DEFAULT_MIN_MARGIN = 0.10


@dataclass(frozen=True)
class StarLevel:
    """一个格子里识别出的星级。

    **刻意不含朝向**：合成只要求「同英雄同星级」，左右朝向不影响能否合成
    （用户确认）。朝向在本模块内部仍然存在——它是同一星级的两种画法，但那是
    实现细节，对外暴露只会让调用方以为它有意义。
    """

    star: int
    score: float
    #: 与「最佳异星级模板」的分差，越大越可信。
    margin: float


@dataclass(frozen=True)
class HeroStar:
    """联合判定的结果：英雄身份与星级一起给出。"""

    hero: str
    star: int
    score: float
    margin: float


@dataclass(frozen=True)
class StarTemplate:
    hero: str
    star: int
    image: np.ndarray
    #: 该模板取材时的朝向；`mirrored` 表示这是由镜像翻转得到的候选。
    direction: str = ""
    mirrored: bool = False
    #: 是否由手工单格精灵图贴到空台座上合成而来（而非从真实棋盘裁出）。
    #: 保留这个标记是为了让「素材成色」可查——合成模板实测有效，但终究不如
    #: 真实样本，将来补上真图时应当能一眼看出哪些类别还在靠合成撑着。
    synthetic: bool = False


def _to_gray(frame: Image.Image) -> np.ndarray:
    """转灰度，**先把画面归一化到参考尺度**。

    本模块从头到尾按**像素**办事：对齐锚点是从一张 598x1116 的截图上裁的，
    模板也是按各自取材图的原生像素裁的。于是尺度一变，画面上同一块台座就与
    锚点不同框——实测 561x1040 的截图锚点分从 1.000 掉到 0.947、可信格从
    8/12 掉到 5/12，最差的一张只剩 2 格，低于 `MIN_ANCHOR_SLOTS`，**整盘偏移
    直接估不出来**。在这种错位下裁出来的模板自比只有 0.55，还会把 3 星判成 2 星。

    这一条一直没暴露，是因为此前每张取材图都是 598~600 宽（差 0.3%），而
    `runner` 早就把每一帧都缩放到参考尺度了。美人鱼那两张 561 的截图是第一个
    真正不同尺度的取材来源。**与难度层字模是同一个 bug**：模板在一种尺度下裁、
    运行时在另一种尺度下比。

    归一化放在这里而不是交给调用方，是因为 `build()` 读取材图时也必须走这一步，
    而取材是模块自己发起的——调用方插不上手。窗口宽高比由游戏固定，等比缩放
    不会引入形变。
    """
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return cv2.cvtColor(np.array(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)


def _as_reference(frame: Image.Image) -> Image.Image:
    """与 `_to_gray` 同一条：先缩到参考尺度，颜色闸按参考尺度的像素量。"""
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


def _similarity(window: np.ndarray, template: np.ndarray) -> float:
    """模板在窗口内滑动取最高分。窗口比模板大出的部分即为容许的位置残差。"""
    if template.shape[0] > window.shape[0] or template.shape[1] > window.shape[1]:
        template = cv2.resize(template, (window.shape[1], window.shape[0]))
    return float(cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED).max())


#: 借用别人星级模板的英雄：`{自己: 借谁的}`。
#:
#: 目前只有幻天使借天使——见 `_detect_gray` 里的说明。**这不是通用机制**：
#: 借用只在「灰度下确实是同一张图」时成立，别拿它去凑别的缺口。
_STAR_TEMPLATE_ALIAS = {"幻天使": "天使"}


#: 本侧最大一致簇的锚点均分低于这个数算「弱」，对侧均分再高出下面那么多就改用
#: 对侧。实测算错的两组 0.53~0.54、算对的 0.68~0.69；可靠的本侧聚类有 0.80 以上。
WEAK_CLUSTER_QUALITY = 0.60
OPPOSITE_CLUSTER_LEAD = 0.08


class StarDetector:
    """在已占用的棋盘格子上识别英雄星级与朝向。"""

    def __init__(
        self,
        *,
        anchor: np.ndarray,
        templates: tuple[StarTemplate, ...],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_margin: float = DEFAULT_MIN_MARGIN,
        min_anchor_score: float = MIN_ANCHOR_SCORE,
        padding: float = SEARCH_PADDING,
    ) -> None:
        if not templates:
            raise ValueError("没有可用的星级模板")
        self._anchor = anchor
        self._templates = templates
        self._threshold = threshold
        self._min_margin = min_margin
        self._min_anchor_score = min_anchor_score
        self._padding = padding

    @property
    def templates(self) -> tuple[StarTemplate, ...]:
        """已加载的模板。取材本身没对齐好的组合不会出现在这里。"""
        return self._templates

    @classmethod
    def build(
        cls,
        manifest_path: str | Path = DEFAULT_MANIFEST,
        anchor_image: str | Path = DEFAULT_ANCHOR_IMAGE,
        **options,
    ) -> "StarDetector":
        """按取材清单从真实棋盘截图上裁出模板。

        取材格自身对齐不好的组合会被**跳过**——一个歪掉的模板会让该英雄的
        全部匹配失真，宁可这个组合识别不出来。
        """
        root = Path(manifest_path).resolve().parent.parent
        with Image.open(anchor_image) as source:
            anchor = _sub_patch(
                _to_gray(source), _slot_region(_ANCHOR_SLOT_INDEX), *_ANCHOR_BOUNDS, None
            )

        entries = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        detector = cls(
            anchor=anchor,
            templates=(StarTemplate(hero="", star=0, image=anchor),),  # 占位，仅为估偏移
            **options,
        )

        templates: list[StarTemplate] = []
        boards: dict[tuple[str, bool], tuple[np.ndarray, tuple[int, int] | None]] = {}
        for entry in entries:
            path = entry["取材截图"]
            mirrored = bool(entry.get("镜像", False))
            # 偏移要**按取材那一侧算**：整盘偏移是相对该侧棋盘的标称位置量的，
            # 拿左侧的偏移去裁右侧格位会整块错位，裁出来的模板连自己都认不出。
            key = (path, mirrored)
            if key not in boards:
                with Image.open(root / path) as source:
                    gray = _to_gray(source)
                boards[key] = (gray, detector.estimate_offset(gray, mirrored=mirrored))
            gray, offset = boards[key]
            if offset is None:
                continue
            # 「镜像」可省，缺省是**左侧棋盘**（队长视角）——绝大多数取材都在那边。
            # 加这一项是因为有些星级只在队员那半边出现过（美人鱼 3 星就是），
            # 而写死左侧就等于「有截图也用不上」。
            location = Region(**entry["区域"]) if "区域" in entry else entry["格位"]
            patch = _patch_at(gray, location, offset, mirrored=mirrored)
            if patch is None:
                continue
            hero, star, direction = entry["英雄"], int(entry["星级"]), entry["朝向"]
            templates.append(
                StarTemplate(hero=hero, star=star, direction=direction, image=patch)
            )
            # 镜像增广：同一星级的另一种朝向。翻转不改变星级，因此这只是给
            # 同一个类多一个候选，不会引入新的类别。实测把留一法覆盖率从
            # 83% 提到 88%，准确率维持 100%。
            templates.append(
                StarTemplate(
                    hero=hero,
                    star=star,
                    direction=direction,
                    image=cv2.flip(patch, 1),
                    mirrored=True,
                )
            )
        templates.extend(_synthesise_missing(templates, detector, anchor_image))
        return cls(anchor=anchor, templates=tuple(templates), **options)

    def estimate_offset(
        self, gray: np.ndarray, *, mirrored: bool = False
    ) -> tuple[int, int] | None:
        offset = self._strong_offset(gray, mirrored=mirrored)
        if offset is not None:
            return offset
        offset = self._cluster_offset(gray, mirrored=mirrored)
        if offset is not None:
            quality = self._cluster_quality(gray, mirrored)
            # **本侧只有一组弱聚类时要看对侧有没有强得多的证据。** 实机
            # 2026-11-30：右侧四个 0.49~0.57 的锚点被绿圈带着一起偏到 dx=-8，
            # 聚类认为它们互相印证，整盘星级全读不出；同一帧左侧那组均分 0.69、
            # 给出正确答案。本侧聚类本身不弱时不动它——对侧高分锚点也锁错过
            # （偏出整整一排台座）。
            if quality >= WEAK_CLUSTER_QUALITY or (
                self._cluster_quality(gray, not mirrored) - quality < OPPOSITE_CLUSTER_LEAD
            ):
                return offset
        # 两块棋盘同处刚性画面，镜像横向偏移、共用纵向偏移。满屏特效挡住
        # 己方全部台座时仍须由对侧的实际锚点证明，不能使用历史值或默认值。
        opposite = self._estimate_side_offset(gray, mirrored=not mirrored)
        return (-opposite[0], opposite[1]) if opposite is not None else offset

    def _cluster_quality(self, gray: np.ndarray, mirrored: bool) -> float:
        """一侧最大一致簇的锚点平均分。"""
        cluster = _largest_consistent(self._anchor_hits(gray, mirrored))
        return float(np.mean([hit[2] for hit in cluster])) if cluster else 0.0

    def _anchor_hits(self, gray: np.ndarray, mirrored: bool) -> list:
        return [
            hit
            for hit in (
                _anchor_hit(gray, index, self._anchor, self._padding, mirrored)
                for index in range(len(CANDIDATE_SLOTS))
            )
            if hit is not None
        ]

    def _estimate_side_offset(
        self, gray: np.ndarray, *, mirrored: bool = False
    ) -> tuple[int, int] | None:
        """只用一侧估计偏移：先信高分锚点，不够再看低分聚类。"""
        strong = self._strong_offset(gray, mirrored=mirrored)
        return strong if strong is not None else self._cluster_offset(gray, mirrored=mirrored)

    def _strong_offset(
        self, gray: np.ndarray, *, mirrored: bool = False
    ) -> tuple[int, int] | None:
        """估计整盘偏移：取各格锚点命中位置的中位数，只采信高分格。

        棋盘是刚性网格，同一帧里所有格子的偏移必然一致（实测 77 个可信格
        dx 完全相同、dy 相差 ≤2 像素）。因此**不必也不该逐格各找各的**——
        被小人挡住台座的格子会把锚点锁到别处（实测偏出 16~19 像素），而它们
        正是最需要对齐的格子。让它们直接沿用其它格子的结论即可。

        可信格少于 `MIN_ANCHOR_SLOTS` 时**还有一条退路**：不看分数，改看有没有几个
        格子**互相印证**出同一个偏移（`_largest_consistent`）。两条判据的分界线是
        「证据从哪来」——前者信单格的匹配分，后者信多个独立来源的一致性。
        两条都不成立才返回 ``None``：画面根本不像棋盘。
        """
        all_hits = self._anchor_hits(gray, mirrored)
        hits = [hit for hit in all_hits if hit[2] >= self._min_anchor_score]
        if len(hits) >= MIN_ANCHOR_SLOTS:
            return (
                int(np.median([hit[0] for hit in hits])),
                int(np.median([hit[1] for hit in hits])),
            )
        # 两个独立台座同时给出一致位置，比单个高分更可靠；先保留一颗
        # 达到原门槛的锚点，另一颗至少0.88，并要求二者的位置相互印证。
        strong = _largest_consistent([hit for hit in all_hits if hit[2] >= 0.88])
        if len(strong) >= 2 and any(hit[2] >= self._min_anchor_score for hit in strong):
            return (
                int(np.median([hit[0] for hit in strong])),
                int(np.median([hit[1] for hit in strong])),
            )
        return None

    def _cluster_offset(
        self, gray: np.ndarray, *, mirrored: bool = False
    ) -> tuple[int, int] | None:
        # **退一步：分数够不着门槛，但几个格子互相印证出同一个偏移。**
        #
        # 实机 2026-10-06（彩虹5层、右侧棋盘坐满、满屏特效）：12 格里只有 1 格过
        # 0.9，而格 3/4/5/6/7/8/11 七个各自给出 dy=-2~-5、dx=0~1，彼此对得很齐
        # ——**答案本来就是对的，只是分数够不着**。全扔掉的后果是整盘星级失明，
        # 而星级未知的格子不参与配对、僵局也在同一份候选里挑，于是一局彻底停住；
        # 使用者看到的是「两个 2 星死亡骑士为什么不合」。
        #
        # **这不是把门槛调低。** 判据换成了「几个格子给出同一个答案」：被英雄与特效
        # 挡住的格子会把锚点锁到别处（那一帧实测 dy=-21~-40），它们不会碰巧聚到
        # 一起；真正对齐的格子天然聚在一起。交叉验证也对得上——同一帧另一侧走的是
        # 高分那条路，两边算出的纵向偏移一致（有测试钉着）。
        cluster = _largest_consistent(self._anchor_hits(gray, mirrored))
        if len(cluster) < MIN_CONSISTENT_SLOTS:
            return None
        return (
            int(np.median([hit[0] for hit in cluster])),
            int(np.median([hit[1] for hit in cluster])),
        )

    def detect(
        self, frame: Image.Image, slot_index: int, hero: str, *, mirrored: bool = False
    ) -> StarLevel | None:
        """识别单个格子的星级；对齐失败、素材未覆盖或区分度不足时返回 ``None``。

        `mirrored=True` 读右侧（当队员时自己的棋盘）。整盘偏移的估计也会跟着
        镜像——它靠各格台座下沿对齐，不镜像的话就是拿队友棋盘去对齐自己这一侧，
        偏移估歪了后面每一格都白搭。
        """
        gray = _to_gray(frame)
        offset = self.estimate_offset(gray, mirrored=mirrored)
        if offset is None:
            return None
        return self._detect_gray(gray, slot_index, hero, offset, mirrored)

    def detect_region(self, frame: Image.Image, region: Region, hero: str, *, mirrored: bool = False) -> StarLevel | None:
        """识别独立位置的英雄星级；使用同帧棋盘对齐，不把额外位置计入棋盘。"""
        gray = _to_gray(frame)
        offset = self.estimate_offset(gray, mirrored=mirrored)
        if offset is None:
            return None
        return self._detect_gray(gray, region, hero, offset, mirrored)

    def detect_board(
        self,
        frame: Image.Image,
        board: BoardSnapshot,
        identities,
        *,
        mirrored: bool = False,
    ) -> tuple[StarLevel | None, ...]:
        """按棋盘快照逐格识别，只处理「已占用且认出了英雄」的格子。

        `identities` 取自 `HeroDetector.identify_board`，与 `board.slots` 等长。
        整盘偏移**只估一次**，全部格子共用。

        **跳过与否只看格子状态，不看身份。** 身份认不出不代表格子里没英雄——
        实测 `HeroDetector` 会在拥挤的格子上失手（4.png 格 2、格 3）。这类格子
        改用 :meth:`identify` 联合判定兜底，而不是当作空格丢掉。
        """
        gray = _to_gray(frame)
        offset = self.estimate_offset(gray, mirrored=mirrored)
        if offset is None:
            return tuple(None for _ in board.slots)

        results: list[StarLevel | None] = []
        rgb = None
        for index, state in enumerate(board.slots):
            if state is not SlotState.OCCUPIED:
                results.append(None)
                continue
            identity = identities[index] if index < len(identities) else None
            if identity is not None:
                results.append(
                    self._detect_gray(gray, index, identity.hero, offset, mirrored)
                )
                continue
            # 联合判定的候选池里，雷神、白蛇的模板要先过颜色关（与 `HeroDetector` 同一条理由：
            # 它的灰度模板会去抢妲己等英雄的格子、把领先量压到门槛以下）。
            if rgb is None:
                rgb = np.array(_as_reference(frame).convert("RGB"))
            slot_region = slot_region_for(index, mirrored=mirrored)
            joint = self._identify_gray(
                gray, index, offset, mirrored,
                exclude=color_excluded(rgb, slot_region),
            )
            results.append(
                StarLevel(star=joint.star, score=joint.score, margin=joint.margin)
                if joint is not None
                else None
            )
        return tuple(results)

    def identify(
        self, frame: Image.Image, slot_index: int, *, mirrored: bool = False
    ) -> HeroStar | None:
        """不依赖 `HeroDetector`，直接从对齐后的格子图判出英雄与星级。

        实测联合判定的留一法成绩与「先定身份再判星级」完全相同（判对 42、
        判错 0、未知 5）——对齐后的格子图本身就足以确定身份。这里把它当作
        **兜底**而非替换：`HeroDetector` 能认出来时沿用它的结论（候选范围更小、
        更快），认不出来时才走这条路，把原本只能作废的格子救回来。
        """
        gray = _to_gray(frame)
        offset = self.estimate_offset(gray, mirrored=mirrored)
        if offset is None:
            return None
        rgb = np.array(_as_reference(frame).convert("RGB"))
        excluded = color_excluded(rgb, slot_region_for(slot_index, mirrored=mirrored))
        return self._identify_gray(gray, slot_index, offset, mirrored, exclude=excluded)

    def _identify_gray(
        self,
        gray: np.ndarray,
        slot_index: int,
        offset: tuple[int, int],
        mirrored: bool = False,
        exclude: tuple[str, ...] = (),
    ) -> HeroStar | None:
        patch = _patch_at(gray, slot_index, offset, MATCH_TOLERANCE, mirrored)
        if patch is None:
            return None

        scored = sorted(
            ((_similarity(patch, t.image), t) for t in self._templates if t.hero not in exclude),
            key=lambda item: item[0],
            reverse=True,
        )
        best_score, best = scored[0]
        key = (best.hero, best.star)
        rival = next(
            (score for score, t in scored if (t.hero, t.star) != key), 0.0
        )
        margin = best_score - rival
        if best_score < self._threshold or margin < self._min_margin:
            return None
        return HeroStar(
            hero=best.hero, star=best.star, score=best_score, margin=margin
        )

    def _detect_gray(
        self,
        gray: np.ndarray,
        slot_index: int | Region,
        hero: str,
        offset: tuple[int, int],
        mirrored: bool = False,
    ) -> StarLevel | None:
        # **幻天使借用天使的星级模板。** 它与天使是同一个角色模型、只有配色不同
        # （使用者原话：「就是颜色有点不一样，幻天使的头发是粉色的」），而星级模板
        # 走灰度、看的是并排几个小人——两者在灰度下本来就是同一张图。
        #
        # 不借的话它**没有任何星级模板**，星级恒为 `None`，而 `mergeable` 按设计
        # 跳过星级未知的格子：万能牌一次都用不出去，日志只会写「没有可合的一对」。
        # 这正是本项目反复出现的静默失效形态，实测这五格改之前全是 None。
        hero = _STAR_TEMPLATE_ALIAS.get(hero, hero)
        # 查询窗口留出滑动余量；模板本身按精确格位裁（见 build）。
        patch = _patch_at(gray, slot_index, offset, MATCH_TOLERANCE, mirrored)
        if patch is None:
            return None

        scored = sorted(
            (
                (_similarity(patch, template.image), template)
                for template in self._templates
                if template.hero == hero
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        if not scored:
            return None

        best_score, best = scored[0]
        # 竞争者取「不同星级」的最高分——同星级的另一种朝向不是竞争者，它和
        # 最佳模板属于同一个类别，拿它算 margin 会把正确答案自己挤掉。
        rival = next(
            (score for score, template in scored if template.star != best.star), 0.0
        )
        margin = best_score - rival
        if best_score < self._threshold or margin < self._min_margin:
            return None
        return StarLevel(star=best.star, score=best_score, margin=margin)


_SPRITE_NAME = re.compile(r"^(?P<hero>.+)_(?P<star>[1-4])星_(?P<direction>朝左|朝右)\.png$")


def _compose_sprite(base: np.ndarray, sprite: np.ndarray) -> np.ndarray:
    """把手工精灵图贴到空台座窗口上，得到一张与真实格子同框的伪模板。

    手工图是**矩形裁剪、自带一小块背景**（无透明通道），因此整块贴上即可，
    不需要抠图。
    """
    height, width = base.shape
    scaled_h = max(4, round(sprite.shape[0] * SPRITE_SCALE))
    scaled_w = max(4, round(sprite.shape[1] * SPRITE_SCALE))
    small = cv2.resize(sprite, (scaled_w, scaled_h))

    out = base.copy()
    left = round(SPRITE_CENTER[0] * width - scaled_w / 2)
    top = round(SPRITE_CENTER[1] * height - scaled_h / 2)
    src_x, src_y = max(0, -left), max(0, -top)
    left, top = max(0, left), max(0, top)
    right = min(width, left + scaled_w - src_x)
    bottom = min(height, top + scaled_h - src_y)
    if right <= left or bottom <= top:
        return out
    out[top:bottom, left:right] = small[
        src_y : src_y + (bottom - top), src_x : src_x + (right - left)
    ]
    return out


def _synthesise_missing(
    templates: list[StarTemplate],
    detector: "StarDetector",
    anchor_image: str | Path,
    sprite_root: str | Path = DEFAULT_SPRITE_ROOT,
) -> list[StarTemplate]:
    """为没有真实棋盘样本的 (英雄, 星级) 合成模板。

    **只补缺口**：某个类别一旦有了真实样本就不再合成，将来补上真图会自动
    接管。合成模板实测有效（只用合成模板分类 48 个真实格子：判对 45、判错 0、
    未知 3），但终究是权宜之计。
    """
    covered = {(t.hero, t.star) for t in templates}

    with Image.open(anchor_image) as source:
        gray = _to_gray(source)
    offset = detector.estimate_offset(gray)
    if offset is None:
        return []
    base = _patch_at(gray, _EMPTY_SLOT_INDEX, offset)
    if base is None:
        return []

    synthesised: list[StarTemplate] = []
    root = Path(sprite_root)
    if not root.exists():
        return []
    for hero_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        # `rglob`：皮肤各占英雄目录下的一层子目录（见 `HeroDetector.build`）。
        # 合成星级模板拿的是**手工单格精灵图**，皮肤换了精灵图也换，缺口同样
        # 要按皮肤各补一份，所以这里必须递归——只扫一层的话，穿着皮肤的英雄
        # 会静静地一张合成模板都没有。
        for path in sorted(hero_dir.rglob("*.png")):
            match = _SPRITE_NAME.match(path.name)
            if match is None:
                continue
            hero, star = match.group("hero"), int(match.group("star"))
            if (hero, star) in covered:
                continue
            sprite = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
            if sprite is None:
                continue
            patch = _compose_sprite(base, sprite)
            for image, mirrored in ((patch, False), (cv2.flip(patch, 1), True)):
                synthesised.append(
                    StarTemplate(
                        hero=hero,
                        star=star,
                        direction=match.group("direction"),
                        image=image,
                        mirrored=mirrored,
                        synthetic=True,
                    )
                )
    return synthesised


def _anchor_hit(
    gray: np.ndarray,
    slot_index: int,
    anchor: np.ndarray,
    padding: float,
    mirrored: bool = False,
) -> tuple[int, int, float] | None:
    """在格位附近找台座下沿，返回 ``(dx, dy, 匹配分)``——相对标称位置的偏移。"""
    height, width = gray.shape
    left, top, right, bottom = slot_region_for(slot_index, mirrored=mirrored).to_pixels(
        width, height
    )
    slot_width, slot_height = right - left, bottom - top
    pad_x, pad_y = int(slot_width * padding), int(slot_height * padding)

    y0, y1 = max(0, top - pad_y), min(height, bottom + pad_y)
    x0, x1 = max(0, left - pad_x), min(width, right + pad_x)
    window = gray[y0:y1, x0:x1]
    if window.shape[0] < anchor.shape[0] or window.shape[1] < anchor.shape[1]:
        return None

    _, score, _, location = cv2.minMaxLoc(
        cv2.matchTemplate(window, anchor, cv2.TM_CCOEFF_NORMED)
    )
    nominal_y = top + int(slot_height * _CROP_UP)
    return (x0 + location[0]) - left, (y0 + location[1]) - nominal_y, float(score)


def _largest_consistent(hits: list[tuple[int, int, float]]) -> list[tuple[int, int, float]]:
    """挑出最大的一簇「彼此偏移一致」的命中。

    棋盘是刚性网格，同一帧里对齐的格子必然给出同一个偏移；被挡住的格子把锚点锁到
    别处，彼此之间也对不齐。所以「最大的一致簇」就是正确答案所在的那一簇。

    簇以每个命中为中心各算一次（候选只有 12 个，穷举最省心），取最大的那个。
    """
    best: list[tuple[int, int, float]] = []
    for 中心 in hits:
        簇 = [
            hit
            for hit in hits
            if abs(hit[0] - 中心[0]) <= CONSISTENT_TOLERANCE
            and abs(hit[1] - 中心[1]) <= CONSISTENT_TOLERANCE
        ]
        if len(簇) > len(best):
            best = 簇
    return best


def _patch_at(
    gray: np.ndarray,
    slot_index: int | Region,
    offset: tuple[int, int],
    tolerance: int = 0,
    mirrored: bool = False,
) -> np.ndarray | None:
    """按标称格位加整盘偏移裁出窗口，四周可多留 `tolerance` 像素。越界返回 ``None``。

    留出余量是为了让后续的模板匹配能在这一小范围内滑动。整盘偏移给的是**正确
    的大致位置**（避免锁到十几像素外的邻格台座），但各格相对它仍有 ≤2 像素的
    残差——在 47x47 的小块上，2 像素足以把相似度从 0.7 打到 0.38。
    """
    height, width = gray.shape
    region = slot_index if isinstance(slot_index, Region) else slot_region_for(slot_index, mirrored=mirrored)
    left, top, right, bottom = region.to_pixels(
        width, height
    )
    slot_width, slot_height = right - left, bottom - top

    base_x = left + offset[0]
    base_y = top + int(slot_height * _CROP_UP) + offset[1]
    crop_top = int(base_y - slot_height * _CROP_UP) - tolerance
    crop_bottom = int(base_y + slot_height * _CROP_DOWN) + tolerance
    crop_left, crop_right = base_x - tolerance, base_x + slot_width + tolerance
    if crop_top < 0 or crop_bottom > height or crop_left < 0 or crop_right > width:
        return None
    patch = gray[crop_top:crop_bottom, crop_left:crop_right]
    return patch if patch.size else None
