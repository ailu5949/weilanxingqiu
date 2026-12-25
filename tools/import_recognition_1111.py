# -*- coding: utf-8 -*-
"""从11月11日留档补死骑、普通洛基和特殊洛基；保留可复现裁框。"""
from pathlib import Path
import json
from io import BytesIO

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.star_detector import StarDetector, _to_gray
from wechat_helper.loki_detector import copy_source_region

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图/洛基补充1111"
# 文件、右侧、格位、身份、已知星级；不把固定底座形象当棋盘英雄取材。
SAMPLES = [
    ("ScreenShot_2026-11-11_085737_917.png", True, 8, "死亡骑士", 2),
    ("ScreenShot_2026-11-11_085719_412.png", True, 7, "死亡骑士", 2),
    ("ScreenShot_2026-11-11_085719_412.png", True, 8, "死亡骑士", 2),
    ("20261111_125833_星级认不出.png", True, 10, "洛基", 1),
    ("20261111_143649_英雄认不出.png", True, 9, "洛基", 1),
    ("20261111_125833_星级认不出.png", True, 12, "幻洛基", 1),
    ("20261111_132632_星级认不出.png", True, 12, "幻洛基", 1),
    ("20261111_143649_英雄认不出.png", True, 12, "幻洛基", 1),
    ("ScreenShot_2026-11-11_085719_412.png", True, 12, "幻洛基", 1),
    ("20261111_131209_英雄认不出.png", False, 7, "洛基", 3),
    ("20261111_131209_英雄认不出.png", False, 9, "洛基", 1),
    ("20261111_135704_英雄认不出.png", False, 7, "洛基", 1),
    ("20261111_143649_英雄认不出.png", False, 6, "洛基", 2),
]


def _write(path: Path, content: bytes) -> None:
    """相同内容不重写，新内容完整生成后再替换，避免读到半张PNG。"""
    if path.exists() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _save(image: Image.Image, path: Path, *, optimize: bool = False) -> None:
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=optimize)
    _write(path, buffer.getvalue())


def main() -> None:
    detector = StarDetector.build()
    manifest_path = ROOT / "config/星级模板取材.json"
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = [e for e in entries if "洛基补充1111/星级取材/" not in e["取材截图"]]
    runtime = {}
    records = []
    for name, mirrored, index, hero, star in SAMPLES:
        with Image.open(SOURCE / name) as source:
            image = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        if detector.estimate_offset(_to_gray(image), mirrored=mirrored) is None:
            raise ValueError(f"取材对齐失败：{name}")
        region = copy_source_region(mirrored=mirrored) if index == 12 else slot_region_for(index, mirrored=mirrored)
        left, top, right, bottom = region.to_pixels(*image.size)
        box = (left - 2, top - 12, right + 2, bottom - 10)
        facing = "朝左" if mirrored else "朝右"
        # 特殊形态归洛基目录供公共库沿用洛基，而模板身份独立命名，避免当成普通洛基。
        folder = "洛基" if hero == "幻洛基" else hero
        sprite = ROOT / "英雄" / folder / f"补充1111_{name[:16]}_{index}" / f"{hero}_{star}星_{facing}.png"
        _save(image.crop(box), sprite)
        if name not in runtime:
            runtime[name] = Image.new("RGB", image.size)
        # 两侧都保留：取材和运行时对齐可以使用另一侧的真实台座证据。
        board_box = (70, 550, 530, 900)
        runtime[name].paste(image.crop(board_box), board_box[:2])
        relative = (SOURCE / "星级取材" / name).relative_to(ROOT).as_posix()
        entry = {"英雄": hero, "星级": star, "朝向": facing, "取材截图": relative, "格位": index, "镜像": mirrored}
        if index == 12:
            entry["区域"] = {"x": region.x, "y": region.y, "width": region.width, "height": region.height}
        entries.append(entry)
        records.append({"文件": sprite.relative_to(ROOT).as_posix(), "来源": name, "格位": index, "镜像": mirrored, "身份": hero, "星级": star, "裁框": box})
    for name, image in runtime.items():
        path = SOURCE / "星级取材" / name
        _save(image, path, optimize=True)
    _write(manifest_path, (json.dumps(entries, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _write(SOURCE / "取材记录.json", (json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
