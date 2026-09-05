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

#: 冠军必须比**别的英雄**里的最高分领先这么多，否则报「认不出」。
#:
#: **认错比认不出危险得多**，而这里一度是本仓库唯一没有这道闸的匹配器——星级
#: 识别（0.60 + 领先 0.10）、技能卡识别（领先 0.10）、难度层字模都有。后果实测于
#: 2026-09-06 01:07：`暴风 0.50 / 安妮 0.47`、`哪吒 0.46 / 剑仙 0.44` 这种
#: 几乎是抛硬币的判定照样被当成确定答案，而错答直接进配对——程序以为「两个海王
#: 1星」拖到一起，游戏不认、什么都没发生，棋盘因此不变，连着十几帧之后僵局成立，
#: 破例合掉了使用者明确保护的暴风。使用者看到的是「一直拿天使去跟海王合」，
#: 而日志写着「合 海王1星」：两句都没错，错的是中间那个身份。
#:
#: **0.04 的依据是两簇之间的空隙，不是贴着谁定的**：
#:
#:     已知判错：0.005（河掌柜→安妮，73 格语料里唯一的错答）
#:     疑似判错：0.029、0.032（上面格 8、格 5）
#:     ────────────── 空隙 0.032 ~ 0.055 ──────────────
#:     已知判对：0.055（`暴风一列要认得住Tests` 的格 5，使用者亲自标注过）
#:
#: 取中点 0.04。73 格语料上：0 → 判对 67 判错 1；0.04 → 判对 66 判错 **0**；
#: 再往上 0.08 → 65/0、0.12 → 60/0（断崖）。
#:
#: **两簇是重叠的，这道闸救不了全部。** 格 9 那次（哪吒 0.58 / 剑仙 0.51，
#: 领先 0.064，而联合判定说它是天使）比已知正例的 0.055 还高——**没有任何门槛
#: 能把它和那个正确答案分开**。与技能卡模板那次一字不差：
#: **模板偏弱要重新取材，不能靠继续调门槛去凑**。天使只有朝左三张、没有 4 星，
#: 海王目录下只有「圣诞老人」皮肤没有原版，这两处是真正该补的。
#:
#: **次高分只能在别的英雄里取。** 一个英雄有 1~4 星、朝左朝右、还可能有皮肤，
#: 次高分往往是它自己的另一张模板；拿它当竞争对手的话，模板越全的英雄越容易被
#: 判成「认不出」——正好把事情反过来。
DEFAULT_MIN_MARGIN = 0.04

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


#: 普通天使与幻天使的名字。幻天使是**同星级的万能牌**（能和任意同星级英雄合成），
#: 所以必须与普通天使分开——但它们是同一个角色模型、只换了配色，灰度模板分不开。
ANGEL = "天使"
WILDCARD_ANGEL = "幻天使"

#: 头发那一段在**命中框**里的纵向比例。取 0.20~0.55 是搜出来的：
#: 再往上是光环与背景，再往下是身体与翅膀，两者在两个角色上都一样。
_HAIR_TOP, _HAIR_BOTTOM = 0.20, 0.55
#: 洋红色相区间（OpenCV 的 H 是 0~179）。幻天使的头发是粉的，普通天使是金的。
_HAIR_HUE_LOW, _HAIR_HUE_HIGH = 160, 180
_HAIR_MIN_SAT, _HAIR_MIN_VALUE = 50, 80
#: 判定门槛。10 格实机标注实测：幻天使最低 0.295、天使最高 0.021，
#: **取两簇之间的中点**——与「双倍奖励按钮门槛按空隙取中」同一条，
#: 贴着已知正例的最低分定必然迟早被穿。
_WILDCARD_PINK_RATIO = 0.16


