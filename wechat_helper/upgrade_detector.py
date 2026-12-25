# -*- coding: utf-8 -*-
"""强化选卡识别：认出弹窗里三张卡片各是哪个技能。

**卡片位置不代表技能身份**（见 CLAUDE.md「强化选卡」规则）：同一技能会随机
出现在左/中/右任意位置，因此本模块只负责「第 N 张卡是什么技能」，选哪一张
完全由 `policy.skill_policy.choose_skill` 按该角色的「技能优先级」决定。

**只比对卡片顶部的标题条，不比整张卡**：三张卡的边框、米色卡身完全相同，
同一英雄的不同技能连卡面美术图都一样（例如暴风的剧毒旋风与风起云涌），整卡
比对时这些共同结构会主导得分——实测全部候选挤在 0.68~0.75，正确答案连前六都
进不去。改成只比标题文字后，得分升至 0.970~1.000。

**比对必须容许平移**：标题是细文字，几个像素的垂直偏移就会摧毁归一化互相关。
因此把标题模板放进一个略高的搜索条里滑动取最高分，而不是两张同尺寸图直接比。

**认不出的格子直接略过，认得出的照常交出**，绝不硬凑：返回占位结果会让策略层
对着幻觉做决策，而"一张认不出就整体作废"则会在模板缺失时永久卡死——那不是
等下一帧能好转的情况。`card_index` 始终是真实位置，因此少交一张不会让点击错位。

**认错比认不出更危险**，所以除了绝对阈值还要求最高分明显领先次高分
（见 :data:`DEFAULT_MIN_MARGIN`）：认不出会走兜底选左侧第一张，认错则会拿着
错误的技能名去查优先级，选出一张本不该选的卡。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.policy.skill_policy import SkillChoice
from wechat_helper.vision import Region

#: 技能卡模板目录，按英雄分子目录存放。
DEFAULT_CARD_ROOT = Path(__file__).resolve().parent.parent / "技能" / "提取卡片"

#: **额外的识别样本**，同一个技能可以有很多张。文件名 `技能名_英雄名_任意后缀.png`。
#:
#: 与 `DEFAULT_CARD_ROOT` 分开是因为那个目录同时是**「游戏里有哪些技能」的权威**
#: （`game_catalog` 靠它列出技能供界面勾选，见 CLAUDE.md「公共库不另建清单文件」）。
#: 往那里塞同一技能的第二张图，界面上就会多出一个并不存在的技能。
#:
#: 为什么需要多张：识别要求最高分**领先次高分 0.10**，用来挡住名字相近的技能
#: （「冰核变大」曾以 0.764 匹配上「冰核增幅」）。技能一多，这个间隔就塌了——
#: 实测 78 张实机卡里有 22 张认不出，全都是「正确答案赢了但领先不够」，例如
#: 冰核变大 0.959 对 冰核爆炸 0.861，只差 0.098。同一技能的多张模板**互不竞争**，
#: 因此补样本只抬高正确答案那一侧的分数，不会同时抬高对手。
#:
#: 留一法实测（每次把待测截图自己的样本全部剔掉）：认不出 22 → 5，**认错仍为 0**。
DEFAULT_VARIANT_ROOT = Path(__file__).resolve().parent.parent / "技能" / "提取卡片变体"

#: 三张卡片区域的配置名，顺序即 `card_index` 0/1/2（左/中/右）。
CARD_REGION_NAMES = ("强化卡片_左", "强化卡片_中", "强化卡片_右")

#: 标题条在卡片内的纵向范围（比例）：避开顶部圆角与下方美术图。
TITLE_TOP, TITLE_BOTTOM = 0.04, 0.14
#: 标题条左右各内缩的比例，去掉边框上的装饰菱形。
TITLE_SIDE_INSET = 0.12
#: 识别时的搜索条高度（卡片高度的比例），比标题条高，用于容许垂直偏移。
SEARCH_BOTTOM = 0.20

#: 识别阈值。低于此分视为「这一格不是已知技能卡」。实测正确匹配 0.970~1.000。
DEFAULT_MATCH_THRESHOLD = 0.75

#: 最高分必须领先次高分的最小差距，否则视为认不出。
#:
#: 光有绝对阈值挡不住「标题相近的技能」。实机截图里「冰核变大」当时没有模板，
#: 却以 0.764 匹配上了「冰核增幅」——前两字相同、卡面背景一致，绝对分已经
#: 过线（阈值 0.75），但只比次高的 0.720 高 0.044。而真正匹配上的卡，实测
#: 领先次高分都在 0.156 以上，两者之间有干净的间隔。
#:
#: 认错比认不出危险得多：认不出会走兜底（选左侧第一张），认错则会拿着错误的
#: 技能名去查优先级，选出一张本不该选的卡。
DEFAULT_MIN_MARGIN = 0.10

#: 高到这个分就**不再要求领先幅度**。
#:
#: 领先幅度挡的是「库里根本没有这张卡，却和某个名字相近的技能有点像」。可库里技能
#: 一多，**近亲就成了常态**：金光剑↔紫云剑、闪电强化↔闪电分化、圣泉延伸↔圣泉强化
#: ——标题字数相同、共用汉字、卡面美术图还一样。实测这四张自比 1.000 却只领先
#: 0.063~0.095，全被拦下，等于「补了图也用不了」，而那正是这道闸本来要防的静默失效。
#:
#: **原先取 0.98，2026-08-28 按三天实机留档降到 0.92。** 旧依据是「没有模板的卡拿不到
#: 0.98」，两个数支撑它：当时唯一一次真·误配（「冰核变大」→「冰核增幅」）只有
#: **0.764**，而真匹配「自比 1.000、跨卡位留出 0.994」。**两头都被实机数据推翻了**：
#:
#: - **假匹配能到 0.899**（「冰箭穿透」→「冰箭增加」，库里确实没有冰箭穿透），
#:   远不止 0.764；
#: - **真匹配在实机上只有 0.891~0.978**，不是 0.994——那个数来自条件好得多的留出
#:   测试。最刺眼的一张是 `剑气强化_剑仙` **0.978，差 0.002 没够上 0.98**。
#:
#: 于是 `cache/待处理/技能卡认不出/` 三天 162 个「认不出」里，**65 个（40%）是库里
#: 有模板、也认对了、只因近亲压住领先幅度而被拦下的**（剑气强化×17、冰核爆炸×16、
#: 巨剑术×10……）。这与「双倍奖励按钮 0.7997 过不了 0.80」是同一类错误：
#: **门槛贴着已知正例的最低分定，而那个最低分本来就会随新样本往下走**。
#:
#: 0.92 取在两簇之间那道空隙（假匹配封顶 0.899 ↔ 被误杀的真匹配 0.948）的中点。
#:
#: **底部两簇是重叠的，别以为这下安全了**：真匹配最低 0.891（肥胖河豚）比假匹配最高
#: 0.899 还低。0.92 救不回它——那张模板本身偏弱，该重新取材，不该靠继续放宽门槛去凑。
#: 这道破例只解决顶部那一簇（近亲互相压领先幅度），底部仍然靠「宁可认不出，不要认错」。
#:
#: 绝对阈值与领先幅度都保留，这只是多一条并列出口。
#: 两侧各有一条实机测试钉着（`tests/test_upgrade_high_confidence.py`）：0.978 那张必须
#: 认出来，0.899 那张必须仍然认不出——**往下调之前先过负例那一关**。
DEFAULT_HIGH_CONFIDENCE = 0.92

#: 选卡面板弹出时整张卡会有几个百分点的缩放，原尺度模板只能对到 0.88~0.90。
#: 原尺度认不出时再按这些倍率缩放搜索条比一遍（`_match_scaled`）。
SCALE_FACTORS = (0.90, 0.94, 0.98, 1.02, 1.06, 1.10)
#: 缩放兜底的门槛。留出数据：稳定面板与整批近失共 141 张真值全部 ≥0.935／领先 ≥0.029，
#: 而没有模板的新技能被大片底色模板打到 0.901／领先 0.007。
SCALED_MIN_SCORE = 0.93
SCALED_MIN_MARGIN = 0.025


@dataclass(frozen=True)
class _CardTemplate:
    skill_name: str
    hero_name: str
    image: np.ndarray


def _to_gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def _title_strip(gray: np.ndarray) -> np.ndarray:
    """从整张卡片中取出标题条——技能之间真正有区别的部分。"""
    height, width = gray.shape
    inset = int(width * TITLE_SIDE_INSET)
    return gray[int(height * TITLE_TOP) : int(height * TITLE_BOTTOM), inset : width - inset]


class UpgradeCardDetector:
    """识别强化弹窗中三张卡片各自的技能。"""

    def __init__(
        self,
        *,
        templates: tuple[_CardTemplate, ...],
        regions: dict[str, Region],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_margin: float = DEFAULT_MIN_MARGIN,
        high_confidence: float = DEFAULT_HIGH_CONFIDENCE,
    ) -> None:
        if not templates:
            raise ValueError("没有可用的技能卡模板")
        missing = [name for name in CARD_REGION_NAMES if name not in regions]
        if missing:
            raise ValueError(f"区域配置缺少：{'、'.join(missing)}")
        self._templates = templates
        self._regions = dict(regions)
        self._threshold = threshold
        self._min_margin = min_margin
        self._high_confidence = high_confidence

    @classmethod
    def build(
        cls,
        card_root: str | Path = DEFAULT_CARD_ROOT,
        *,
        variant_root: str | Path | None = DEFAULT_VARIANT_ROOT,
        regions: dict[str, Region] | None = None,
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        min_margin: float = DEFAULT_MIN_MARGIN,
    ) -> "UpgradeCardDetector":
        """加载全部技能卡模板。

        文件名格式 `技能名_英雄名.png`，与「技能优先级」里的条目一致，
        因此识别结果可以直接拿去查优先级，不需要中间映射。
        """
        from wechat_helper.config import load_regions_config

        root = Path(card_root)
        if not root.exists():
            raise ValueError(f"技能卡模板目录不存在：{root}")

        templates: list[_CardTemplate] = []
        roots = [root]
        variants = Path(variant_root) if variant_root else None
        if variants is not None and variants.exists():
            roots.append(variants)
        for hero_dir in sorted(
            p for one in roots for p in one.iterdir() if p.is_dir()
        ):
            for path in sorted(hero_dir.glob("*.png")):
                stem = path.stem
                if "_" not in stem:
                    continue
                # 变体文件名带一段来源后缀（`技能名_英雄名_213231_398`），把它去掉。
                # 权威目录里的名字只有两段，切不掉也不会出错。
                parts = stem.split("_")
                skill_name, hero_name = parts[0], parts[1] if len(parts) > 1 else ""
                if len(parts) == 2:
                    skill_name, hero_name = stem.rsplit("_", 1)
                with Image.open(path) as source:
                    card = np.asarray(source.convert("RGB"))
                templates.append(
                    _CardTemplate(
                        skill_name=skill_name,
                        hero_name=hero_name,
                        image=_title_strip(_to_gray(card)),
                    )
                )
        return cls(
            templates=tuple(templates),
            regions=regions if regions is not None else load_regions_config(),
            threshold=threshold,
            min_margin=min_margin,
        )

    def detect(self, frame: Image.Image) -> list[SkillChoice]:
        """识别三张卡片，**只交出认得出的那些**，`card_index` 仍是真实位置。

        原实现是「任一张认不出就返回空列表」，理由是缺一张就可能把本该选的
        高优先级技能漏掉，转而选了次优的那张。这个担心成立，但代价被低估了：
        认不出的常见原因是**模板库里没有这个技能**，而这是永久的——"等下一帧
        重试"永远等不到好结果。实机日志里连续三次弹出强化面板都毫无反应，
        就是这么来的。漏选一张次优技能，和整局再也不强化，不是一个量级。

        三张全认不出时返回空列表。调用方据此走兜底（选左侧第一张）——那一步
        只需要位置，不需要知道卡片是什么技能。
        """
        rgb = np.asarray(frame.convert("RGB"))
        cards: list[SkillChoice] = []
        for index, region_name in enumerate(CARD_REGION_NAMES):
            hit = self._match(rgb, self._regions[region_name])
            if hit is None:
                continue  # 这一格认不出，其余格照常识别
            skill_name, hero_name = hit
            cards.append(
                SkillChoice(skill_name=skill_name, hero_name=hero_name, card_index=index)
            )
        return cards

    def _match(self, rgb: np.ndarray, region: Region) -> tuple[str, str] | None:
        """返回该格的技能，认不出（分数不够或领先幅度不够）时返回 ``None``。"""
        height, width = rgb.shape[:2]
        left, top, right, bottom = region.to_pixels(width, height)
        if left < 0 or top < 0 or right > width or bottom > height or right <= left or bottom <= top:
            return None
        # 搜索条比标题条高，让标题模板可以在其中上下滑动，吸收几像素的偏移。
        search = _to_gray(rgb[top : top + int((bottom - top) * SEARCH_BOTTOM), left:right])

        best, best_score, runner_up = self._scan(search)
        if best is None or best_score < self._threshold:
            return None
        if best_score - runner_up < self._min_margin and best_score < self._high_confidence:
            # 领先幅度不足，说明画面上这张卡与库里两个技能都只是"有点像"，
            # 多半是个还没入库的新技能。宁可认不出，也不要认错。
            #
            # **接近满分是例外**：库里技能一多，近亲（金光剑↔紫云剑之类）的领先幅度
            # 天然就小，实测只有 0.063~0.095，而它们是逐像素吻合的真匹配。没有模板的
            # 卡拿不到 0.98——那次真·误配只有 0.764。详见 `DEFAULT_HIGH_CONFIDENCE`。
            return self._match_scaled(search)
        return best

    def _scan(self, search: np.ndarray) -> tuple[tuple[str, str] | None, float, float]:
        """搜索条与全部模板比一遍：返回（最高分技能，最高分，不同技能的次高分）。"""
        best: tuple[str, str] | None = None
        best_score = 0.0
        # 记录**不同技能**中的次高分。同一技能的多个模板不算竞争对手，否则
        # 将来给同一技能补第二张模板，反而会把它自己的领先幅度压没。
        runner_up = 0.0
        for template in self._templates:
            if (
                template.image.shape[0] > search.shape[0]
                or template.image.shape[1] > search.shape[1]
            ):
                continue
            score = float(
                cv2.matchTemplate(search, template.image, cv2.TM_CCOEFF_NORMED).max()
            )
            candidate = (template.skill_name, template.hero_name)
            if score > best_score:
                if best is not None and best != candidate:
                    runner_up = best_score
                best, best_score = candidate, score
            elif best != candidate and score > runner_up:
                runner_up = score

        return best, best_score, runner_up

    def _match_scaled(self, search: np.ndarray) -> tuple[str, str] | None:
        """原尺度认不出时的兜底：把搜索条缩放几档再比（吸收选卡面板弹出时的整体缩放）。

        **只在原尺度认不出时才走**，原尺度认得出的结果一字不变。门槛比原尺度严：
        分数要 ≥ `SCALED_MIN_SCORE`、领先次高分 ≥ `SCALED_MIN_MARGIN`。库里没有的新技能
        也会被「身形渐长」这类大片底色的模板打到 0.90（领先只有 0.007），所以不能
        沿用原尺度的 0.75 门槛。
        """
        best_hit: tuple[str, str] | None = None
        best_score = 0.0
        for factor in SCALE_FACTORS:
            scaled = cv2.resize(
                search, None, fx=factor, fy=factor,
                interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_LINEAR,
            )
            hit, score, runner_up = self._scan(scaled)
            if (
                hit is not None
                and score >= SCALED_MIN_SCORE
                and score - runner_up >= SCALED_MIN_MARGIN
                and score > best_score
            ):
                best_hit, best_score = hit, score
        return best_hit
