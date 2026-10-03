# -*- coding: utf-8 -*-
"""发行前自检：这个包配好了吗。

## 它挡的是什么

授权要能用，发版前必须换掉两个占位值：`verify.PUBLIC_KEY_B64`（服务端那把
私钥对应的公钥）与 `gate.SERVER_URL`（真域名）。忘了任何一个，**包照样打得出来、
界面照样打得开**，出错要到客户输入卡密那一刻才发生：

- 公钥还是占位值 → 服务端签什么都验不过 → 每个人都看到「服务器返回的授权签名
  不对——可能是网络被劫持」。那句话会把人引去查自己的网络。
- 域名还是占位值 → 连不上 → 每个人都是「未激活」而且报网络错误，同样引向网络。

两种都是「发出去之后才发现，而且提示把排查引向完全错误的方向」。所以在**打包版
启动的第一时间**就拦下来，宁可自己这边打不开，也不要发出去之后每个客户都装不上。

## 为什么不做成测试

测试跑在源码模式，那时占位值本来就该在（仓库里不放真公钥，更不放私钥）。
一条「不许是占位值」的测试会在开发期一直红，然后被人加进豁免名单——那就等于
没有。真正管用的位置是打包版的入口，与有效期那道闸同一个地方、同一条理由。
"""
from __future__ import annotations

from wechat_helper.license import gate, verify
from wechat_helper.paths import is_frozen

#: 出厂占位值。改了这两处就算配好了。
占位公钥 = "ZG9uJ3Qgc2hpcCB0aGlzIHBsYWNlaG9sZGVyIGtleSE="
占位地址 = "https://license.example.com"

#: 抬头。与到期那句一样，弹框标题与命令行第一行共用。
NOT_CONFIGURED_TITLE = "这个包还没配好，别发出去"


def missing_pieces() -> list[str]:
    """还没换掉的占位值，中文列出来。都配好了就是空表。"""
    缺 = []
    if verify.PUBLIC_KEY_B64 == 占位公钥:
        缺.append("授权公钥（wechat_helper/license/verify.py 的 PUBLIC_KEY_B64）")
    if gate.SERVER_URL == 占位地址:
        缺.append("授权服务器地址（wechat_helper/license/gate.py 的 SERVER_URL）")
    return 缺


def not_configured() -> bool:
    """打包版且还留着占位值才为真。源码模式恒为假——见模块说明。"""
    return is_frozen() and bool(missing_pieces())


def message() -> str:
    """给人看的一整段。列出**每一处**没配的，不是碰上的第一处。

    只说第一处的话，人改完再打一次包，又被第二处拦住——而两次的提示长得一样。
    """
    缺 = missing_pieces()
    行 = "\n".join(f"  · {项}" for 项 in 缺)
    return (
        f"{NOT_CONFIGURED_TITLE}\n\n"
        f"下面这些还是出厂占位值：\n{行}\n\n"
        "换掉之后必须带 --clean 重新打包——PyInstaller 会缓存分析结果，"
        "不 clean 打出来的仍是旧的那份，而那时源码看着完全正确。"
    )


#: 与到期那条共用同一个非 0 退出码的理由：调用方只需要知道「没能正常启动」。
NOT_CONFIGURED_EXIT_CODE = 2


def notify_console() -> int:
    """命令行支路：印那段话，返回非 0 退出码。

    **印之前先切 UTF-8**：这与有效期那条一样，是打包版最早说话的地方之一，
    跑在各入口那句 `use_utf8_output()` 前面。
    """
    from wechat_helper.console import use_utf8_output

    use_utf8_output()
    print(message())
    return NOT_CONFIGURED_EXIT_CODE


def notify_gui() -> int:
    """界面支路：印一句 + 弹框 + 非 0 退出码。

    **弹框炸了不许放行**——结论是「这个包不该被使用」，而弹不出框只说明 Qt 有
    问题，不说明包配好了。同一段话已经印在控制台上。
    """
    import logging

    code = notify_console()
    try:
        from wechat_helper.ui.expiry_notice import show_plain_box

        show_plain_box(NOT_CONFIGURED_TITLE, message())
    except Exception:
        logging.exception("「没配好」提示弹框没能显示——同一段话已经印在控制台上")
    return code
