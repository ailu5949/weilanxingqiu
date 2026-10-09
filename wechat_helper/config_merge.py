# -*- coding: utf-8 -*-
"""更新时合并配置：**新版配置做底，把使用者已经设过的值填回去**。

使用者 2026-10-10：升级不能只留旧配置——新版可能加了参数，旧配置里没有，用起来就缺东西；
要换成新配置，但他自己调过的值不能丢。所以合并规则是：

- **新版有、旧的没有 → 补上**（新参数、新的英雄、新的技能条目）；
- **两边都有 → 用旧的**（使用者调过的值不变）；
- **只有旧的有 → 留着**（使用者自己加的东西不删）；
- **「说明」文字 → 用新版的**（说明是文档，随版本更新）；
- **列表**：技能优先级与合成优先级这类「顺序表」保留旧顺序、把新版多出来的条目追加到末尾；
  其余列表（难度层数等）用旧的整个列表。

只补、不改、不删使用者的值，所以合并出来的配置不会比旧配置更容易被校验拒绝；校验的权威仍是
`config.py`。读写保留原文件的换行风格（CRLF 或 LF）与结尾换行。
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

#: 值是「顺序表」的键：旧顺序在前，新版多出来的追加到后面。
ORDERED_LIST_KEYS = frozenset({"技能优先级", "合成优先级", "僵局合成顺序"})
_MUST_HAVE = "★"
_SKILL = re.compile(r"^★?(?P<key>.+)$")


def _is_doc_key(key: str) -> bool:
    return key == "说明" or key.startswith("_说明")


def _identity(item) -> str:
    """技能条目的身份：去掉必抢标记。`★甲_乙` 与 `甲_乙` 是同一个技能。"""
    if isinstance(item, str):
        m = _SKILL.match(item)
        return m.group("key") if m else item
    return json.dumps(item, ensure_ascii=False, sort_keys=True)


def merge_lists(old: list, new: list) -> list:
    """顺序表：旧的原样在前，新版里旧的没有的条目按新版顺序追加。"""
    seen = {_identity(x) for x in old}
    return list(old) + [copy.deepcopy(x) for x in new if _identity(x) not in seen]


def merge_value(new, old, key: str = ""):
    if _is_doc_key(key):
        return copy.deepcopy(new)
    if key == "英雄" and isinstance(new, dict) and isinstance(old, dict):
        # 逐英雄的合成规则：**没列出的英雄 = 整组用默认值**，所以新版多出来的英雄不补
        # （补了就把「按默认」变成了「按那份模板里的值」）；列了的英雄补上缺的字段。
        return {
            hero: merge_dict(new[hero], rule) if isinstance(rule, dict) and isinstance(new.get(hero), dict)
            else copy.deepcopy(rule)
            for hero, rule in old.items()
        }
    if isinstance(new, dict) and isinstance(old, dict):
        return merge_dict(new, old)
    if isinstance(new, list) and isinstance(old, list) and key in ORDERED_LIST_KEYS:
        return merge_lists(old, new)
    return copy.deepcopy(old)


def merge_dict(new: dict, old: dict) -> dict:
    """以新版的键顺序为准，旧版独有的键追加在后面。"""
    merged = {}
    for key, new_value in new.items():
        merged[key] = merge_value(new_value, old[key], key) if key in old else copy.deepcopy(new_value)
    for key, old_value in old.items():
        if key not in merged:
            merged[key] = copy.deepcopy(old_value)
    return merged


# ------------------------------------------------------------------ 文件

def _read(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    return json.loads(raw.decode("utf-8-sig")), newline


def _write(path: Path, data: dict, newline: str) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if newline == "\r\n":
        text = text.replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))


def merge_file(new_path: Path, old_path: Path, out_path: Path) -> None:
    new, _ = _read(new_path)
    old, newline = _read(old_path)
    _write(out_path, merge_dict(new, old), newline)


def merge_config_dir(live_config: Path, staging_config: Path) -> list[str]:
    """把暂存里的新版 `config/` 就地改成「新版为底 + 旧值填回」，返回做了什么（给日志）。

    - `用户设置.json`、`runtime.json`：与旧的合并；旧的没有就保留新版。
    - `方案/<角色>/*.json`：**只处理使用者已有的方案**——有同名新版方案就用它当底，没有就用
      同角色的「默认方案」当底（补上新版多出来的字段与技能）；使用者没有的新版方案不加
      （他可能是特意删掉的）。
    - 其余文件（`regions.json` 等程序数据）原样用新版。
    - `授权.json`、每日进度等暂存里本来就没有的文件，不会被碰。
    """
    live_config, staging_config = Path(live_config), Path(staging_config)
    notes: list[str] = []
    for name in ("用户设置.json", "runtime.json"):
        new_path, old_path = staging_config / name, live_config / name
        if new_path.is_file() and old_path.is_file():
            merge_file(new_path, old_path, new_path)
            notes.append(f"{name}：已合并（旧值保留，新参数补上）")

    plans_new, plans_old = staging_config / "方案", live_config / "方案"
    if plans_new.is_dir() and plans_old.is_dir():
        for role_dir in sorted(p for p in plans_old.iterdir() if p.is_dir()):
            staging_role = plans_new / role_dir.name
            staging_role.mkdir(parents=True, exist_ok=True)
            # 先读进内存：下面会就地覆盖同名文件，默认方案自己也可能被覆盖
            templates = {p.name: p.read_bytes() for p in staging_role.glob("*.json")}
            for old_plan in sorted(role_dir.glob("*.json")):
                template_bytes = templates.get(old_plan.name) or templates.get("默认方案.json")
                if template_bytes is None:
                    continue  # 新版没有任何模板可参照：旧的原样留在原处
                new = json.loads(template_bytes.decode("utf-8-sig"))
                old, newline = _read(old_plan)
                _write(staging_role / old_plan.name, merge_dict(new, old), newline)
                notes.append(f"方案/{role_dir.name}/{old_plan.name}：已合并")
            # 使用者没有的新版方案不加
            kept = {p.name for p in role_dir.glob("*.json")}
            for p in staging_role.glob("*.json"):
                if p.name not in kept:
                    p.unlink()
    return notes
