# -*- coding: utf-8 -*-
"""打法方案：每个角色一套，存在 `config/方案/{角色}/{名字}.json`。

**方案是按角色分的，不是全局一份。** 队长跑队长的方案，队员跑队员的方案，两边
可以各自切换——队长用「第12层冲榜」的同时队员用「稳健蹭车」，互不影响。这是因为
两个角色的定位本就不同（队长偏辅助、队员偏输出），共用一套打法没有意义。

一份方案装的是**这个角色怎么打**：技能强化顺序、英雄合成规则（场上英雄数下限、
僵局合成顺序、逐英雄的最高星级／最少保留／总星级上限／棋盘未满不合成），队员另有
难度层数。`config/用户设置.json` 的角色小节里只记一个「当前方案」名。

**不进方案的两类：**

- **不分角色的运行偏好**（演练模式、每天最多局数、点击后等待……）留在用户设置里。
  它们与「这一局怎么打」无关，塞进方案只会让每个方案都带一份副本；
- **游戏事实**（有哪些英雄、每个英雄有哪些技能、有哪些难度层）属于公共库
  `game_catalog`，见那里的说明。方案里存的是**选择**，不是名单。

**存之前用真正的解析器试解析。** 权威是 `config.parse_role_preset`，与启动时读方案
走的是同一个函数。界面自己写一套规则，必然出现「界面放行但程序起不来」的分歧日。
"""
from __future__ import annotations

from pathlib import Path
import json
import os
import re

from wechat_helper.config import (
    DEFAULT_PRESET_ROOT,
    ROLE_NAMES,
    ConfigError,
    parse_role_preset,
)

#: 出厂方案的名字：新装时两个角色都指向它，也是「当前方案」读不出来时的退路。
#:
#: **它没有任何特权**——可以覆盖，也可以删除（只要不是最后一份）。曾经不可覆盖不可
#: 删除，理由是「改坏之后唯一一定回得去的那份」，但那条挡的是正常操作：出厂时两个
#: 角色都停在它上面，于是「改了技能顺序想存回去」这件最平常的事直接做不到。
#:
#: 兜底改由 `delete_preset` 的「不许删掉最后一份」来守。真正要防的是**一个角色一份
#: 方案都不剩**，而不是「那份恰好叫默认方案的不能动」——后者既拦不住重要的事（别的
#: 方案照样能被改坏），又拦住了不该拦的。想留一份干净的出厂配置，另存一个名字即可。
DEFAULT_PRESET_NAME = "默认方案"

#: Windows 文件名不允许的字符，外加路径分隔符。
_ILLEGAL_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

#: Windows 保留设备名。取这些名字会造出一个打不开的文件，且报错莫名其妙。
_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)

#: 名字长度上限。够长到能写清用途（「第12层冲榜」），短到能显示在下拉框里。
MAX_NAME_LENGTH = 40


def validate_role(role: str) -> str:
    """角色名必须是 `队长`／`队员` 之一。

    单独校验是因为它也要拼进路径：放行任意字符串等于允许在方案目录下凭空造目录。
    """
    if role not in ROLE_NAMES:
        raise ConfigError(f"角色只能是 {'、'.join(ROLE_NAMES)}，收到：{role!r}")
    return role


def validate_preset_name(name: str) -> str:
    """校验方案名并返回去掉首尾空白的结果。不合法时抛 :class:`ConfigError`。

    报错都说清「哪里不行」而不只是「不合法」——这个名字是使用者现编的，
    只说不合法他只能一个字一个字试。
    """
    if not isinstance(name, str):
        raise ConfigError("方案名必须是文字")
    trimmed = name.strip()
    if not trimmed:
        raise ConfigError("方案名不能为空")
    if len(trimmed) > MAX_NAME_LENGTH:
        raise ConfigError(f"方案名最多 {MAX_NAME_LENGTH} 个字，现在有 {len(trimmed)} 个")
    bad = _ILLEGAL_NAME_CHARS.findall(trimmed)
    if bad:
        raise ConfigError(f"方案名不能含这些字符：{' '.join(sorted(set(bad)))}")
    if trimmed in {".", ".."} or trimmed.upper() in _RESERVED_NAMES:
        raise ConfigError(f"「{trimmed}」是系统保留名，换一个")
    if trimmed.endswith("."):
        # Windows 会静默吃掉结尾的点，于是存进去的名字和显示的名字对不上。
        raise ConfigError("方案名不能以句点结尾")
    return trimmed


