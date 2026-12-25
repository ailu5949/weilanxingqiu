# -*- coding: utf-8 -*-
"""从 12 月 13 日留档整帧补 6 个新技能的卡片模板（白蛇 3、孙悟空 3）；加 --更新优先级 才改各方案。

py -3.11 -X utf8 -m tools.import_skill_cards_1213 --更新优先级
只读 `用户游戏截图/技能卡补充1213/` 的固定快照，不读运行中的 cache（那里有滚动上限，会被挤掉），
不覆盖已有卡片，不调识别阈值。优先级只在对应英雄那一组的末尾插入缺失项，旧顺序不动。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.policy.skill_policy import split_skill_entry
from wechat_helper.upgrade_detector import CARD_REGION_NAMES

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图" / "技能卡补充1213"
#: (整帧时刻, 卡位 0 左 1 中 2 右, 技能, 英雄)。每个技能取一张完整稳定的卡；同技能的其余帧留作验证。
CARDS = (
    ("122324", 2, "推波助澜", "白蛇"),
    ("122359", 0, "斩草除根", "白蛇"),
    ("130257", 2, "见血封喉", "白蛇"),
    ("122650", 1, "风卷残云", "孙悟空"),
    ("125232", 0, "乱点天宫", "孙悟空"),
    ("125825", 0, "无处遁形", "孙悟空"),
)


def update_priorities() -> list[dict]:
    new = [f"{skill}_{hero}" for _t, _i, skill, hero in CARDS]
    records = []
    for path in sorted((ROOT / "config" / "方案").rglob("*.json")):
        original = path.read_bytes()
        text = original.decode("utf-8-sig")
        data = json.loads(text)
        before = data["技能优先级"]
        known = {split_skill_entry(e)[0] for e in before}
        after = list(before)
        missing = [key for key in new if key not in known]
        for key in missing:
            hero = key.rsplit("_", 1)[1]
            idx = [i for i, e in enumerate(after) if split_skill_entry(e)[0].rsplit("_", 1)[1] == hero]
            after.insert(idx[-1] + 1 if idx else len(after), key)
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
            raise RuntimeError(f"方案在读取后被修改，停止写入：{path}")
        encoded = updated.encode("utf-8")
        if original.startswith(b"\xef\xbb\xbf"):
            encoded = b"\xef\xbb\xbf" + encoded
        path.write_bytes(encoded)
        records.append({"方案": path.relative_to(ROOT).as_posix(), "新增": missing})
    if records:
        (SOURCE / "方案插入记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--更新优先级", action="store_true")
    args = parser.parse_args()
    regions = load_regions_config()
    records = []
    for time, index, skill, hero in CARDS:
        source = f"20261213_{time}_技能卡认不出.png"
        with Image.open(SOURCE / source) as src:
            frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        box = regions[CARD_REGION_NAMES[index]].to_pixels(*frame.size)
        target = ROOT / "技能" / "提取卡片" / hero / f"{skill}_{hero}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        crop = frame.crop(box)
        if target.exists():
            with Image.open(target) as old:
                if old.convert("RGB").tobytes() != crop.tobytes():
                    raise ValueError(f"目标已存在且像素不同，不覆盖：{target}")
        else:
            crop.save(target)
        records.append({"模板": target.relative_to(ROOT).as_posix(), "截图": source, "卡位": index,
                        "归一化尺寸": [598, 1116], "裁框": box})
    (SOURCE / "取材记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"卡片：新增技能 {len(CARDS)}。")
    if args.更新优先级:
        for record in update_priorities():
            print(f"{record['方案']}：插入 {len(record['新增'])} 项")


if __name__ == "__main__":
    main()
