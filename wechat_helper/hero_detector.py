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
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

#: 单格英雄模板目录（每个英雄一个子目录），与 `assets.catalog` 使用同一份素材。
DEFAULT_HERO_ROOT = Path(__file__).resolve().parent.parent / "英雄"
#: `英雄/` 下不是英雄模板的子目录（棋盘参考图供测试与标定使用，不含单格模板）。
_NON_HERO_DIRS = frozenset({"棋盘+英雄"})

#: 搜索窗口相对格子四周各扩这一比例——模板可能比格子本身还大。
SEARCH_PADDING = 0.35
#: 识别阈值：低于此分视为认不出，返回 ``None`` 而不是勉强给一个英雄。
DEFAULT_MATCH_THRESHOLD = 0.45

#: **个别英雄单独定门槛**：精灵图偏「泛」、在别人身上也拿得到分的，按两簇之间的
#: 空隙单独抬高。与「只给会整体偏移的那一个锚点放宽搜索余量」是同一条——
#: 全局抬门槛会误伤本来就低分的英雄（暴风实测只有 0.478~0.511）。
#:
#: 死亡骑士（2026-10-06）：它是深蓝低对比的铠甲，灰度上与别家的「两个白发蓝水晶」
#: 很像。重新取材之后真格子上 **0.71~0.89**，而全部老截图上的假阳最高 **0.503**，
#: 中间空着 0.2——取 0.60，两边各留约 0.1。
#:
#: **不要把它当成「这张模板不够好」的补丁**：上一版模板假阳确实低，可它在真的
#: 2 星死亡骑士上只有 0.16~0.24（认不出自己人），使用者 2026-10-06 报的
#: 「两个 2 星死亡骑士不合成」正是它。门槛按空隙取才是这件事的正解。
#: 雷神（2026-10-08）：金发橙衣的精灵，灰度上与别家的浅色头发有相似之处。已知雷神格上
#: **0.65~1.00**，而别的英雄格上雷神的灰度分最高 **0.67**（旧语料 138 张战斗帧里 4 处），
#: 与真值重叠——灰度门槛取 0.62（补了左侧朝右模板后，金发的天使在 205748 那帧上拿到 0.60）只是第一道，**真正挡假阳性的是颜色闸**
#: （`looks_like_leishen`）。
HERO_MATCH_THRESHOLDS = {"死亡骑士": 0.60, "雷神": 0.62}

LEISHEN = "雷神"

#: 换了配色的皮肤：颜色闸（`looks_like_leishen` 等）是按原版配色定的，新皮肤过不了它。
#: 2026-12-16 雷神新皮肤是白发冰蓝（没有金橙与紫），整格颜色与死亡骑士、白发天使等
#: 重叠（冰蓝像素占比 0.115~0.213，别的英雄最高 0.243），**颜色分不开**，所以这些皮肤
#: 的模板不过颜色闸、改用高分门槛：真格子 0.73~1.00（不含取材格），全语料 24304 个
#: 格子里没有取材的假阳最高 0.57，门槛取 `SKIN_MIN_SCORE`。
COLOR_GATE_EXEMPT_SKINS = {"雷神": ("新皮肤",)}
SKIN_MIN_SCORE = 0.68


def _skin_of(hero: str, parent) -> str:
    """英雄目录下的第一层子目录名就是皮肤名（再往下的子目录只是同一皮肤的多份取材）。"""
    parts = parent.parts
    if hero not in parts:
        return ""
    index = len(parts) - 1 - parts[::-1].index(hero)
    return parts[index + 1] if index + 1 < len(parts) else ""



