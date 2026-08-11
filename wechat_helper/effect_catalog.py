# -*- coding: utf-8 -*-
"""装备特效公共库：游戏里有哪些特效能被认出来。

**权威是素材本身**（`装备特效/` 下的 PNG），不另建清单文件——与英雄名来自
`英雄/` 下的模板图、技能名来自 `技能/提取卡片/` 是同一条。拿素材当权威等于
让「能识别的」和「能配置的」自动一致。

只回答「有没有模板」，**不回答「配了能不能用」之外的任何事**——目标达成与否是
`policy/reforge_policy.goal_met` 的活。

`ui/` **不许自己扫这个目录**（有扫源码的测试守着）：界面另扫一遍的话，哪天改了
取名规则就会出现「程序认得出、界面列不出」这种对不上的状态。
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from wechat_helper.policy.reforge_policy import COUNT_TARGETS

#: 特效名字模板目录（仓库根下的 `装备特效/`）。文件名去掉 `.png` 就是特效名。
#: 与 `friend_catalog.DEFAULT_FRIEND_ROOT`、`game_catalog.DEFAULT_HERO_ASSET_ROOT`
#: 同一种写法——`wechat_helper/paths.py` 没有名为 `asset_root` 的函数，公共库
#: 一律直接拼 `Path(__file__).resolve().parents[1]`，这里跟着现有代码走。
DEFAULT_EFFECT_ROOT = Path(__file__).resolve().parents[1] / "装备特效"

EFFECT_OK = "可用"
EFFECT_NO_TEMPLATE = "缺模板"

#: 这两个目标数的是粉色徽章的条数，与名字模板无关，永远不算缺模板。**只取
#: `reforge_policy.COUNT_TARGETS` 的 key 集合，不在这里另写一份**——那份才是
#: 权威（它同时记着每个目标要求的最低条数，这里只需要「要不要模板」），两处
#: 各写一份的话，`reforge_policy` 日后加第三个数条数目标，这里不会同步感知，
#: 会把新目标误判成缺模板、报一个不存在的问题给使用者。
_COUNT_TARGETS = frozenset(COUNT_TARGETS)


def available_effects(root: Path | None = None) -> tuple[str, ...]:
    """`装备特效/` 下有哪些特效模板，按名字排序。

    **目录不存在时返回空而不是报错**：素材没铺开时程序必须还能起来，
    与「难度层清单读不到就退化为手工输入」同一条。
    """
    directory = Path(root) if root is not None else DEFAULT_EFFECT_ROOT
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.stem for path in directory.glob("*.png")))


def classify_effect(name: str, *, root: Path | None = None) -> str:
    """这个特效名有没有模板。"""
    if name in _COUNT_TARGETS:
        return EFFECT_OK
    return EFFECT_OK if name in available_effects(root) else EFFECT_NO_TEMPLATE


def effects_without_templates(
    names: Sequence[str], *, root: Path | None = None
) -> tuple[str, ...]:
    """这几个目标里，哪些配了却没有模板——**它们永远达不成且不报错**。

    与缺卡片模板的技能、缺字模的难度层同类：`--check`、运行日志、配置界面
    三处都要点名。

    **只扫一次目录**（`skill_catalog.entries_without_templates` 同一路数），
    不对每个名字各调一次 `classify_effect`——那样会为列表里的每一项都重新
    `glob` 一遍目录，条目越多重复扫描越多。
    """
    known = set(available_effects(root)) | _COUNT_TARGETS
    return tuple(name for name in names if name not in known)
