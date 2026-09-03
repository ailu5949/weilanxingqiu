# -*- coding: utf-8 -*-
"""技能目录：哪些技能真的可能被选中。

**这个模块存在的理由和 `difficulty_catalog` 一样：堵一个静默失效。**

强化面板认卡靠 `技能/提取卡片/{英雄}/{技能名}_{英雄名}.png` 这些卡片模板。
`UpgradeCardDetector._match` 对库里没有的技能返回 `None`，而且刻意设了「领先幅度」
门槛——防止拿一个标题相近的技能名去查优先级、选出本不该选的那张卡。

于是**优先级表里配了一个没有卡片模板的技能，那一条永远轮不到**。程序照跑、日志
安静，只是那张卡每次都被判成「认不出」。`upgrade_detector` 的模块说明本来就写着
「认不出的常见原因是模板库里没有这个技能，而这是永久的」；本模块把这句话变成一个
可以查、可以在界面上看见的东西。

实测量级不小：出厂的两份优先级各 25 条，其中 14 条没有模板（含 `哪吒` 的全部 8 条，
它连模板目录都没有）。

**权威是卡片模板目录本身，不另建清单。** 与难度层不同：层名是游戏事实、除了字模没有
别的来源，所以那边需要一份手工维护的 JSON；技能这边「有模板才可能被选中」，模板目录
既是权威又自维护，另建清单只会多一处会漂移的东西。
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
import logging
import re

# 纯逻辑模块，没有任何依赖；这里只借它一件事——「条目字符串上的必抢标记怎么摘」，
# 而那个规则的权威只能有一份（`skill_policy.MUST_HAVE_MARK`）。
from wechat_helper.policy.skill_policy import split_skill_entry

logger = logging.getLogger(__name__)

#: 卡片模板目录。与 `upgrade_detector.DEFAULT_CARD_ROOT` 指同一处；这里独立算一次
#: 而不是 import 它，是为了让配置界面不必为了列技能而加载 OpenCV。
DEFAULT_CARD_ROOT = Path(__file__).resolve().parents[1] / "技能" / "提取卡片"

#: 条目行的格式：`技能名_英雄名`，行首序号可选（旧格式残留，只当标签）。
#: 与 `config.py:_STRICT_PRIORITY_LINE_PATTERN` 同义；`read_priority_entries` 与
#: `skill_policy.load_skill_priorities` 读出同一批条目，有测试交叉守着。
_ENTRY_PATTERN = re.compile(r"^(?:\d+\s+)?([^_\s]+)_([^_\s]+)$")


class SkillStatus(Enum):
    """某个技能条目在界面上的状态。"""

    #: 有卡片模板——真的可能被认出并选中。
    SELECTABLE = "可选"
    #: 没有卡片模板——配了也永远选不上，且不报错。
    NO_TEMPLATE = "缺卡片模板"


def scan_card_templates(card_root: str | Path = DEFAULT_CARD_ROOT) -> tuple[str, ...]:
    """目录里全部卡片模板的 `技能_英雄` 键，按名称排序。

    排序是为了界面稳定：目录遍历顺序不保证一致，不排的话两次打开界面列表次序可能不同。

    目录不存在时返回空元组并记一条 WARNING，**不抛异常**——它只是界面的参考数据，
    真正因为缺模板而无法工作的是 `UpgradeCardDetector.build`，该在那里报错。
    """
    root = Path(card_root)
    if not root.exists():
        logger.warning("技能卡片模板目录不存在：%s", root)
        return ()
    keys = {
        path.stem
        for path in root.rglob("*.png")
        if _ENTRY_PATTERN.match(path.stem)
    }
    return tuple(sorted(keys))


def skills_by_hero(
    card_root: str | Path = DEFAULT_CARD_ROOT,
) -> dict[str, tuple[str, ...]]:
    """`{英雄名: (技能_英雄, ...)}`，供界面左栏按英雄分组显示。

    英雄名取自**文件名的后半截**而不是所在子目录：文件名是 `upgrade_detector` 实际
    解析的东西（它 `rsplit("_", 1)`），以目录为准会在两者不一致时给出与实机不同的分组。
    """
    grouped: dict[str, list[str]] = {}
    for key in scan_card_templates(card_root):
        _skill, hero = key.rsplit("_", 1)
        grouped.setdefault(hero, []).append(key)
    return {hero: tuple(keys) for hero, keys in sorted(grouped.items())}


def card_template_path(
    key: str, *, card_root: str | Path = DEFAULT_CARD_ROOT
) -> Path | None:
    """这个技能条目的卡片模板图路径；没有模板时返回 ``None``。

    放在这里而不是界面里，是因为**「卡片模板在哪」是这个模块的知识**——它已经在用
    同一套规则回答「有没有模板」了。界面另拼一次路径，哪天取名规则一改就会出现
    「程序认得出、界面显示不出图」这种对不上的状态（`ui/` 不许自己扫素材目录）。

    返回路径而不是图片：本模块不依赖 Qt，也不该依赖。
    """
    match = _ENTRY_PATTERN.match(key)
    if match is None:
        return None
    _skill, hero = match.groups()
    path = Path(card_root) / hero / f"{key}.png"
    return path if path.is_file() else None


def classify_skill(
    key: str, *, card_root: str | Path = DEFAULT_CARD_ROOT
) -> SkillStatus:
    """这个技能条目到底能不能被选中。"""
    if key in scan_card_templates(card_root):
        return SkillStatus.SELECTABLE
    return SkillStatus.NO_TEMPLATE


def entries_without_templates(
    entries: tuple[str, ...] | list[str], *, card_root: str | Path = DEFAULT_CARD_ROOT
) -> tuple[str, ...]:
    """配置里那些没有卡片模板、因而永远选不上的条目，保持配置里的顺序。

    保持顺序是为了能对着 TXT 逐行核对；供 `--check` 报警告与界面标注用。

    **条目上的必抢标记先摘掉**：模板文件名里没有那个 `★`，不摘的话打了标的条目
    每一条都会被报成「缺卡片模板」——一个确信的错答，而使用者会照着去补一张
    本来就有的图。返回的也是**裸键**，与传进来的写法无关。
    """
    known = set(scan_card_templates(card_root))
    return tuple(
        key for key in (split_skill_entry(entry)[0] for entry in entries) if key not in known
    )


def templates_not_configured(
    entries: tuple[str, ...] | list[str], *, card_root: str | Path = DEFAULT_CARD_ROOT
) -> tuple[str, ...]:
    """有卡片模板、但没写进优先级表的技能，按名称排序。

    与 :func:`entries_without_templates` 互补，两边合起来才说得清「表里这些能不能用、
    库里那些用没用上」。

    **这一类不是错误，是使用者的选择**，所以只提示、不告警。但值得说出来：它们不需要
    任何新素材，把名字加进表里就能用；而出厂配置里整个「河掌柜」都属于这一类——它的卡
    认得出，却永远不会被主动选中，因为优先级表里一条都没有。
    """
    配了 = {split_skill_entry(entry)[0] for entry in entries}
    return tuple(sorted(set(scan_card_templates(card_root)) - 配了))
