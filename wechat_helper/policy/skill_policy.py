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


def load_skill_priorities(path: str | Path) -> list[SkillPriority]:
    priorities: list[SkillPriority] = []
    pattern = re.compile(r"^(\d+)\s+(.+?)_(.+?)\s*$")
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
