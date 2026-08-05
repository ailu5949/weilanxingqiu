# -*- coding: utf-8 -*-
"""游戏资料公共库：游戏里**有些什么**。

这是一条边界，不是一层封装：

| | 内容 | 存在哪 | 进不进配置方案 |
|---|---|---|---|
| **公共库（本模块）** | 有哪些英雄、每个英雄有哪些技能、有哪些难度层 | 素材目录 + `config/难度层清单.json` | **不进**。大家都一样 |
| **个性化（方案）** | 技能强化顺序、僵局合成顺序、每个英雄的星级上限/最少保留/总星级上限/棋盘未满不合成、勾哪几层、各项运行偏好 | `config/用户设置.json` | 进。这才是「我的打法」 |

分清它们的实际后果：换一个方案不该改变「游戏里有几个英雄」，而游戏出了新英雄也
不该逼人挨个方案去补。两边混在一起时这两件事都会出错——每个方案带一份英雄名单
副本，游戏加英雄就得把所有方案翻一遍。

**公共库不另建清单文件，权威就是素材本身。** 英雄名来自 `英雄/` 下的模板图，技能名
来自 `技能/提取卡片/` 下的卡片图——这两处本来就必须有图才能识别，拿它们当权威等于
让「能识别的」和「能配置的」自动一致，不会有第三份名单偷偷漂移。难度层是例外：层名
是纯游戏事实、除了字模没有别的来源，所以那边确实需要一份手工维护的 JSON
（`难度层清单.json`），详见 `difficulty_catalog`。

本模块**不判断「配了能不能用」**——那是 `skill_catalog.classify_skill` 与
`difficulty_catalog.classify_layer` 的事（缺卡片模板、缺字模两类静默失效）。这里只
回答「游戏里有什么」。
"""
from __future__ import annotations

from pathlib import Path

from wechat_helper.assets.catalog import AssetCatalog
from wechat_helper.difficulty_catalog import (
    DifficultyCatalog,
    load_difficulty_catalog,
)
from wechat_helper.skill_catalog import skills_by_hero

#: 英雄模板目录。有模板图才认得出，因此它就是「游戏里有哪些英雄」的权威。
DEFAULT_HERO_ASSET_ROOT = Path(__file__).resolve().parents[1] / "英雄"


def heroes(*, asset_root: str | Path = DEFAULT_HERO_ASSET_ROOT) -> tuple[str, ...]:
    """有模板图的英雄名，按名称排序。

    排序是为了界面稳定：目录遍历顺序不保证一致，不排的话两次打开界面行序可能不同，
    而「昨天在第二行的英雄今天跑到第四行」会让人以为配置被谁改了。
    """
    catalog = AssetCatalog(Path(asset_root))
    return tuple(sorted({template.hero_name for template in catalog.hero_templates}))


def skills_of(hero: str, **kwargs) -> tuple[str, ...]:
    """某个英雄有哪些技能（`技能名_英雄名` 形式），按名称排序。

    英雄名认不出时返回空元组而不是报错：调用方拿它填一个列表，空列表就是空列表，
    抛异常只会让界面因为一个没素材的英雄整页打不开。
    """
    return skills_by_hero(**kwargs).get(hero, ())


def hero_skills(**kwargs) -> dict[str, tuple[str, ...]]:
    """`{英雄名: (技能_英雄, ...)}`，供界面按英雄分组显示。"""
    return skills_by_hero(**kwargs)


def mount_skills(**kwargs) -> tuple[str, ...]:
    """有哪几个坐骑技能——权威同样是素材本身（`坐骑技能/` 下的图标模板）。

    这是**公共库**而不是打法：四个坐骑属于账号，队长队员共用，顺序还由游戏的
    「国王皮肤设置」定死。进方案的是「第几波放」，那是选择。
    """
    from wechat_helper.mount_detector import mount_skills as _icons

    return _icons(**kwargs)


def difficulty_layers(**kwargs) -> DifficultyCatalog:
    """全部难度层。`available` 为假表示清单读不到，界面应退化为手工输入。"""
    return load_difficulty_catalog(**kwargs)
