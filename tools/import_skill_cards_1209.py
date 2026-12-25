# -*- coding: utf-8 -*-
"""从固定快照重建 12 月 9 日卡片；加 --更新优先级 才更新各方案的技能数组。

py -3.11 -X utf8 -m tools.import_skill_cards_1209 --更新优先级
不读运行中的 cache，不覆盖旧卡片，不调整识别阈值。优先级只插入缺失项。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.policy.skill_policy import split_skill_entry
from wechat_helper.upgrade_detector import CARD_REGION_NAMES

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图" / "技能卡补充1209"
CARDS = (
    ("042952", 2, "出神入化", False),
    ("051442", 0, "白蛇吐信", True),
    ("042949", 0, "汹涌而至", True),
    ("044235", 2, "真身显露", True),
    ("051321", 2, "身形渐长", True),
    ("051418", 0, "蜿蜒伸展", True),
    ("051434", 2, "与日俱增", True),
    ("060128", 2, "毒气攻心", True),
)


def update_priorities() -> list[dict]:
    truth = json.loads((SOURCE / "逐卡真值.json").read_text(encoding="utf-8"))
    observed = list(dict.fromkeys(key for entry in truth for key in entry["卡片"]))
    records = []
    for path in sorted((ROOT / "config" / "方案").rglob("*.json")):
        # 写前重读；只替换数组所在原文，说明及其他字段连空白都保持原样。
        original = path.read_bytes()
        text = original.decode("utf-8-sig")
        data = json.loads(text)
        before = data["技能优先级"]
        after = list(before)
        missing = [key for key in observed if key not in {split_skill_entry(e)[0] for e in before}]
        for key in missing:
            hero = key.rsplit("_", 1)[1]
            indexes = [i for i, entry in enumerate(after) if split_skill_entry(entry)[0].rsplit("_", 1)[1] == hero]
            after.insert(indexes[-1] + 1 if indexes else len(after), key)
        if not missing:
            continue
        match = re.search(r'("技能优先级"\s*:\s*)\[[\s\S]*?\]', text)
        if match is None:
            raise ValueError(f"找不到技能数组：{path}")
        newline = "\r\n" if b"\r\n" in original else "\n"
        array = json.dumps(after, ensure_ascii=False, indent=2).replace("\n", newline + "  ")
        updated = text[:match.start()] + match.group(1) + array + text[match.end():]
        verified = json.loads(updated)
        assert {k: v for k, v in verified.items() if k != "技能优先级"} == {k: v for k, v in data.items() if k != "技能优先级"}
        assert [e for e in after if e not in missing] == before
        if path.read_bytes() != original:
            raise RuntimeError(f"方案在读取后被其他进程修改，停止写入：{path}")
        encoded = updated.encode("utf-8")
        if original.startswith(b"\xef\xbb\xbf"):
            encoded = b"\xef\xbb\xbf" + encoded
        path.write_bytes(encoded)
        records.append({"方案": path.relative_to(ROOT).as_posix(), "新增": missing, "原顺序": before, "新顺序": after,
                        "其他字段SHA256": hashlib.sha256(json.dumps({k: v for k, v in data.items() if k != "技能优先级"}, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()})
    if records:
        (SOURCE / "方案插入记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--更新优先级", action="store_true")
    args = parser.parse_args()
    regions = load_regions_config()
    records = []
    for time, index, skill, variant in CARDS:
        source = f"20261209_{time}_技能卡认不出.png"
        with Image.open(SOURCE / source) as src:
            frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        box = regions[CARD_REGION_NAMES[index]].to_pixels(*frame.size)
        directory = "提取卡片变体" if variant else "提取卡片"
        suffix = f"_1209_{time}_{index}" if variant else ""
        target = ROOT / "技能" / directory / "白蛇" / f"{skill}_白蛇{suffix}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        crop = frame.crop(box)
        if target.exists():
            with Image.open(target) as old:
                if old.convert("RGB").tobytes() != crop.tobytes():
                    raise ValueError(f"目标已存在且像素不同，不覆盖：{target}")
        else:
            crop.save(target)
        records.append({"模板": target.relative_to(ROOT).as_posix(), "截图": source, "卡位": index, "归一化尺寸": [598, 1116], "裁框": box})
    (SOURCE / "取材记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"卡片：新增技能 1，已有技能变体 7；取材整帧 {len(CARDS)} 张。")
    if args.更新优先级:
        for record in update_priorities():
            print(f"{record['方案']}：插入 {len(record['新增'])} 项")


if __name__ == "__main__":
    main()
