# -*- coding: utf-8 -*-
"""技能目录：哪些技能真的可能被选中，以及优先级 TXT 的读写。

**这个模块存在的理由和 `difficulty_catalog` 一样：堵一个静默失效。**

强化面板认卡靠 `技能/提取卡片/{英雄}/{技能名}_{英雄名}.png` 这些卡片模板。
`UpgradeCardDetector._match` 对库里没有的技能返回 `None`，而且刻意设了「领先幅度」
门槛——防止拿一个标题相近的技能名去查优先级、选出本不该选的那张卡。

于是**优先级 TXT 里配了一个没有卡片模板的技能，那一条永远轮不到**。程序照跑、日志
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
import os
import re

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
    """
    known = set(scan_card_templates(card_root))
    return tuple(entry for entry in entries if entry not in known)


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
    return tuple(sorted(set(scan_card_templates(card_root)) - set(entries)))


def read_priority_entries(path: str | Path) -> tuple[str, ...]:
    """读优先级 TXT 里的条目，**顺序即优先级**。

    跳过空行、`#` 注释、以及不含下划线的说明文字；行首序号只当标签剥掉。文件不存在时
    返回空元组——界面据此显示「这个文件不存在」，比抛异常好。
    """
    file_path = Path(path)
    try:
        raw = file_path.read_text(encoding="utf-8-sig")
    except OSError:
        return ()

    entries: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENTRY_PATTERN.match(line)
        if match is None:
            continue  # 整行说明文字（标题、括号注释等）
        entries.append(f"{match.group(1)}_{match.group(2)}")
    return tuple(entries)


def write_priority_entries(path: str | Path, entries: tuple[str, ...] | list[str]) -> None:
    """把新的顺序写回优先级 TXT，**注释头原样保留**。

    保留注释的理由与用户设置里的「说明」数组一样：那段注释就是这份文件的使用说明
    （格式、怎么调整、三张都不匹配时怎么办），别处没有副本，界面重写时丢掉它等于删文档。

    做法是「保留所有非条目行的原文与相对位置，条目行整体换成新顺序」：注释头留在前面，
    条目跟在后面。先写 `.tmp` 再 `os.replace`——写坏一半的优先级文件会让下一局选卡全乱。
    """
    file_path = Path(path)
    try:
        original = file_path.read_text(encoding="utf-8-sig")
    except OSError:
        original = ""

    kept: list[str] = []
    for line in original.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or _ENTRY_PATTERN.match(stripped) is None:
            kept.append(line)

    # 非条目行**连空行一起原样留下**，不做任何规整。曾经在这里「去掉尾部空行再补一个」，
    # 结果注释头后面原本的两个空行被压成一个——虽然只是空白，但那意味着「打开界面碰一下
    # 顺序」就会把文件重新排版一遍，git diff 里多出一处与改动无关的噪音。既然声称注释头
    # 原样保留，就该逐字节原样。
    #
    # 空行不会随写入次数累积：它们只来自原文的非条目行，条目行一律被排除后重新拼接。
    body = "\n".join(kept + list(entries)) + "\n"
    tmp_path = file_path.with_name(file_path.name + ".tmp")
    tmp_path.write_text(body, encoding="utf-8")
    os.replace(tmp_path, file_path)