def preset_dir(role: str, *, root: str | Path = DEFAULT_PRESET_ROOT) -> Path:
    """某个角色的方案目录。"""
    return Path(root) / validate_role(role)


def preset_path(
    role: str, name: str, *, root: str | Path = DEFAULT_PRESET_ROOT
) -> Path:
    """某个角色的某份方案的文件路径。角色与名字都先过一遍校验。"""
    return preset_dir(role, root=root) / f"{validate_preset_name(name)}.json"


def list_presets(role: str, *, root: str | Path = DEFAULT_PRESET_ROOT) -> tuple[str, ...]:
    """某个角色的全部方案名。**默认方案恒排第一**，其余按名称排序。

    目录不存在时返回空元组，不报错也不建目录——列方案是个只读动作，不该有副作用。
    """
    directory = preset_dir(role, root=root)
    if not directory.is_dir():
        return ()
    names = sorted(path.stem for path in directory.glob("*.json") if path.is_file())
    if DEFAULT_PRESET_NAME in names:
        names.remove(DEFAULT_PRESET_NAME)
        names.insert(0, DEFAULT_PRESET_NAME)
    return tuple(names)


def can_delete(role: str, name: str, *, root: str | Path = DEFAULT_PRESET_ROOT) -> bool:
    """这份方案能不能删——删完之后这个角色至少还得剩一份。

    界面用它把删除按钮**置灰**，而不是点了再报错：不可删是个静态事实，让人点一下
    才知道等于把说明藏进了失败路径里。
    """
    return len([item for item in list_presets(role, root=root) if item != name]) >= 1


def save_preset(
    role: str,
    data: dict,
    name: str,
    *,
    root: str | Path = DEFAULT_PRESET_ROOT,
) -> Path:
    """把一份打法内容另存为该角色的方案，返回落盘路径。

    先写 `.tmp` → 用 `config.parse_role_preset` 试解析 → 通过才 `os.replace`。
    这个顺序不能调整：先覆盖再校验的话，发现问题时正确的版本已经没了。

    存一份自己都载不回来的方案毫无意义，而那种坏方案要等到「切过去 → 启动」之后
    才发作，那时人早已想不起是哪一步存坏的。
    """
    validate_role(role)
    target = preset_path(role, name, root=root)
    target.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp_path = target.with_name(target.name + ".tmp")
    tmp_path.write_text(payload, encoding="utf-8")
    try:
        parse_role_preset(data, role, source=f"方案「{validate_preset_name(name)}」")
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    os.replace(tmp_path, target)
    return target


def load_preset(
    role: str, name: str, *, root: str | Path = DEFAULT_PRESET_ROOT
) -> dict:
    """读出某份方案的内容。文件不在或不是合法 JSON 时抛 :class:`ConfigError`。"""
    path = preset_path(role, name, root=root)
    if not path.is_file():
        raise ConfigError(f"{role} 没有名为「{name}」的方案：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"{role} 的方案「{name}」读不出来，原因：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{role} 的方案「{name}」根节点必须是 JSON 对象")
    return data


def delete_preset(
    role: str, name: str, *, root: str | Path = DEFAULT_PRESET_ROOT
) -> None:
    """删掉某个角色的一份方案。**最后一份不许删**，名字叫什么都一样。

    守的是「剩几份」而不是「叫什么」：删到一份不剩时，配置里那个「当前方案」名就指向
    一个不存在的文件，界面只能退化成一份空方案，而空方案连校验都过不了——等于把使用者
    推进一个自己爬不出来的坑。出厂名（`默认方案`）没有特权，它也可能早被改掉了。
    """
    path = preset_path(role, name, root=root)
    if not path.is_file():
        raise ConfigError(f"{role} 没有名为「{name}」的方案：{path}")
    if not can_delete(role, name, root=root):
        raise ConfigError(
            f"「{name}」是 {role} 仅剩的一份方案，删不得——每个角色至少要留一份。"
            "想换掉它，先另存一份新的"
        )
    path.unlink()
