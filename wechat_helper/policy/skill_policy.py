from dataclasses import dataclass
import re
from typing import Iterable


@dataclass(frozen=True)
class SkillPriority:
    rank: int
    skill_name: str
    hero_name: str
    #: 必抢：本局三张卡里没有它时，值得花掉那唯一一次刷新去找它。
    #: 默认 False，所以现有的位置参数构造（测试里到处都是）原样可用。
    must_have: bool = False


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
    #: 刷新是**为什么**刷的，进日志用。两种原因要采取的行动完全不同：
    #: 「必抢技能没出现」是照设计走（但它每局一次，配了个没有卡片模板的必抢技能
    #: 就会每局白烧一次），「三张都不在表里」多半是优先级表配得太窄或缺模板。
    #: 共用一句话会把排查引偏——与 `pause_orphan_state` 和 `pause_unknown_state`
    #: 必须分开说是同一条。`select` 时恒为空串。
    reason: str = ""


#: 必抢标记：写在条目**最前面**的一个 `★`。
#:
#: 存在条目自己身上而不是另开一个 `必抢技能` 数组，是因为**标记必须跟着条目走**：
#: 在界面上把一条拖走、删掉、换个角色，另一份不跟着改就会留下「标了一个已经不在
#: 表里的技能」，而它的表现是每局白烧一次刷新、日志安静。两份清单同步不上的坑
#: 这个项目已经踩过（`config.MERGE_PRIORITY_LEGACY_KEY` 那次），不必再踩一遍。
MUST_HAVE_MARK = "★"

#: 一条技能优先级的格式：`技能名_英雄名`，前面可以带一个 `★` 表示必抢。
#:
#: **这是全项目唯一的一份**。技能表原先存在 TXT 里，于是有两份正则——这里一份
#: 负责解析（不匹配的行静默跳过），`config.py` 一份负责启动校验（不匹配就报错），
#: 还得靠一条交叉测试盯着两者不许分歧。搬进 JSON 数组之后，「哪些行是注释、
#: 哪些是条目」这个问题根本不存在了，两份正则合成一份，那条交叉测试也随之退休。
#:
#: 名字里**排除 `★`**，于是「千刃★横飞_暴风」当场报错而不是被当成一个谁也认不出
#: 的技能名——放行的话它配了不生效且不报错，正是这个项目一路在消灭的那种失效。
SKILL_ENTRY_PATTERN = re.compile(
    rf"^(?P<mark>{MUST_HAVE_MARK}?)"
    rf"(?P<skill>[^_\s{MUST_HAVE_MARK}]+)_(?P<hero>[^_\s{MUST_HAVE_MARK}]+)$"
)


def split_skill_entry(entry: str) -> tuple[str, bool]:
    """`★千刃横飞_暴风` → `("千刃横飞_暴风", True)`。

    只摘标记，**不校验格式**——格式的唯一权威是 :func:`parse_skill_priorities`。
    给两类调用方用：`skill_catalog` 要拿裸键去比模板文件名，配置界面要把「顺序」
    和「哪几条打了标」分开存。
    """
    text = entry.strip()
    if text.startswith(MUST_HAVE_MARK):
        return text[len(MUST_HAVE_MARK) :], True
    return text, False


