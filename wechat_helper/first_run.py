# -*- coding: utf-8 -*-
"""打包版首次启动：把出厂配置铺到 exe 旁边。

朋友解压双击时 exe 旁边还没有 `config/`，而程序启动第一件事就是读它——不铺的话
直接报「配置文件不存在」，那是个没人看得懂的开局。

## 判据只有一条：`config/` 不存在才铺

存在就**一个字都不碰**：不覆盖、不合并、不补齐缺项。

这份配置里有使用者亲手调的打法，还有 JSON 装不下注释、只能写在「说明」数组里的
规则文档（合成的判定顺序只写在那里，别处没有副本）。「帮你补一下」这种好意一旦
判断错，损失不可逆，而当事人多半不会立刻发现——所以这里只认最粗的那个判据。

**连「缺了某一份方案就补一份」都不做**：那会把「使用者删掉了它」与「文件丢了」
当成同一件事，而前者是明确的意愿（方案本来就能删，只要不是最后一份）。

## 源码模式什么都不做

仓库里本来就有 `config/`，铺过去只会覆盖使用者正在用的配置。
"""
from __future__ import annotations

import logging
import shutil
from pathlib import Path

from wechat_helper.paths import is_frozen, runtime_root

logger = logging.getLogger(__name__)

#: 包内那份出厂配置。打包时由 `.spec` 放到解包根目录下。
#:
#: 用 `__file__` 而不是 `runtime_root()`——它是**包内**的东西（跟着程序走），
#: 而铺出去的目标才跟着使用者走。两个根不能混，见 `wechat_helper.paths`。
DEFAULT_FACTORY_ROOT = Path(__file__).resolve().parents[1] / "config出厂"


def ensure_user_config(*, factory_root: Path | None = None) -> bool:
    """exe 旁边没有 `config/` 时，从包内整份复制一份出来。

    返回「这次是否铺了」。源码模式、已有配置、包内没带出厂配置，三种情况都返回
    ``False`` 且不做任何事。

    **铺不出来不抛异常**：紧接着的配置加载会给出中文报错（「配置文件不存在」），
    那条路径本来就有人看着；在这里抛一个更早、更陌生的异常只会让排查更难。
    """
    if not is_frozen():
        return False

    target = runtime_root() / "config"
    if target.exists():
        return False

    source = Path(factory_root) if factory_root is not None else DEFAULT_FACTORY_ROOT
    if not source.is_dir():
        logger.warning("包内没有出厂配置（%s），无法铺开默认配置", source)
        return False

    try:
        shutil.copytree(source, target)
    except OSError as exc:
        logger.warning("铺开出厂配置失败：%s", exc)
        return False

    logger.info("首次启动：已在程序旁边生成 config/ —— 之后改配置改这一份", )
    return True
