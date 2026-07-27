from dataclasses import dataclass
from pathlib import Path
import re
from typing import Iterable


@dataclass(frozen=True)
class SkillPriority:
    rank: int
    skill_name: str
    hero_name: str


@dataclass(frozen=True)
class SkillChoice:
    skill_name: str
    hero_name: str
    card_index: int


@dataclass(frozen=True)
class SkillDecision:
    action: str
    card_index: int | None
    refresh_used: bool


# 技能优先级行的宽松解析正则（序号/技能名/英雄名三个捕获分组）。
# 与 wechat_helper/config.py 中 _STRICT_PRIORITY_LINE_PATTERN 的捕获分组
# 语义必须保持一致：本正则用于实际解析（不匹配的行静默跳过），对方用于
# 启动前主动校验非法格式（不匹配则报错）。两者一旦分歧会出现“校验通过
# 但解析结果不一致”的隐患，一致性由
# tests/test_config.py::PriorityRegexCrossConsistencyTests 交叉校验，
# 修改本正则时必须同步跑该测试。
_PRIORITY_LINE_PATTERN = re.compile(r"^(\d+)\s+(.+?)_(.+?)\s*$")


def load_skill_priorities(path: str | Path) -> list[SkillPriority]:
    priorities: list[SkillPriority] = []
    pattern = _PRIORITY_LINE_PATTERN
    for raw_line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        match = pattern.match(line)
        if not match:
            continue
        priorities.append(
            SkillPriority(
                rank=int(match.group(1)),
                skill_name=match.group(2),
                hero_name=match.group(3),
            )
        )
    return sorted(priorities, key=lambda item: item.rank)


def choose_skill(
    cards: Iterable[SkillChoice],
    priorities: Iterable[SkillPriority],
    refresh_used: bool,
) -> SkillDecision:
    card_list = list(cards)
    priority_map = {
        (item.skill_name, item.hero_name): item.rank
        for item in priorities
    }
    ranked_cards = [
        (priority_map[(card.skill_name, card.hero_name)], card.card_index)
        for card in card_list
        if (card.skill_name, card.hero_name) in priority_map
    ]
    if ranked_cards:
        _, card_index = min(ranked_cards)
        return SkillDecision("select", card_index, refresh_used)
    if not refresh_used:
        return SkillDecision("refresh", None, True)
    return SkillDecision("select", 0, True)
