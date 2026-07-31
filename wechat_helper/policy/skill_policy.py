from dataclasses import dataclass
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


#: 一条技能优先级的格式：`技能名_英雄名`。
#:
#: **这是全项目唯一的一份**。技能表原先存在 TXT 里，于是有两份正则——这里一份
#: 负责解析（不匹配的行静默跳过），`config.py` 一份负责启动校验（不匹配就报错），
#: 还得靠一条交叉测试盯着两者不许分歧。搬进 JSON 数组之后，「哪些行是注释、
#: 哪些是条目」这个问题根本不存在了，两份正则合成一份，那条交叉测试也随之退休。
SKILL_ENTRY_PATTERN = re.compile(r"^([^_\s]+)_([^_\s]+)$")


def parse_skill_priorities(entries: Iterable[object]) -> tuple[SkillPriority, ...]:
    """按**数组里的先后顺序**解析技能优先级：越靠前越优先。

    格式不对、有重复条目时抛 :class:`ValueError`，消息是中文且带下标——调用方
    （`config.py`）再补上「合作模式 → 队长 → 技能优先级」这样的位置前缀。
    这里刻意**不 import config**：策略层不依赖配置层，是本项目一以贯之的分层。

    为什么不再容忍格式错误。TXT 时代必须容忍——那个文件里混着注释头、表头、
    空行，解析器只能「认不出就跳过」。而数组里的每一项都只可能是条目，跳过一条
    格式写错的等于让它悄悄失效，那正是这次搬家要消灭的东西。
    """
    priorities: list[SkillPriority] = []
    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(entries, start=1):
        if not isinstance(item, str):
            raise ValueError(f"第 {index} 条不是字符串：{item!r}")
        match = SKILL_ENTRY_PATTERN.match(item.strip())
        if match is None:
            raise ValueError(
                f"第 {index} 条格式不对：{item!r}，应为「技能名_英雄名」"
            )
        key = (match.group(1), match.group(2))
        if key in seen:
            # 重复条目只有第一条起作用，后面那条永远轮不到。既然它不可能是
            # 有意为之，就当场报错，而不是留一个「配了但不生效」的坑。
            raise ValueError(f"第 {index} 条重复了：{item!r}")
        seen.add(key)
        priorities.append(
            SkillPriority(
                # rank 取序号而非写在名字里的数字：它是「第几条」。
                rank=len(priorities) + 1,
                skill_name=key[0],
                hero_name=key[1],
            )
        )
    return tuple(priorities)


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
