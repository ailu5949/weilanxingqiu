# -*- coding: utf-8 -*-
"""`config/用户设置.json` 的就地读写，供配置界面使用。

**为什么就地改写、而不是另存一份由界面全量重写：**

那些「说明」数组**本身就是文档**。JSON 没有注释语法，配置里的规则优先级、取值
范围、每一项为什么默认这么设，全写在「说明」里，别处没有副本——合成规则那节
20 行说明讲清了「僵局强制合成 → 场上下限 → 逐英雄四项 → 先合低星」这个判定
顺序，光看字段名看不出来。界面若把它们重排或丢掉，等于删文档，而且删得无声无息。

另存一份还会撞上本项目已经吃过的教训：程序反复重写人工维护的配置文件，风险是
写入中途崩溃毁掉整份配置、使用者正在编辑时互相覆盖。那正是当初把每日局数进度
另存 `cache/每日局数.json` 的原因（见 `wechat_helper.daily_progress` 的模块说明）。

**为什么保存前要用真正的解析器试解析：**

`wechat_helper.config` 已有一整套带中文报错的严格校验（逐英雄必须写全四项、
难度层格式、最短不得大于最长、两个角色不能都关……），且被现有测试覆盖。在界面里
重写一份校验规则，必然出现「界面放行但程序起不来」或反之的分歧日。所以本模块
**不实现任何校验**，只是把候选文件交给 `load_runtime_config()` 走一遍，通过才落盘。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import os

from wechat_helper.config import ConfigError, load_runtime_config

#: 配置里那些写给人看的注释块的键名。本模块只做一件事：原样搬运，绝不生成或修改。
DESCRIPTION_KEY = "说明"


@dataclass
class UserDocument:
    """一份已载入的用户设置。

    `data` 是可变的：界面直接改它，改完交给 :func:`save_document`。`digest` 是
    载入那一刻磁盘内容的 sha256，用于发现「这份文件在我编辑期间被别人改过」。

    **为什么用内容摘要而不是修改时间。** 最初这里存的是 `st_mtime_ns`，被一条
    偶发失败的测试抓了出来：Windows 的文件时间戳实际更新粒度约 15.6 毫秒（跟着
    系统时钟 tick 走），载入与随后的写入落在同一个 tick 里时两次 mtime 完全相同，
    改动检测直接失灵。真实使用中人隔几秒才改配置，所以那是个「大多数时候能用」
    的实现——而它失效时没有任何征兆，后果是闷头覆盖掉使用者手工改的内容。

    摘要还顺带消掉一个假阳性：编辑器原样重写同样的内容（或有人只是 touch 了
    一下）不该弹「已被改动」，那种误报会训练人无脑点确认，等真有冲突时也照点。
    """

    data: dict
    path: Path
    digest: str = field(default="")


def load_document(path: str | Path) -> UserDocument:
    """载入用户设置，保留完整结构与键顺序（Python 的 dict 保序）。

    读不出来或不是合法 JSON 对象时抛出 :class:`ConfigError`，异常信息为中文，
    可直接显示给使用者。
    """
    config_path = Path(path)
    try:
        raw = config_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"用户设置文件不存在：{config_path}") from exc
    except OSError as exc:
        raise ConfigError(f"用户设置文件读不出来：{config_path}，原因：{exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"用户设置文件不是合法的 JSON：{config_path}，原因：{exc}"
        ) from exc

    if not isinstance(data, dict):
        raise ConfigError(f"用户设置文件根节点必须是 JSON 对象：{config_path}")

    return UserDocument(data=data, path=config_path, digest=_digest_of(raw))


def save_document(
    doc: UserDocument,
    *,
    runtime_path: str | Path | None = None,
    preset_root: str | Path | None = None,
) -> None:
    """把 `doc.data` 写回磁盘：先写 .tmp → 试解析 → 通过才 ``os.replace``。

    试解析不通过时抛出 :class:`ConfigError`（中文原文可直接显示），**原文件一点
    没动**，`.tmp` 也已清理。这个顺序不能调整：先覆盖再校验的话，发现问题时正确
    的版本已经没了，而使用者手上并没有别的副本。

    **`preset_root` 必须跟着 `doc` 走。** 用户设置里那个「当前方案」是靠方案根目录
    解析出来的；不传的话试解析永远盯着仓库里那份 `config/方案/`，于是在别处的配置
    副本上（测试、临时目录）保存必然报「方案不存在」——而使用者明明刚刚才另存过
    那份方案。这个坑是写冒烟脚本时踩出来的。
    """
    tmp_path = doc.path.with_name(doc.path.name + ".tmp")
    payload = json.dumps(doc.data, ensure_ascii=False, indent=2) + "\n"
    tmp_path.write_text(payload, encoding="utf-8")
    kwargs: dict = {"user_path": tmp_path}
    if preset_root is not None:
        kwargs["preset_root"] = preset_root
    try:
        if runtime_path is not None:
            load_runtime_config(runtime_path, **kwargs)
        else:
            load_runtime_config(**kwargs)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    os.replace(tmp_path, doc.path)
    doc.digest = _digest_of(payload)


def detect_external_change(doc: UserDocument) -> bool:
    """磁盘上的文件内容是否在载入之后被别人改过。

    文件消失或读不出来也算改过——那种情况下直接覆盖会凭空造出一个文件，掩盖掉
    「有人把它删了或移走了」这件事。
    """
    try:
        return _digest_of(doc.path.read_text(encoding="utf-8")) != doc.digest
    except OSError:
        return True


def diff_count(current: object, saved: object) -> int:
    """未保存的修改处数。

    扁平化语义：dict 递归；**基本类型列表整体算 1 项**（拖动排序改了三个位置也
    只算 1 处改动，因为使用者的心智模型是「我调了一次顺序」）；对象列表按下标
    递归。所有「说明」键跳过——它们永不变化，计入只会让计数恒偏。
    """
    left = _flatten(current)
    right = _flatten(saved)
    return sum(
        1 for key in left.keys() | right.keys() if left.get(key) != right.get(key)
    )


def _flatten(value: object, prefix: str = "", out: dict[str, str] | None = None) -> dict[str, str]:
    out = {} if out is None else out
    if isinstance(value, list):
        if value and isinstance(value[0], dict):
            for index, item in enumerate(value):
                _flatten(item, f"{prefix}[{index}]", out)
        else:
            out[prefix] = "|".join(str(item) for item in value)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == DESCRIPTION_KEY:
                continue
            _flatten(item, f"{prefix}.{key}", out)
    else:
        out[prefix] = str(value)
    return out


def _digest_of(text: str) -> str:
    """内容摘要。用 sha256 而不是文件时间戳，理由见 :class:`UserDocument`。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