def looks_like_leishen(rgb: np.ndarray, slot: Region) -> bool:
    """这一格里有没有雷神那套颜色：金发橙衣（金橙）加紫色水晶锤（紫／洋红）。

    **雷神的灰度模板会去抢别的英雄的格子**：它的 1 星模板在妲己格上拿到 0.57，与妲己
    自己的 0.57 打平，领先幅度为 0，那一格当场「认不出」（`test_three_new_heroes_board`
    三条红）。灰度对亮度线性变化免疫、也不认颜色，所以**候选资格要先过颜色**：没有
    金橙加紫的格子，雷神的模板根本不参与——既不会赢，也不会把别人的领先量压下去。

    阈值取在两簇之间：真雷神金橙 ≥0.08、紫 ≥0.02（21 个已知格），旧语料里灰度分
    0.60~0.67 的假阳性（熊皮肤、银发英雄、紫光下的强袭、宝箱闪光）不是金橙 ≤0.01
    就是紫 0.00。星级识别（`star_detector`）的联合判定用同一个函数。
    """
    height, width = rgb.shape[:2]
    left, top, right, bottom = slot.to_pixels(width, height)
    块 = rgb[max(0, top) : min(height, bottom), max(0, left) : min(width, right)]
    if 块.size == 0:
        return False
    hsv = cv2.cvtColor(块, cv2.COLOR_RGB2HSV)
    色相, 饱和, 亮度 = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    # 洛基屏障会占住格内约四分之一的像素；它不是英雄本身的配色。
    # 只从颜色占比的分母里扣掉鲜亮绿圈，原来的金橙、紫色门槛不变。
    # 11-04 格9：金橙 0.048 被旧门槛挡住，导致真雷神反被认成妲己。
    绿圈 = (色相 >= 35) & (色相 <= 95) & (饱和 > 90) & (亮度 > 120)
    有效像素 = int((~绿圈).sum())
    if 有效像素 == 0:
        return False
    金橙 = ((色相 >= 15) & (色相 <= 32) & (饱和 > 120) & (亮度 > 170)).sum() / 有效像素
    紫 = ((色相 >= 130) & (色相 <= 170) & (饱和 > 90) & (亮度 > 120)).sum() / 有效像素
    return bool(金橙 >= _LEISHEN_GOLD_MIN and 紫 >= _LEISHEN_PURPLE_MIN)
#: 雷神颜色闸的两条线，见 `looks_like_leishen`。真雷神最低 0.08／0.02。
_LEISHEN_GOLD_MIN = 0.05
_LEISHEN_PURPLE_MIN = 0.01

BAISHE = "白蛇"

#: 白蛇颜色闸：整格里红发红衣（正红、高饱和）像素的占比下限。2026-11-30 实测真白蛇格
#: 最低 0.085；误认的三格（飘着「+8道行」的空水面、旧语料两格）是 0.000~0.003。
_BAISHE_RED_MIN = 0.03


def looks_like_baishe(rgb: np.ndarray, slot: Region) -> bool:
    """这一格里有没有白蛇的红发。与雷神同一条理由：灰度模板不认颜色，会匹配到
    没有英雄的水面浮字和别人的格子上，所以候选资格要先过颜色。只量**格子本身**，
    不量搜索窗——搜索窗伸进下一格 16 像素，会把下面那只白蛇的头发算进来。
    """
    height, width = rgb.shape[:2]
    left, top, right, bottom = slot.to_pixels(width, height)
    块 = rgb[max(0, top) : min(height, bottom), max(0, left) : min(width, right)]
    if 块.size == 0:
        return False
    hsv = cv2.cvtColor(块, cv2.COLOR_RGB2HSV)
    色相, 饱和, 亮度 = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    正红 = ((色相 >= 172) | (色相 <= 6)) & (饱和 > 150) & (亮度 > 90)
    return bool(正红.mean() >= _BAISHE_RED_MIN)


QINGSHE = "青蛇"

#: 青蛇颜色闸：整格里青绿色（那两条蛇）像素的占比下限。2026-12-28 实机 9 帧两侧棋盘
#: 逐格量：真青蛇 0.031~0.054，其余占用格最高 0.013。
_QINGSHE_TEAL_MIN = 0.02


def looks_like_qingshe(rgb: np.ndarray, slot: Region) -> bool:
    """这一格里有没有青蛇那身青绿色。与雷神、白蛇同一条理由：灰度模板不认颜色。"""
    height, width = rgb.shape[:2]
    left, top, right, bottom = slot.to_pixels(width, height)
    块 = rgb[max(0, top) : min(height, bottom), max(0, left) : min(width, right)]
    if 块.size == 0:
        return False
    hsv = cv2.cvtColor(块, cv2.COLOR_RGB2HSV)
    色相, 饱和, 亮度 = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    青绿 = (色相 >= 60) & (色相 <= 92) & (饱和 > 70) & (亮度 > 150)
    return bool(青绿.mean() >= _QINGSHE_TEAL_MIN)


def color_excluded(rgb: np.ndarray, slot: Region) -> tuple[str, ...]:
    """颜色上不可能站在这一格的英雄；身份识别与星级联合判定共用这一份。"""
    return tuple(
        hero
        for hero, looks_like in (
            (LEISHEN, looks_like_leishen),
            (BAISHE, looks_like_baishe),
            (QINGSHE, looks_like_qingshe),
        )
        if not looks_like(rgb, slot)
    )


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

