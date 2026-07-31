# -*- coding: utf-8 -*-
"""配置方案：把整份用户设置存成一份带名字的快照，随时换回来。

**方案就是 `config/用户设置.json` 的整份副本**，存在 `config/方案/{名字}.json`。
「加载方案」把副本的内容灌回内存文档，使用者再点「保存设置」落盘——和手工改设置
走的是同一条路，因此也同样可以「撤销修改」。

**为什么不让运行中的循环直接去读方案文件。** `loop_assembly.build_capture_step()`
调的是不带参数的 `load_runtime_config()`，控制台入口与界面共用这一条装配路径。
让它去读某个「当前选中的方案」意味着要在装配层和控制台入口各开一个口子，而收益
只是省掉一次「保存设置」。保持「运行时只有一份配置」这条，排障时才说得清程序到底
读了什么。

**为什么方案是完整快照而不是差量。** 差量要回答「基准是谁」，而基准本身会变；
更要命的是新增配置项时旧方案里没有那一项，加载后是取默认值还是保留当前值，两种
都能讲通——那种说不清的行为出现在「我明明存过」的场景里最伤人。

技能优先级也在方案里：它已经搬进 `用户设置.json` 的各角色小节，不再是另一个 TXT。
这正是当初非搬不可的理由之一——存的是路径的话，两个方案指着同一个文件，快照就是
不全的，而且不全得毫无征兆。
"""
from __future__ import annotations

from pathlib import Path
import json
import re

from wechat_helper.config import ConfigError, DEFAULT_USER_CONFIG_PATH
from wechat_helper.config_io import UserDocument, load_document, save_document

#: 方案存放目录。与用户设置同在 `config/` 下——它们是同一类东西。
DEFAULT_PRESET_DIR = DEFAULT_USER_CONFIG_PATH.parent / "方案"

#: 出厂方案的名字。**不可删除、不可覆盖**，用来重置或当作新方案的起点。
#:
#: 保护它是因为它是唯一一份「一定回得去」的配置。方案的用途本来就包含「改坏了退回
#: 去」，而一个能被自己覆盖掉的兜底等于没有兜底。想改它就另存一个新名字。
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


def preset_path(name: str, *, root: str | Path = DEFAULT_PRESET_DIR) -> Path:
    """某个方案的文件路径。名字先过一遍校验。"""
    return Path(root) / f"{validate_preset_name(name)}.json"


def list_presets(*, root: str | Path = DEFAULT_PRESET_DIR) -> tuple[str, ...]:
    """全部方案名。**默认方案恒排第一**，其余按名称排序。

    目录不存在时返回空元组，不报错也不建目录——列方案是个只读动作，不该有副作用。
    """
    directory = Path(root)
    if not directory.is_dir():
        return ()
    names = sorted(path.stem for path in directory.glob("*.json") if path.is_file())
    if DEFAULT_PRESET_NAME in names:
        names.remove(DEFAULT_PRESET_NAME)
        names.insert(0, DEFAULT_PRESET_NAME)
    return tuple(names)


def is_protected(name: str) -> bool:
    """这个方案能不能删/能不能覆盖。"""
    return name.strip() == DEFAULT_PRESET_NAME


def save_preset(
    data: dict,
    name: str,
    *,
    root: str | Path = DEFAULT_PRESET_DIR,
    runtime_path: str | Path | None = None,
) -> Path:
    """把一份配置内容另存为方案，返回落盘路径。

    **存之前照样用真正的解析器试解析一遍**（复用 :func:`config_io.save_document`）。
    存一份自己都载不回来的方案毫无意义，而那种坏方案要等到「加载 → 保存 → 启动」
    三步之后才发作，那时人早已想不起是哪一步存坏的。
    """
    target = preset_path(name, root=root)
    if is_protected(name):
        raise ConfigError(
            f"「{DEFAULT_PRESET_NAME}」不能被覆盖——它是改坏之后唯一一定回得去的那份。"
            "想保存当前设置请换个名字"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    save_document(
        UserDocument(data=data, path=target), runtime_path=runtime_path
    )
    return target


def load_preset(name: str, *, root: str | Path = DEFAULT_PRESET_DIR) -> dict:
    """读出某个方案的内容。文件不在或不是合法 JSON 时抛 :class:`ConfigError`。"""
    path = preset_path(name, root=root)
    if not path.is_file():
        raise ConfigError(f"方案不存在：{name}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"方案读不出来：{name}，原因：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"方案的根节点必须是 JSON 对象：{name}")
    return data


def delete_preset(name: str, *, root: str | Path = DEFAULT_PRESET_DIR) -> None:
    """删掉一个方案。默认方案不许删。"""
    if is_protected(name):
        raise ConfigError(
            f"「{DEFAULT_PRESET_NAME}」不能删除——它是改坏之后唯一一定回得去的那份"
        )
    path = preset_path(name, root=root)
    if not path.is_file():
        raise ConfigError(f"方案不存在：{name}")
    path.unlink()


def ensure_default_preset(
    *,
    root: str | Path = DEFAULT_PRESET_DIR,
    source: str | Path = DEFAULT_USER_CONFIG_PATH,
) -> Path | None:
    """默认方案不在时，用当前用户设置补一份出来，返回它的路径。

    已存在则原样不动并返回它的路径；源文件读不出来时返回 `None` 而不报错——补兜底
    是件锦上添花的事，不该因为它失败而让界面打不开。
    """
    target = Path(root) / f"{DEFAULT_PRESET_NAME}.json"
    if target.is_file():
        return target
    try:
        document = load_document(source)
    except ConfigError:
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(document.data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
