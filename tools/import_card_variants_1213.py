"""把 12-13 留档里已验证的技能卡动画姿态写成变体（技能/提取卡片变体）。"""
import pickle, sys
from pathlib import Path
from PIL import Image
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wechat_helper.config import load_regions_config
from wechat_helper.upgrade_detector import CARD_REGION_NAMES

SOURCE = ROOT / "用户游戏截图" / "技能卡补充1213"
LIST = SOURCE / "变体清单.json"

def main(pkl: str | None = None) -> None:
    import json
    if pkl:
        items = pickle.load(open(pkl, "rb"))
        LIST.write_text(json.dumps([list(i) for i in items], ensure_ascii=False, indent=1), encoding="utf-8")
    items = json.loads(LIST.read_text(encoding="utf-8"))
    regions = load_regions_config()
    for _i, stem, pos, label in items:
        skill, hero = label.rsplit("_", 1)
        with Image.open(SOURCE / f"{stem}.png") as src:
            frame = src.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        crop = frame.crop(regions[CARD_REGION_NAMES[pos]].to_pixels(*frame.size))
        t = stem.split("_")[1]
        target = ROOT / "技能" / "提取卡片变体" / hero / f"{skill}_{hero}_1213_{t}_{pos}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        crop.save(target)
        print(target.relative_to(ROOT))

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
