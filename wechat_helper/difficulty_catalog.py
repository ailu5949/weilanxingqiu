# -*- coding: utf-8 -*-
"""难度层清单：供配置界面列出可勾选的层，并区分哪些其实勾不上。

**这个模块存在的唯一理由是堵一个静默失效。**

招募频道里认层名靠字模，而取材目前只覆盖 8 个层（彩虹1~5层、第10~12层）。
`recruit_detector._row_layer()` 对没有字模的层返回 ``None`` 并跳过那一行，刻意
不凑一个最接近的——凑出来会勾错层。于是配一个没字模的层（例如第9层）的表现是：
程序照跑、日志安静、那一层永远勾不上。没有任何一处会报错，而这类静默失效是
本项目最难查的一种。

所以清单虽然全列 17 层，但每一层都要能判出「可选 / 缺字模 / 清单外」：界面据此
置灰并注明原因，`--check` 据此报警告。

**清单不参与校验。** 权威是 `config.py` 的 `_DIFFICULTY_LAYER_PATTERN`。清单
缺失、损坏、或落后于游戏更新，一律退化而**不抛异常**——游戏加层时程序必须还能
跑，一个便利清单没有资格让整个程序起不来。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import json
import logging

from wechat_helper.paths import runtime_root
from wechat_helper.recruit_detector import RECOGNIZABLE_LAYERS

logger = logging.getLogger(__name__)

#: 清单文件里层名数组的键。`说明` 是写给人看的注释块（JSON 没有注释语法），跳过。
_FIELD_LAYERS = "层数"

#: **跟着使用者走，不跟着程序走**（`runtime_root()`，源码模式下与从前逐字相同）。
#:
#: 这份清单是「由使用者维护」的（游戏加层时他自己补），所以打包后必须落在 exe
#: 旁边那份 `config/` 里——放在包内的话，人改了它、界面却纹丝不动，而且没有任何
#: 报错。同目录的 `星级模板取材.json` 与 `page_signatures.json` 正相反：那两份是
#: 程序数据，且它们的父目录还被用来定位 `用户游戏截图/`，所以跟着素材走。
#: 两类东西恰好混在同一个 `config/` 目录名下，是这次打包最容易踩的坑。
DEFAULT_DIFFICULTY_CATALOG_PATH = runtime_root() / "config" / "难度层清单.json"


class LayerStatus(Enum):
    """某个难度层在界面上的三种状态。"""

    #: 在清单里，且有字模——真的能勾上。
    SELECTABLE = "可选"
    #: 在清单里，但没有字模——配了也勾不上，界面置灰。
    NO_TEMPLATE = "缺字模"
    #: 不在清单里（多半是游戏加层而清单没跟上）——照样显示，不报错。
    NOT_IN_CATALOG = "清单外"


@dataclass(frozen=True)
class DifficultyCatalog:
    """一份已载入的难度层清单。

    `available` 为假表示清单读不到，界面应退化为手工输入而不是显示一个空列表——
    空列表看起来像「没有任何层可选」，那是个误导。
    """

    layers: tuple[str, ...]
    available: bool


def load_difficulty_catalog(
    path: str | Path = DEFAULT_DIFFICULTY_CATALOG_PATH,
) -> DifficultyCatalog:
    """载入难度层清单。**任何读取失败都返回退化结果，绝不抛异常。**"""
    catalog_path = Path(path)
    try:
        raw = catalog_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        logger.warning("难度层清单不存在，配置界面将退化为手工输入：%s", catalog_path)
        return DifficultyCatalog(layers=(), available=False)
    except OSError as exc:
        logger.warning("难度层清单读不出来（%s）：%s", exc, catalog_path)
        return DifficultyCatalog(layers=(), available=False)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("难度层清单不是合法的 JSON（%s）：%s", exc, catalog_path)
        return DifficultyCatalog(layers=(), available=False)

    if not isinstance(data, dict) or not isinstance(data.get(_FIELD_LAYERS), list):
        logger.warning(
            "难度层清单里的「%s」必须是字符串数组：%s", _FIELD_LAYERS, catalog_path
        )
        return DifficultyCatalog(layers=(), available=False)

    layers = tuple(
        item for item in data[_FIELD_LAYERS] if isinstance(item, str) and item.strip()
    )
    return DifficultyCatalog(layers=layers, available=True)


def classify_layer(layer: str, catalog: DifficultyCatalog) -> LayerStatus:
    """判断某个层在界面上该是什么状态。"""
    if layer not in catalog.layers:
        return LayerStatus.NOT_IN_CATALOG
    if layer not in RECOGNIZABLE_LAYERS:
        return LayerStatus.NO_TEMPLATE
    return LayerStatus.SELECTABLE


def layers_without_templates(configured: tuple[str, ...]) -> tuple[str, ...]:
    """配置里那些没有字模、因而永远勾不上的层，保持配置里的顺序。

    供 `--check` 报警告用：控制台入口的使用者看不到界面的置灰提示，而这个失效
    不会自己吭一声。
    """
    return tuple(layer for layer in configured if layer not in RECOGNIZABLE_LAYERS)
