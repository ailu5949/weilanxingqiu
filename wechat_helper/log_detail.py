# -*- coding: utf-8 -*-
"""「详细日志」开关：把明细这一路单独拨出去。

日志分两类：

- **结果**——点成了什么、合成了什么、这一局完了、为什么停手。**永远都在**，
  它们就是使用者要看的那一份；
- **明细**——这一帧看到的是哪一页、产生了什么意图、这一帧为什么没合成。
  排查时才要，平时是噪声。

实测一局 827 行日志里 **737 行是合成决策的明细**，其余全部加起来才 90 行——
真正有用的那 90 行被淹在里面，而日志的价值恰恰在于出事之后能翻回去看。

## 为什么做成开关而不是删掉

这套明细一次次派上过用场：`merge_rules` 写死队长那份、矿鼠之家入口点在牌子上、
空台座被判成未解锁导致的假僵局——三次都是靠逐帧的明细定位的。删掉等于把排查
手段一起删了，而平时它们确实没人看。开关是唯一两头都不亏的做法。

## 实现上只有一件事要记住

明细走一个**单独的 logger**（`wechat_helper.明细`），它是 `wechat_helper` 的
兄弟节点而不是子节点——级别单独调，不会碰到各模块自己那个
`logging.getLogger(__name__)`。精简时把它的级别设到 WARNING，INFO 在到达
handler 之前就被拦掉，等于零开销。

**警告与错误任何时候都不受这个开关影响。** 它们正是出事时唯一的线索，而
「拨了个开关就再也看不见报错」这种事没有任何人会想到去查。
"""
from __future__ import annotations

import logging

#: 明细日志专用 logger 的名字。测试要拿它去 `assertLogs`。
DETAIL_LOGGER_NAME = "wechat_helper.明细"

logger = logging.getLogger(DETAIL_LOGGER_NAME)
#: 出厂精简。**默认值必须是「关」**——默认开着的话这个开关等于没做。
logger.setLevel(logging.WARNING)


def set_verbose(on: bool) -> None:
    """拨开关。

    装配层调它（`loop_assembly.build_capture_step`），控制台入口与配置界面
    共用那一处——两边各调一次的话，迟早出现「界面里安静、命令行里刷屏」。
    """
    logger.setLevel(logging.INFO if on else logging.WARNING)


def verbose_enabled() -> bool:
    """现在是详细模式吗。调用方据此跳过昂贵的字符串拼接。"""
    return logger.isEnabledFor(logging.INFO)


def detail(message: str, *args) -> None:
    """记一条明细。精简模式下这一句什么都不做。"""
    logger.info(message, *args)
