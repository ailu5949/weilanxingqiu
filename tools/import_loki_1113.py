"""按用户标注导入右侧第8、11位二星幻洛基，不修改识别阈值。"""
from pathlib import Path
import json

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.star_detector import StarDetector, _to_gray


def main():
    root = Path(__file__).resolve().parents[1]
    relative = Path("用户游戏截图/洛基补充1113/ScreenShot_2026-11-13_153320_366.png")
    with Image.open(root / relative) as source:
        image = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
    assert StarDetector.build().estimate_offset(_to_gray(image), mirrored=True) is not None
    manifest = root / "config/星级模板取材.json"
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    entries = [e for e in entries if "洛基补充1113/" not in e["取材截图"]]
    reduced = Image.new("RGB", image.size)
    reduced.paste(image.crop((70, 550, 530, 900)), (70, 550))
    runtime = relative.parent / "星级取材" / relative.name
    (root / runtime).parent.mkdir(parents=True, exist_ok=True)
    reduced.save(root / runtime, optimize=True)
    records = []
    for index in (7, 10):
        a, b, c, d = slot_region_for(index, mirrored=True).to_pixels(*image.size)
        box = (a - 2, b - 12, c + 2, d - 10)
        sprite = Path(f"英雄/洛基/补充1113_{index}/幻洛基_2星_朝左.png")
        (root / sprite).parent.mkdir(parents=True, exist_ok=True)
        image.crop(box).save(root / sprite)
        entries.append({"英雄": "幻洛基", "星级": 2, "朝向": "朝左", "取材截图": runtime.as_posix(), "格位": index, "镜像": True})
        records.append({"用户格号": index + 1, "代码下标": index, "身份": "幻洛基", "星级": 2, "裁框": box, "文件": sprite.as_posix()})
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / relative.parent / "取材记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
