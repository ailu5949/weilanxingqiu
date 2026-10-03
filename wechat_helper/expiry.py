# -*- coding: utf-8 -*-
"""有效期：**打包版到期就不许再用，源码模式一句都不受影响**。

## 为什么只在打包版生效

发出去的那个 exe 会在朋友手上留很久，而它认的是**画面**——游戏一更新界面，旧
版本就可能认错东西。有效期是逼旧包停下来的办法：到期就说「有新版本，更新了才
能继续用」，然后退出。

而源码模式（`python -m wechat_helper`、`python -m wechat_helper.ui`、全套单元
测试）**必须完全不受影响**。这一条不是客气话：`is_frozen()` 那半漏掉的话，
到期次日开发环境会突然集体报「需要更新」，而那一天没有任何代码改动，
排查会从最近的提交开始找——那里什么都没有。所以判定里那两个条件的顺序无所谓，
少任何一个都是错的。

## 边界含当天

使用者的原话是「有效期至 2026-10-01」（拍板于 2026-08-24），含当天；2026-10-03
挪到 2026-11-02（同样含当天）：11-02 照常用，11-03 起拦。写成 `today > EXPIRES_ON` 而不是 `>=`。

## 它靠本机日期，绕得过去，这是明说的取舍

把系统时间往回调就能继续用。要真拦住得联网校时、或者在注册表/文件里留个首次
运行时间——两者都给「发给朋友」这个场景引入新的故障模式（断网就打不开、杀软
把写注册表当可疑行为），而这个程序本来就已经很像被误报的样子。所以这里只做本机
日期判定，不做防篡改。

## 文案只有一份

界面弹框与命令行支路共用 `EXPIRY_MESSAGE`。两份文案迟早会不一致，而朋友截图
问的时候，两条支路说的不是同一句话会让人以为撞上了两个不同的问题。
"""
from __future__ import annotations

from datetime import date, timedelta

from wechat_helper.console import use_utf8_output
from wechat_helper.paths import is_frozen
from wechat_helper.trial import first_battle_on

#: 有效期最后一天（含当天）。这个数是对使用者的承诺，与发行说明里写给朋友的
#: 那一天必须一致，所以测试**钉死**它——别的版本号类断言刻意不钉具体值，这条相反。
EXPIRES_ON = date(2026, 11, 2)

#: 到期后那句话的抬头。弹框标题与命令行第一行共用，见模块说明。
EXPIRY_MESSAGE = "软件更新中..."

#: 到期时命令行支路的退出码。**非 0**：朋友那边可能是从脚本或快捷方式里跑的，
#: 0 会被当成「跑完了、没事」。
EXPIRED_EXIT_CODE = 3


def update_notice() -> str:
    """提示的第二行：当前版本 + 该怎么办。

    **不说有效期是哪一天。** 两个理由：一是那个日期对使用者没有可操作性
    （知道了也只能来要新版本），二是印出来等于把这道闸的判据直接告诉人，
    而它本来就只是编译进 exe 的一个常量。

    版本号从 `version` 取，与别处同一份——朋友报「我这版打不开」时，这一行
    就是他能直接念给你的东西。
    """
    from wechat_helper.version import __version__

    return f"当前软件版本 {__version__}，存在新版本，需覆盖更新程序后重启。"


#: 试用期天数：**从首次战斗那天起算，含首日**。``None`` = 不带试用期（出厂那个包）。
#:
#: 按包注入，不在这里手改：`打包/助手.spec` 按环境变量生成一个运行时钩子，
#: 由它在程序起来之前设这个值。**手改常量再打包是个已经踩过的坑**——PyInstaller
#: 会缓存分析结果，改了数不 `--clean` 就会打出一个内容是旧值的包，而当时的症状是
#: 「源码怎么看都对，只有包里那份是旧的」。两个包轮流改同一个数必然重演。
TRIAL_DAYS: int | None = None


def trial_expired(today: date) -> bool:
    """试用期用完了吗。没设天数、或者还没打过第一局，都是「没用完」。

    **还没打过第一局就不拦**：装好还没用，试用期压根还没开始计。
    """
    days = TRIAL_DAYS
    if not days:
        return False
    started = first_battle_on()
    if started is None:
        return False
    return today > started + timedelta(days=days - 1)


def is_expired(today: date | None = None) -> bool:
    """打包版且**两道闸任一**到了才为真。源码模式恒为假，见模块说明。

    两道闸哪个先到算哪个：`EXPIRES_ON` 是绝对到期日（对使用者的承诺，不随包变），
    `TRIAL_DAYS` 是从首次战斗起算的试用期（按包注入）。绝对那道**保留着**——
    它是旧包停下来的兜底，而试用期只管「这一份发出去的拷贝能用多久」。
    """
    if not is_frozen():
        return False
    今天 = today or date.today()
    return 今天 > EXPIRES_ON or trial_expired(今天)


def notify_console() -> int:
    """命令行支路的处置：印那句话，返回非 0 退出码。

    这里不弹框——`--check` 这类支路多半跑在命令行窗口里，而弹框在那个场景下
    可能压根没人看得见（比如从脚本里调）。

    **印之前先切 UTF-8**：这是打包版最早说话的地方，跑在各入口那句
    `use_utf8_output()` 前面，见 `wechat_helper.console`。
    """
    use_utf8_output()
    print(EXPIRY_MESSAGE)
    print(update_notice())
    return EXPIRED_EXIT_CODE
