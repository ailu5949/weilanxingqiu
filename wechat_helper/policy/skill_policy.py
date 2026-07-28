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
_PRIORITY_LINE_PATTERN = re.compile(r"^(?:(\d+)\s+)?([^_\s]+)_([^_\s]+)$")

#: 说明性文字里才会出现的标点。技能名与英雄名中不含这些字符，因此可以据此
#: 把表头、注释与真正的条目区分开。
_COMMENT_PUNCTUATION = re.compile(r"[：:（）()]")


def load_skill_priorities(path: str | Path) -> list[SkillPriority]:
    """按**行的先后顺序**读取技能优先级：越靠前越优先。

    行首的序号是可选的，**只作为阅读时的标签，不参与排序**。这样调整优先级
    就是把某一行上下移动，不必重编后面所有序号——原先按序号排序且要求唯一，
    25 条里往前挪一条就得全表重编，实际用起来很难受。

    序号允许重复、允许缺失、允许不连续。启动校验会在「有序号但顺序与行序
    不一致」时报错，避免有人改了数字却以为生效（见 `config.py`）。
    """
    priorities: list[SkillPriority] = []
    pattern = _PRIORITY_LINE_PATTERN
    for raw_line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or _COMMENT_PUNCTUATION.search(line):
            # 空行、# 注释，以及带冒号/括号的说明文字都不是条目。序号变成可选
            # 之后，表头「技能选择优先级（技能名称_英雄名称）：」也会匹配到
            # 条目格式（它同样含下划线），必须显式排除。
            continue
        match = pattern.match(line)
        if not match:
            continue
        priorities.append(
            SkillPriority(
                # rank 取行序而非行首数字：它是「第几条」，不是「写了几」。
                rank=len(priorities) + 1,
                skill_name=match.group(2),
                hero_name=match.group(3),
            )
        )
    return priorities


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
