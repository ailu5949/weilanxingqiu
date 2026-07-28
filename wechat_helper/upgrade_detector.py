# -*- coding: utf-8 -*-
"""强化选卡识别：认出弹窗里三张卡片各是哪个技能。

**卡片位置不代表技能身份**（见 CLAUDE.md「强化选卡」规则）：同一技能会随机
出现在左/中/右任意位置，因此本模块只负责「第 N 张卡是什么技能」，选哪一张
完全由 `policy.skill_policy.choose_skill` 按 `技能/技能选择优先级.txt` 决定。

**只比对卡片顶部的标题条，不比整张卡**：三张卡的边框、米色卡身完全相同，
同一英雄的不同技能连卡面美术图都一样（例如暴风的剧毒旋风与风起云涌），整卡
比对时这些共同结构会主导得分——实测全部候选挤在 0.68~0.75，正确答案连前六都
进不去。改成只比标题文字后，得分升至 0.970~1.000。

**比对必须容许平移**：标题是细文字，几个像素的垂直偏移就会摧毁归一化互相关。
因此把标题模板放进一个略高的搜索条里滑动取最高分，而不是两张同尺寸图直接比。

**认不出就返回空列表**，不硬凑三张卡：识别不到时若返回占位结果，策略层会
对着幻觉做决策；返回空则调用方能明确知道「这一帧没有可用信息」。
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
    ) -> None:
        if not templates:
            raise ValueError("没有可用的技能卡模板")
        missing = [name for name in CARD_REGION_NAMES if name not in regions]
        if missing:
            raise ValueError(f"区域配置缺少：{'、'.join(missing)}")
        self._templates = templates
        self._regions = dict(regions)
        self._threshold = threshold

    @classmethod
    def build(
        cls,
        card_root: str | Path = DEFAULT_CARD_ROOT,
        *,
        regions: dict[str, Region] | None = None,
        threshold: float = DEFAULT_MATCH_THRESHOLD,
    ) -> "UpgradeCardDetector":
        """加载全部技能卡模板。

        文件名格式 `技能名_英雄名.png`，与 `技能/技能选择优先级.txt` 的键一致，
        因此识别结果可以直接拿去查优先级，不需要中间映射。
        """
        from wechat_helper.config import load_regions_config

        root = Path(card_root)
        if not root.exists():
            raise ValueError(f"技能卡模板目录不存在：{root}")

        templates: list[_CardTemplate] = []
        for hero_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            for path in sorted(hero_dir.glob("*.png")):
                stem = path.stem
                if "_" not in stem:
                    continue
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
        )

    def detect(self, frame: Image.Image) -> list[SkillChoice]:
        """识别三张卡片；任一张认不出就返回空列表。

        之所以「一张认不出就整体作废」而不是返回部分结果：强化选卡只在三张
        都识别成功时才有完整信息，缺一张就可能把本该选的高优先级技能漏掉，
        转而选了次优的那张。宁可这一帧不决策，等下一帧重试。
        """
        rgb = np.asarray(frame.convert("RGB"))
        cards: list[SkillChoice] = []
        for index, region_name in enumerate(CARD_REGION_NAMES):
            hit = self._match(rgb, self._regions[region_name])
            if hit is None:
                return []
            skill_name, hero_name = hit
            cards.append(
                SkillChoice(skill_name=skill_name, hero_name=hero_name, card_index=index)
            )
        return cards

    def _match(self, rgb: np.ndarray, region: Region) -> tuple[str, str] | None:
        height, width = rgb.shape[:2]
        left, top, right, bottom = region.to_pixels(width, height)
        if left < 0 or top < 0 or right > width or bottom > height or right <= left or bottom <= top:
            return None
        # 搜索条比标题条高，让标题模板可以在其中上下滑动，吸收几像素的偏移。
        search = _to_gray(rgb[top : top + int((bottom - top) * SEARCH_BOTTOM), left:right])

        best: tuple[str, str] | None = None
        best_score = 0.0
        for template in self._templates:
            if (
                template.image.shape[0] > search.shape[0]
                or template.image.shape[1] > search.shape[1]
            ):
                continue
            score = float(
                cv2.matchTemplate(search, template.image, cv2.TM_CCOEFF_NORMED).max()
            )
            if score > best_score:
                best, best_score = (template.skill_name, template.hero_name), score
        return best if best_score >= self._threshold else None