_TEMPLATE_NAME = re.compile(
    r"^(?P<hero>.+)_(?P<star>[1-4])星_(?P<facing>朝左|朝右)\.png$"
)


#: 两个朝向的名字。棋盘上两侧的英雄面对面，所以**左侧棋盘朝右、右侧棋盘朝左**
#: （`死亡骑士1星2星.png` 的左侧两格用现有的朝右模板认了出来，印证了这条）。
_FACINGS = ("朝左", "朝右")


def _mirror_missing_facings(
    facings: dict[tuple[str, int, "Path"], set[str]],
    loaded: dict[tuple[str, int, "Path", str], np.ndarray],
) -> list["_Template"]:
    """只有一个朝向的那几组，拿它水平镜像补上另一个朝向（使用者 2026-10-06 拍板）。

    由来：死亡骑士只有 1 星有「朝左」，而右侧棋盘的英雄恰恰朝左——2 星在那一侧
    **永远认不出来，也就永远不会被合成，而且不报错**。使用者报的是「两个 2 星
    死亡骑士为什么不自动合成」。天使、剑仙同样各缺一个朝向。

    **镜像是实测过才敢用的。** 一开始拿两张现成模板直接互比只有 0.17~0.36，看着
    像不成立；**那个比法不公平**——两张模板各自独立裁，框和尺寸都不同。放回真实
    画面里重测：干净帧左侧格8 裁的「2 星朝右」镜像之后比出问题那一帧右侧格9
    （已知 2 星死亡骑士）得 **0.577**（门槛 0.45），不镜像只有 0.426，而同一帧
    的反例（强袭）只有 0.213。

    **只补缺口，不无脑翻倍。** 真有那个朝向的取材就用真的——镜像终究是凑的，
    而模板翻倍会同时抬高误配概率；`英雄/` 里大多数英雄两个朝向本来就齐。
    补出来的模板**与真取材混在同一个池子里竞争**（识别本来就是取该英雄全部模板
    的最高分），所以真模板更像时自然胜出。
    """
    补: list[_Template] = []
    for (hero, star, parent), 有 in facings.items():
        缺 = [f for f in _FACINGS if f not in 有]
        if len(缺) != 1:
            continue
        源 = loaded[(hero, star, parent, 有.copy().pop())]
        补.append(_Template(
            hero=hero, star=star, image=cv2.flip(源, 1), mirrored=True,
            skin=_skin_of(hero, parent),
        ))
    return 补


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
    #: 这张是不是**镜像补出来的**（那个朝向没有真取材，见
    #: `_mirror_missing_facings`）。只进元数据，不参与识别——但「素材里到底有
    #: 哪几张」这类断言必须按它过滤，否则补出来的会被当成取材数进去。
    mirrored: bool = False
    #: 皮肤目录名（`英雄/<英雄>/<皮肤>/…`）；没穿皮肤的原版为空串。
    skin: str = ""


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
#: 判定门槛。2026-12-13 重定：此前 10 格标注（幻天使最低 0.295、天使最高 0.021）全是
#: 1~2 星；**3 星幻天使是三只并排，头发只占命中框的一小块**，实测 0.117（10-08 雷神那帧，
#: 当时被判成普通天使）与 0.14（12-13 那帧），旧门槛 0.16 把它们全放过去了。
#: 全语料 220 次天使命中里普通天使最高 0.064（人工看过的金发 3 星 0.0）、幻天使最低 0.117，
#: **取两簇之间的中点 0.09**——与「双倍奖励按钮门槛按空隙取中」同一条。
_WILDCARD_PINK_RATIO = 0.09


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
        #: (英雄, 星级, 目录) → 这一组实际有哪几个朝向；用来补缺口，见
        #: `_mirror_missing_facings`。
        facings: dict[tuple[str, int, Path], set[str]] = {}
        loaded: dict[tuple[str, int, Path, str], np.ndarray] = {}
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
                hero, star = match.group("hero"), int(match.group("star"))
                templates.append(
                    _Template(hero=hero, star=star, image=gray, skin=_skin_of(hero, path.parent))
                )
                # 同一个英雄同一星级、在同一个目录下（皮肤各占一层）有几个朝向
                facings.setdefault((hero, star, path.parent), set()).add(
                    match.group("facing")
                )
                loaded[(hero, star, path.parent, match.group("facing"))] = gray
        templates.extend(_mirror_missing_facings(facings, loaded))
        return cls(templates=tuple(templates), **options)

    def identify(self, frame: Image.Image, slot: Region) -> HeroIdentity | None:
        """识别单个格子里的英雄；认不出时返回 ``None``。"""
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.Resampling.LANCZOS)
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
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.Resampling.LANCZOS)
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
        """**先只用真取材判一轮，答不出来才带上镜像补的那些。**

        镜像是用来补缺口的（见 `_mirror_missing_facings`），不该去挤真取材之间的
        领先幅度。实测 2026-10-06：妲己那一格本来 0.529 稳稳第一，加进镜像之后
        「剑仙(镜)」拿到 0.496，把领先量压到 0.033、低于 `DEFAULT_MIN_MARGIN`
        （0.04），整格当场判成「认不出」——**一张为了补别人缺口而生成的模板，
        把一个本来认得好好的格子弄坏了**。

        分两轮之后：真取材判得出来的场合**与加镜像之前逐字相同**，而真取材里
        压根没有那个朝向的场合（死亡骑士 2/3 星在右侧棋盘）才轮到镜像兜底。
        """
        if not any(t.mirrored for t in self._templates):
            return self._match_against(gray, slot, self._templates, rgb)
        真 = tuple(t for t in self._templates if not t.mirrored)
        命中 = self._match_against(gray, slot, 真, rgb)
        if 命中 is not None:
            return 命中
        return self._match_against(gray, slot, self._templates, rgb)

    def _match_against(
        self,
        gray: np.ndarray,
        slot: Region,
        templates: tuple["_Template", ...],
        rgb: np.ndarray | None = None,
    ) -> HeroIdentity | None:
        window = self._search_window(gray, slot)
        # 雷神、白蛇的模板先过颜色关（见 `color_excluded`）；没传 rgb 时无从判断，照旧参与。
        排除 = color_excluded(rgb, slot) if rgb is not None else ()
        best: HeroIdentity | None = None
        最高分: dict[str, float] = {}
        命中框: tuple[int, int, int, int] | None = None
        for template in templates:
            if template.hero in 排除:
                # 换了配色的皮肤（见 `COLOR_GATE_EXEMPT_SKINS`）不过原版的颜色闸，
                # 但要用更高的分数才有资格参与。
                if template.skin not in COLOR_GATE_EXEMPT_SKINS.get(template.hero, ()):
                    continue
                要求 = SKIN_MIN_SCORE
            else:
                要求 = 0.0
            if (
                template.image.shape[0] > window.shape[0]
                or template.image.shape[1] > window.shape[1]
            ):
                continue
            结果 = cv2.matchTemplate(window, template.image, cv2.TM_CCOEFF_NORMED)
            _低, score, _低位, 位 = cv2.minMaxLoc(结果)
            if score < 要求:
                continue
            最高分[template.hero] = max(最高分.get(template.hero, -1.0), float(score))
            if best is None or score > best.score:
                best = HeroIdentity(hero=template.hero, score=float(score))
                命中框 = (位[0], 位[1], template.image.shape[1], template.image.shape[0])
        if best is None or best.score < self._hero_threshold(best.hero):
            return None
        # 领先幅度：次高分只在**别的英雄**里取，见 `DEFAULT_MIN_MARGIN`。
        #
        # **连自己那条门槛都够不着的候选不参与**（`HERO_MATCH_THRESHOLDS`）：
        # 它本来就不可能被选中，没有理由让它挡住别人。实测 2026-10-06：死亡骑士
        # 单独定了 0.60 的门槛，而它在一个暴风格上拿到 0.464——暴风 0.489 本来
        # 稳稳第一，领先量却被压到 0.025（门槛 0.04），那一格当场判成「认不出」。
        # 「认不出」对程序等于这一格不存在，`hero_count` 少一个、合成也少一个候选；
        # 而那条暴风测试的说明里早就写着这一带「换个动画帧就翻」。
        次高 = max(
            (
                v
                for h, v in 最高分.items()
                if h != best.hero and v >= HERO_MATCH_THRESHOLDS.get(h, 0.0)
            ),
            default=0.0,
        )
        if best.score - 次高 < self._min_margin:
            return None
        if best.hero == ANGEL and rgb is not None and 命中框 is not None:
            if self._looks_like_wildcard(rgb, slot, 命中框):
                return HeroIdentity(hero=WILDCARD_ANGEL, score=best.score)
        return best

    def _hero_threshold(self, hero: str) -> float:
        """这个英雄要多少分才算认出来。见 `HERO_MATCH_THRESHOLDS`。"""
        return max(self._threshold, HERO_MATCH_THRESHOLDS.get(hero, 0.0))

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