def format_skill_entry(key: str, must_have: bool) -> str:
    """:func:`split_skill_entry` 的逆运算，落盘时用。"""
    return f"{MUST_HAVE_MARK}{key}" if must_have else key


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
                f"第 {index} 条格式不对：{item!r}，"
                f"应为「技能名_英雄名」（前面可加一个 {MUST_HAVE_MARK} 表示必抢）"
            )
        key = (match.group("skill"), match.group("hero"))
        # **去重看技能身份，与标没标无关**：`甲_乙` 与 `★甲_乙` 同时写着的话，
        # 照样只有第一条起作用，后一条永远轮不到。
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
                must_have=bool(match.group("mark")),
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
    """在三张卡里按优先级选一张；都不在表里时刷新一次，刷新过就选认得出的第一张。

    `cards` **允许少于三张**：识别层认不出某一格时会把它略过（缺失的格子不会
    出现在列表里），此时就在认得出的那些里面选。缺卡确实可能漏掉一个更优的
    技能，但比"这一帧不决策"强得多——认不出的常见原因是模板库里没有这个技能，
    那是永久的，重试多少帧都一样。传入空列表时走兜底，选左侧第一张（`card_index`
    为 0）：那一步只需要位置，不需要知道卡片是什么技能。

    `can_refresh=False` 用于**满星额外技能面板**——它和常规强化面板长得几乎
    一样，但没有刷新按钮。此时无匹配直接选认得出的第一张，绝不产生刷新决策：点在
    一个不存在的按钮上什么都不会发生，流程会原地卡住。注意它与 `refresh_used`
    含义不同（一个是"没有这个按钮"，一个是"本局已经用掉了"），因此不会占用
    本局的刷新机会。

    **打了必抢标记（`must_have`）的技能压过普通顺序**，而且「本局还没出现过它」
    本身就值得花掉那次刷新——这是标记的全部意义。没有它的话，只要三张里蹦出来
    一个排名第 20 的，刷新机会就再也用不掉了，而排第 1 的那个这一局根本没机会
    出现。一条标记都没配时这套逻辑完全不介入，决策与从前逐字相同。
    """
    card_list = list(cards)
    priorities = tuple(priorities)
    priority_map = {
        (item.skill_name, item.hero_name): item
        for item in priorities
    }
    ranked_cards = [
        (priority_map[(card.skill_name, card.hero_name)], card.card_index)
        for card in card_list
        if (card.skill_name, card.hero_name) in priority_map
    ]
    must_have_cards = [
        (item.rank, card_index) for item, card_index in ranked_cards if item.must_have
    ]
    if must_have_cards:
        # 多个标记同时出现时靠表里的先后分胜负（使用者拍板「多个都行」）。
        _, card_index = min(must_have_cards)
        return SkillDecision("select", card_index, refresh_used)
    # 一张都没认出来时不刷新：刷新是"这三张我都不想要"才该用的手段，而这里
    # 是**不知道**它们是什么。换一批同样读不出的卡毫无意义，白白花掉本局唯一
    # 一次刷新机会。这道闸对必抢那一支同样成立。
    #
    # 反过来，**认得出的卡里没有打标的就算刷**，哪怕三张里只认出两张：剩下那张
    # 有可能正是它，但认不出的卡本来就选不了（这里只能按位置产出动作，没有办法
    # 知道第三张是什么），所以「认不出」在这里只能等同于「不是它」。
    刷得起 = bool(card_list) and can_refresh and not refresh_used
    # **这一支必须排在下面那次「按顺序选」之前**，否则表里随便命中一张就把机会锁死了
    # ——那正是这个功能要修的东西。
    if 刷得起 and (必抢 := [item for item in priorities if item.must_have]):
        名字 = "、".join(f"{item.skill_name}_{item.hero_name}" for item in 必抢)
        return SkillDecision("refresh", None, True, f"必抢技能（{名字}）没出现")
    if ranked_cards:
        best, card_index = min(ranked_cards, key=lambda pair: pair[0].rank)
        # 本面板还能刷、而认得出的里面最好的也排在表的后半段：刷一次几乎不亏
        # （面板上每张都有自己的刷新次数），而这三张里没有一张是想要的。
        # 认不出的那张也是这个理由——选不了它，只能等同于「不是它」。
        priority_list = list(priorities)
        位置 = 1 + sum(1 for item in priority_list if item.rank < best.rank)
        if 刷得起 and (位置 - 1) * 2 >= len(priority_list):
            return SkillDecision(
                "refresh", None, True,
                f"认得出的最好一张排第 {位置}/{len(priority_list)} 条，在表的后半段",
            )
        return SkillDecision("select", card_index, refresh_used)
    # 认得出至少一张、只是都不在优先级表里，才谈得上刷新。
    if 刷得起:
        return SkillDecision("refresh", None, True, "三张卡都不在优先级表里")
    # 兜底选**认得出的**第一张（使用者 2026-12-25）：左一可能正是认不出的那张，
    # 而认得出的至少知道是什么。一张都认不出才点左一。这里回填的 refresh_used 必须是传进来的原值——满星面板
    # 压根没有刷新按钮，不能因为走了兜底就把本局那次刷新机会记成已用掉。
    fallback = min((card.card_index for card in card_list), default=0)
    return SkillDecision("select", fallback, refresh_used)
