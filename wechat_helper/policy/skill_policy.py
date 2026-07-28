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
    *,
    can_refresh: bool = True,
) -> SkillDecision:
    """在三张卡里按优先级选一张；都不在表里时刷新一次，刷新过就选左侧第一张。

    `cards` **允许少于三张**：识别层认不出某一格时会把它略过（缺失的格子不会
    出现在列表里），此时就在认得出的那些里面选。缺卡确实可能漏掉一个更优的
    技能，但比"这一帧不决策"强得多——认不出的常见原因是模板库里没有这个技能，
    那是永久的，重试多少帧都一样。传入空列表时走兜底，选左侧第一张（`card_index`
    为 0）：那一步只需要位置，不需要知道卡片是什么技能。

    `can_refresh=False` 用于**满星额外技能面板**——它和常规强化面板长得几乎
    一样，但没有刷新按钮。此时无匹配直接选左侧第一张，绝不产生刷新决策：点在
    一个不存在的按钮上什么都不会发生，流程会原地卡住。注意它与 `refresh_used`
    含义不同（一个是"没有这个按钮"，一个是"本局已经用掉了"），因此不会占用
    本局的刷新机会。
    """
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
    # 一张都没认出来时不刷新：刷新是"这三张我都不想要"才该用的手段，而这里
    # 是**不知道**它们是什么。换一批同样读不出的卡毫无意义，白白花掉本局唯一
    # 一次刷新机会。认得出至少一张、只是都不在优先级表里，才谈得上刷新。
    if card_list and can_refresh and not refresh_used:
        return SkillDecision("refresh", None, True)
    # 兜底选左侧第一张。这里回填的 refresh_used 必须是传进来的原值——满星面板
    # 压根没有刷新按钮，不能因为走了兜底就把本局那次刷新机会记成已用掉。
    return SkillDecision("select", 0, refresh_used)