class HeroDetector:
    """在已占用的棋盘格子上识别英雄身份与星级。"""

    def __init__(
        self,
        *,
        templates: tuple[_Template, ...],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_margin: float = DEFAULT_MIN_MARGIN,
        padding: float = SEARCH_PADDING,
    ) -> None:
        if not templates:
            raise ValueError("没有可用的英雄模板")
        self._templates = templates
        self._threshold = threshold
        self._min_margin = min_margin
        self._padding = padding

    @classmethod
    def build(
        cls,
        hero_root: str | Path = DEFAULT_HERO_ROOT,
        **options,
    ) -> "HeroDetector":
        """加载 `英雄/<英雄名>/[<皮肤>/]<英雄名>_<星级>星_<朝向>.png` 全部模板。

        命名不合规的文件会被跳过——这类文件在 `assets.catalog` 中同样不会被
        索引（河掌柜素材曾因写成「向左」而被静默忽略），因此此处也不做兼容，
        保持「命名即契约」。

        **皮肤是英雄目录下可选的一层子目录，全部一起加载。** 判定本来就是
        「取该英雄全部模板的最高分」（见模块说明），多一套皮肤只是多几张候选，
        穿哪套都认得出。不做「配置指定皮肤、只比那一套」是因为失效方式不对称：
        配错了不是「认不出」，而是**认成另一个人**（别的英雄的模板可能刚好越过
        `DEFAULT_MATCH_THRESHOLD`），然后整局按错误身份合成，日志上看不出来。
        实测多一倍模板只多花 28 ms／帧（41→82 张，54→82 ms），而截图间隔是
        800~1600 ms。真要收窄，把不用的皮肤目录挪走即可——**素材在不在就是唯一
        权威**，与「公共库不另建清单」是同一条。

        **一级子目录名仍然只能是英雄名**（`game_catalog.heroes()` 的权威），
        所以层级只能是「英雄在前、皮肤在后」：反过来的话「圣诞老人」会被当成
        一个英雄列进配置界面。
        """
        root = Path(hero_root)
        templates: list[_Template] = []
        for hero_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            if hero_dir.name in _NON_HERO_DIRS:
                continue
            # `rglob` 而不是 `glob`：皮肤各占一层子目录。`棋盘+英雄/` 已在上面
            # 整个跳过，不会被递归带进来。
            for path in sorted(hero_dir.rglob("*.png")):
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
        rgb = np.array(frame.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        return self._identify_gray(gray, slot, rgb)

    def identify_board(
        self, frame: Image.Image, board: BoardSnapshot, *, mirrored: bool = False
    ) -> tuple[HeroIdentity | None, ...]:
        """按 `BoardSnapshot` 逐格识别，只处理标为 `OCCUPIED` 的格子。

        `mirrored=True` 读右侧（当队员时自己的棋盘）。**必须与传给
        `BoardDetector.detect` 的那个值一致**，否则会拿一侧的格子状态去指导
        另一侧的识别。
        """
        rgb = np.array(frame.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        return tuple(
            self._identify_gray(gray, slot_region_for(index, mirrored=mirrored), rgb)
            if state is SlotState.OCCUPIED
            else None
            for index, state in enumerate(board.slots)
        )

    def _identify_gray(
        self, gray: np.ndarray, slot: Region, rgb: np.ndarray | None = None
    ) -> HeroIdentity | None:
        window = self._search_window(gray, slot)
        best: HeroIdentity | None = None
        最高分: dict[str, float] = {}
        命中框: tuple[int, int, int, int] | None = None
        for template in self._templates:
            if (
                template.image.shape[0] > window.shape[0]
                or template.image.shape[1] > window.shape[1]
            ):
                continue
            结果 = cv2.matchTemplate(window, template.image, cv2.TM_CCOEFF_NORMED)
            _低, score, _低位, 位 = cv2.minMaxLoc(结果)
            最高分[template.hero] = max(最高分.get(template.hero, -1.0), float(score))
            if best is None or score > best.score:
                best = HeroIdentity(hero=template.hero, score=float(score))
                命中框 = (位[0], 位[1], template.image.shape[1], template.image.shape[0])
        if best is None or best.score < self._threshold:
            return None
        # 领先幅度：次高分只在**别的英雄**里取，见 `DEFAULT_MIN_MARGIN`。
        次高 = max((v for h, v in 最高分.items() if h != best.hero), default=0.0)
        if best.score - 次高 < self._min_margin:
            return None
        if best.hero == ANGEL and rgb is not None and 命中框 is not None:
            if self._looks_like_wildcard(rgb, slot, 命中框):
                return HeroIdentity(hero=WILDCARD_ANGEL, score=best.score)
        return best

    def _looks_like_wildcard(
        self, rgb: np.ndarray, slot: Region, 命中框: tuple[int, int, int, int]
    ) -> bool:
        """这一格是幻天使吗——**只看头发那一段的洋红色占比**。

        `命中框` 是灰度匹配在搜索窗里命中的位置（相对搜索窗左上角）。**必须
        先对齐再量**：第一版直接量固定的格子矩形，六种量法全部重叠，最刺眼的是
        一个普通天使拿到全场最高的粉色占比 0.164，而幻天使只有 0.070~0.096。
        成因不是颜色不管用，是精灵在格子里的位置会浮动（星级不同大小不同，
        4 星还会往上溢出到上一格），同一个「上 45%」在不同格子里切到的部位
        完全不同。对齐之后：幻天使最低 0.295、天使最高 0.021，间隔 +0.274。

        与难度行那次一字不差：**先按形态量出本帧的实际位置，再去读**。
        """
        height, width = rgb.shape[:2]
        left, top, right, bottom = slot.to_pixels(width, height)
        pad_x = int((right - left) * self._padding)
        pad_y = int((bottom - top) * self._padding)
        窗左, 窗上 = max(0, left - pad_x), max(0, top - pad_y)
        x, y, w, h = 命中框
        y0 = 窗上 + y + int(h * _HAIR_TOP)
        y1 = 窗上 + y + int(h * _HAIR_BOTTOM)
        x0, x1 = 窗左 + x, 窗左 + x + w
        块 = rgb[max(0, y0) : min(height, y1), max(0, x0) : min(width, x1)]
        if 块.size == 0:
            return False
        hsv = cv2.cvtColor(块, cv2.COLOR_RGB2HSV)
        色相, 饱和, 亮度 = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        洋红 = (
            (色相 >= _HAIR_HUE_LOW)
            & (色相 <= _HAIR_HUE_HIGH)
            & (饱和 > _HAIR_MIN_SAT)
            & (亮度 > _HAIR_MIN_VALUE)
        )
        return float(洋红.mean()) >= _WILDCARD_PINK_RATIO

    def _search_window(self, gray: np.ndarray, slot: Region) -> np.ndarray:
        height, width = gray.shape
        left, top, right, bottom = slot.to_pixels(width, height)
        pad_x = int((right - left) * self._padding)
        pad_y = int((bottom - top) * self._padding)
        return gray[
            max(0, top - pad_y) : min(height, bottom + pad_y),
            max(0, left - pad_x) : min(width, right + pad_x),
        ]
