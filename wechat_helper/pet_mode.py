# -*- coding: utf-8 -*-
"""保卫宠物玩法：与合作模式**只有入口不同**（使用者 2026-11-30）。

**两样都打**：开了「先打保卫宠物」就先打它，宠物币打满（很快）后转打合作模式，
第二天再从保卫宠物开始。主循环启动时把两套（`PlayKit`）都备好，只在还没开局的页面
（`SWITCH_SEAMS`）上整套切换。

组队、战斗、打法全部沿用合作模式，所以这里不另写引擎，只做三件事：

1. 把保卫宠物那几页**翻译成合作模式的同类页面**（`translate_state`），引擎、绕道接缝、
   局数记账一字不改地复用；停在另一种玩法的大厅上翻成单独的状态，让引擎退出去。
2. 大厅按钮的位置与合作模式不同：`regions.json` 里的 `保卫宠物_<原名>` 覆盖原名
   （`pet_regions`），点击坐标与大厅识别用同一份。
3. 宠物币每日有上限，**打满就转去打合作**（`read_coins_full`）。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from wechat_helper.config import TeamMode
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 页面签名里那四个保卫宠物状态。
PET_LOBBY_EMPTY = "PET_LOBBY_EMPTY"
PET_TEAM_READY = "PET_TEAM_READY"
PET_MEMBER_WAITING = "PET_MEMBER_WAITING"
PET_RESULT = "PET_RESULT"

#: 由本模块改写出来的状态：停在**另一种玩法**的大厅（没投入任何东西，退出去）。
OTHER_MODE_LOBBY = "OTHER_MODE_LOBBY"
#: 停在另一种玩法的**组队中**页面（只可能是人手动进去的）：什么都不点。
OTHER_MODE_TEAM = "OTHER_MODE_TEAM"

#: 这些名字在保卫宠物玩法下换用 `保卫宠物_<原名>` 那份区域。
OVERRIDDEN_REGIONS = (
    "组队邀请入口", "挑战按钮", "请离按钮", "退队按钮", "聊天入口", "挑战票券", "队友区域",
)
_PREFIX = "保卫宠物_"


#: 允许整套切换玩法的页面（识别出来的原始状态）：都还没开局，没投入任何东西。
#: 组好队、等队长、战斗与结算一律不切——跨天时正在进行的那一局打完再说。
SWITCH_SEAMS = frozenset(
    {PET_LOBBY_EMPTY, "COOP_IDLE", "TEAM_LOBBY_EMPTY", "MAIN_CITY", "HOME"})


@dataclass(frozen=True)
class PlayKit:
    """一种玩法下与另一种不同的全部东西。**换玩法就整套换**，少换一样都不会报错。"""

    lobby_detector: object
    member_detector: object
    point_source: Callable
    #: 下面四样与这三个开关是合作专属的，保卫宠物那套一律为空／关。
    stamina: object = None
    stamina_detector: object = None
    ticket_detector: object = None
    coop_ticket_detector: object = None
    claim_double_reward: bool = False
    accept_battle_invite: bool = False
    difficulty_layers: tuple[str, ...] = ()


def translate_state(state: str, pet: bool, role: TeamMode) -> str:
    """识别出来的页面 → 引擎看到的页面。"""
    if state == PET_RESULT:
        return "VICTORY_RESULT"
    if not pet:
        return state
    if state == PET_LOBBY_EMPTY:
        # 同一页身兼两职：队长在这里点「邀请」（组队大厅），队员从这里开聊天窗
        # 去招募频道（待机页）。
        return "COOP_IDLE" if role is TeamMode.MEMBER_JOIN else "TEAM_LOBBY_EMPTY"
    if state == PET_TEAM_READY:
        return "TEAM_READY"
    if state == PET_MEMBER_WAITING:
        return "MEMBER_WAITING"
    if state in ("COOP_IDLE", "TEAM_LOBBY_EMPTY"):
        return OTHER_MODE_LOBBY
    if state in ("TEAM_READY", "MEMBER_WAITING"):
        return OTHER_MODE_TEAM
    return state


def pet_regions(regions: dict[str, Region]) -> dict[str, Region]:
    """返回一份副本，其中大厅按钮换成保卫宠物页面上的位置。"""
    result = dict(regions)
    for name in OVERRIDDEN_REGIONS:
        result[name] = regions[_PREFIX + name]
    return result


def build_lobby_detector(regions: dict[str, Region]):
    """保卫宠物大厅的快照识别器：同一套判据，换取材与区域。"""
    from wechat_helper.lobby_detector import TeamLobbyDetector, _Signal

    return TeamLobbyDetector.build(
        regions=pet_regions(regions),
        signals=(
            _Signal("邀请占位", "保卫宠物/队长空大厅_宠物币2800.png", "组队邀请入口"),
            _Signal("队友卡片", "保卫宠物/待匹配_队友已进来.png", "队友区域", left_edge_only=True),
            _Signal("请离按钮", "保卫宠物/待匹配_队友已进来.png", "请离按钮"),
        ),
    )


#: 队员等待页底部按钮的**文字行**。宽到装得下四个字——「准备」是「取消准备」的子串，
#: 框窄了两张脸分不开。
_PET_BUTTON_TEXT = Region(0.400, 0.916, 0.280, 0.030)
_PET_BUTTON_CLICK = Region(0.370, 0.915, 0.330, 0.062)


def build_member_detector():
    """保卫宠物的「准备」按钮。**只有「准备」这一张脸有取材**：别的样子一律认不出，
    认不出就不点。"""
    from wechat_helper.member_detector import MemberWaitingDetector
    from wechat_helper.policy.member_policy import ReadyButton

    return MemberWaitingDetector(
        button_region=_PET_BUTTON_TEXT,
        click_region=_PET_BUTTON_CLICK,
        sources={ReadyButton.READY: "保卫宠物/队员待准备_宠物币0.png"},
    )


# ------------------------------------------------------------------ 宠物币

#: 大厅那行「今日还可获得宠物币：X/上限」（参考尺度下的像素框）。左边的 X 是**今天
#: 已经拿到的**。整行居中，位数一变就左右挪，所以框得宽、靠斜杠定位。
_COIN_STRIP = (100, 194, 520, 224)
#: 两个字形算「同一个字」的相关分。实测五张大厅图两两比对（0/2/3/4/6/8，含绿字对
#: 白字）：同字最低 0.770，异字最高 0.691，取中间。二值轮廓分不开（同字 0.627 对异字
#: 0.671），所以按亮度灰度比。
_SAME_GLYPH = 0.73
#: 相邻字形的最大间隙（像素）。
_GLYPH_GAP = 7


def _glyphs(frame: Image.Image):
    left, top, right, bottom = _COIN_STRIP
    # 只看亮度不看颜色：左边那个数没打满时是绿的，打满后什么颜色没有截图。
    light = np.asarray(frame.convert("RGB").crop(_COIN_STRIP)).max(axis=2)
    mask = (light > 170).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    found = []
    for index in range(1, count):
        x, y, width, height, _area = stats[index]
        if not (11 <= height <= 23 and 3 <= width <= 18):
            continue
        window = slice(y, y + height), slice(x, x + width)
        shape = (labels[window] == index).astype(np.float32)
        block = light[window].astype(np.float32)
        peak = max(float(np.percentile(block, 95)), 71.0)
        shade = np.clip((block - 70.0) / (peak - 70.0), 0.0, 1.0).astype(np.float32)
        box = (x + left, y + top, x + left + width, y + top + height)
        found.append((box, shape, shade))
    return sorted(found, key=lambda item: item[0][0])


def _is_slash(shape: np.ndarray) -> bool:
    rows = [np.flatnonzero(row) for row in shape]
    if any(len(columns) == 0 for columns in rows) or shape.shape[1] < 4:
        return False
    if max(len(columns) for columns in rows) > shape.shape[1] * 0.65:
        return False
    centres = np.array([columns.mean() for columns in rows])
    if centres.std() == 0:
        return False
    return bool(np.corrcoef(np.arange(len(centres)), centres)[0, 1] < -0.95)


def _run(glyphs, start: int, step: int):
    """从斜杠往一侧数紧挨着的字形。"""
    chain = []
    previous = glyphs[start][0]
    index = start + step
    while 0 <= index < len(glyphs):
        box = glyphs[index][0]
        gap = box[0] - previous[2] if step > 0 else previous[0] - box[2]
        if gap > _GLYPH_GAP:
            break
        chain.append(glyphs[index])
        previous = box
        index += step
    return chain if step > 0 else chain[::-1]


def _coin_parts(frame: Image.Image):
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    glyphs = _glyphs(frame)
    for index in range(len(glyphs) - 1, -1, -1):
        if not _is_slash(glyphs[index][1]):
            continue
        limit = _run(glyphs, index, 1)
        earned = _run(glyphs, index, -1)
        # 上限是几万（30000、36000……）。
        if 4 <= len(limit) <= 6 and earned:
            return earned, limit
    return None


def coin_glyph_boxes(frame: Image.Image):
    """``(斜杠左边紧挨着的字形框, 上限的字形框)``；找不到这一行返回 ``None``。"""
    parts = _coin_parts(frame)
    if parts is None:
        return None
    return tuple([item[0] for item in side] for side in parts)


def _same(first: np.ndarray, second: np.ndarray) -> bool:
    if abs(first.shape[1] - second.shape[1]) > 2:
        return False
    a, b = (cv2.resize(s, (12, 18), interpolation=cv2.INTER_LINEAR) for s in (first, second))
    # 留一像素余地吸收亚像素偏移。
    padded = cv2.copyMakeBorder(b, 1, 1, 1, 1, cv2.BORDER_REPLICATE)
    return float(cv2.matchTemplate(padded, a, cv2.TM_CCOEFF_NORMED).max()) >= _SAME_GLYPH


def read_coins_full(frame: Image.Image) -> bool | None:
    """今日宠物币打满了没有；读不出返回 ``None``。

    **不认数字，只比两边长得一不一样**：已得与上限是同一套字体、画在同一行上，
    打满就是逐字相同——于是不需要任何字模，也不怕上限随难度变。
    """
    parts = _coin_parts(frame)
    if parts is None:
        return None
    earned, limit = parts
    if len(earned) < len(limit):
        return False
    return all(_same(a[2], b[2]) for a, b in zip(earned[-len(limit):], limit))


# ------------------------------------------------------------------ 帮打上限

#: 结算页那行「今日已帮打N次，无法获得非首通奖励」里**固定的后半句**（N 会变，不取）。
#: 只有一张取材（N=71，使用者 2026-12-18），没有留出集。
_HELPER_CAP_TEXT = "保卫宠物/帮打上限文字.png"
#: 那行字在结算页中部偏下；搜索带取宽一些，行位随奖励区有无略有上下。
_HELPER_CAP_BAND = (0.58, 0.84)
#: 正例换五种窗口尺寸缩放后 0.996~1.000，其余 21 张宠物页面最高 0.49——门槛取空隙偏中。
HELPER_CAP_THRESHOLD = 0.75
def helper_cap_template() -> np.ndarray:
    """读模板。**不做模块级缓存**：素材清单在同一进程里连采两次，缓存会让第二次
    读不到这个文件、清单里就没有它（打包出来的 exe 缺文件）。它只有一小张，
    而且只在宠物结算页那几帧读。"""
    data = np.fromfile(str(_SHOTS / _HELPER_CAP_TEXT), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def helper_cap_score(frame: Image.Image) -> float:
    """结算页上「无法获得非首通奖励」那句的最高匹配分（帧要在参考尺度上）。"""
    width, height = frame.size
    top, bottom = (int(height * ratio) for ratio in _HELPER_CAP_BAND)
    band = np.array(frame.convert("L"))[top:bottom, :width]
    template = helper_cap_template()
    if band.shape[0] < template.shape[0] or band.shape[1] < template.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(band, template, cv2.TM_CCOEFF_NORMED).max())


def read_helper_cap(frame: Image.Image) -> bool:
    """结算页是不是写着「今日已帮打N次，无法获得非首通奖励」。

    它说的是队员帮打的每日次数用完了，再打也拿不到宠物币——**只在宠物结算页上调用**。
    认不出就是 False（照旧继续打）：误判成 True 只会当天少打几局宠物。"""
    return helper_cap_score(frame) >= HELPER_CAP_THRESHOLD
