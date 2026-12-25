# -*- coding: utf-8 -*-
"""打试用包时的三件事：天数从哪来、文件夹叫什么、运行时钩子写什么。

## 为什么天数不是手改一个常量

`expiry.TRIAL_DAYS` 默认是 `None`（不带试用期）。要打 7 日包和 30 日包，最直觉的
做法是改一下那个常量、打一次、再改回来——**而那正是本项目已经踩过的坑**：
PyInstaller 会缓存分析结果，改了源码里的常量不 `--clean` 就会打出一个内容是旧值
的包。2026-08-24 为了做「过期演示包」把 `EXPIRES_ON` 临时改到过去，改回真日期
后重打，**打出来的正式包仍然是过期的**，`--version` 直接回「软件更新中…」，而
源码怎么看都没问题。两个包轮流改同一个数，必然重演这件事。

所以天数由**环境变量**给：

    set TRIAL_DAYS=7  && python -m PyInstaller 打包/助手.spec --noconfirm --clean
    set TRIAL_DAYS=30 && python -m PyInstaller 打包/助手.spec --noconfirm --clean

spec 据此生成一个 PyInstaller 运行时钩子，钩子在程序起来之前把
`wechat_helper.expiry.TRIAL_DAYS` 设好。源码一个字都不用动，一次构建一个值。
**`--clean` 仍然要带**——两次构建之间变的是钩子文件，而缓存这件事不值得赌。

**两次构建必须串行。** 钩子文件只有一个，并行时后一次会在前一次还在分析的时候把它
覆盖掉。同理，**那个文件不能当成「已经打好的包是几天」的证据**：要验只能跑包本身，
往 exe 旁边放一份日期造好的 `启用记录.json`，看它拦不拦。

## 为什么是纯函数，而不是写在 spec 里

spec 是给 PyInstaller 执行的脚本：跑一遍要好几分钟，里面还有 `raise SystemExit`
和一堆路径读取，测不动。所以这三件事抽出来，spec 只负责调用——与
`app.window_report`（纯函数，Win32 那几句留在调用方）同一路数。另有一条接线测试
扫 spec，防止「函数写好了而 spec 没调」：那种漏法的后果是打出来的包没有试用期，
而测试照样全绿。
"""
from __future__ import annotations

from typing import Mapping

#: 环境变量名。**用 ASCII**：中文变量名在 cmd / PowerShell 之间转手容易出岔子，
#: 而这是要人手敲进命令行的东西。
ENV_NAME = "TRIAL_DAYS"

#: 「免卡试用包」的环境变量：打开即在本机试用 N 天，到期才要激活码
#: （`wechat_helper.license.trial_auto`）。与 `TRIAL_DAYS`（首次战斗起算、不联授权）
#: 是两套东西，**不许同时设**。
AUTO_ENV_NAME = "AUTO_TRIAL_DAYS"


def trial_days_from_env(env: Mapping[str, str]) -> int | None:
    """从环境变量读试用天数。没设、空串、0 都当作**不带试用期**。

    **写错一个字要当场报错，不许静默按「没设」处理。** 静默退化的后果是打出一个
    没有试用期的包，而那件事没有任何提示——与项目里「配置写错当场报错，不要半吊子
    取默认」是同一条。
    """
    raw = (env.get(ENV_NAME) or "").strip()
    if not raw:
        return None
    if not raw.isdigit():
        raise ValueError(
            f"环境变量 {ENV_NAME} 只能是非负整数（天数），现在是 {raw!r}。"
            f"例如 7 日包：set {ENV_NAME}=7"
        )
    days = int(raw)
    return days or None


def dist_name(app: str, version: str, days: int | None) -> str:
    """`dist/` 下那个文件夹的名字。

    **两个试用包的名字必须不一样。** 发出去的是一整个文件夹，而收到的人多半会同时
    存着好几个；名字一样的话谁也说不清正在跑的是哪个，覆盖解压还会把两份的文件混
    在一起。不带试用期时与从前逐字相同，免得出厂那个包的名字被这次改动带偏。
    """
    base = f"{app}-{version}"
    if days is None:
        return base
    return f"{base}-试用{days}日"


def hook_source(days: int) -> str:
    """运行时钩子的内容：在程序起来之前设好 `expiry.TRIAL_DAYS`。

    PyInstaller 的 `runtime_hooks` 跑在入口脚本**之前**，所以钩子设完值之后，
    `打包/启动.py` 里那道闸看到的就是这一份的天数。

    放钩子而不是塞一个数据文件：钩子在包内，而数据文件摆在外面，删掉就等于把试用期
    关了。这不是防篡改（那一条明说了不做，见 `wechat_helper.trial`），只是不主动把
    开关摆到外面。
    """
    return (
        "# -*- coding: utf-8 -*-\n"
        '"""PyInstaller 运行时钩子——由 打包/助手.spec 按环境变量生成，别手改。"""\n'
        "import wechat_helper.expiry as _expiry\n"
        f"_expiry.TRIAL_DAYS = {days}\n"
    )


def auto_trial_days_from_env(env: Mapping[str, str]) -> int | None:
    """读免卡试用天数。规则同 `trial_days_from_env`：写错当场报错；两个都设也报错。"""
    raw = (env.get(AUTO_ENV_NAME) or "").strip()
    if not raw:
        return None
    if not raw.isdigit():
        raise ValueError(
            f"环境变量 {AUTO_ENV_NAME} 只能是非负整数（天数），现在是 {raw!r}。"
            f"例如 3 日免卡试用包：set {AUTO_ENV_NAME}=3"
        )
    if trial_days_from_env(env) is not None:
        raise ValueError(f"{ENV_NAME} 与 {AUTO_ENV_NAME} 不能同时设置，请只设一个")
    return int(raw) or None


def auto_dist_name(base: str, days: int | None) -> str:
    """免卡试用包的文件夹名：在原名（`dist_name` 的结果）后面加「-免卡试用N日」。"""
    return base if days is None else f"{base}-免卡试用{days}日"


def auto_hook_source(days: int) -> str:
    """运行时钩子：在入口脚本之前设好 `trial_auto.DAYS`。"""
    return (
        "# -*- coding: utf-8 -*-\n"
        '"""PyInstaller 运行时钩子——由 打包/助手.spec 按环境变量生成，别手改。"""\n'
        "import wechat_helper.license.trial_auto as _trial_auto\n"
        f"_trial_auto.DAYS = {days}\n"
    )
