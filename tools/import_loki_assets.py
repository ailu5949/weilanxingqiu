# -*- coding: utf-8 -*-
"""从已归档的 2026-11-04 截图复现洛基与绿圈素材。

只写本批次的变体目录，不覆盖已有英雄模板。执行：
python -m tools.import_loki_assets
"""
from pathlib import Path
import json

from PIL import Image

from wechat_helper.board_detector import slot_region_for
from wechat_helper.config import load_regions_config
from wechat_helper.star_detector import StarDetector, _to_gray
from wechat_helper.upgrade_detector import CARD_REGION_NAMES

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "用户游戏截图" / "洛基雷神1104"

# 截图的排序索引、卡位、实际标题、英雄。索引仅用于生成，落盘记录完整文件名。
CARDS = [
    (3, 0, "神域羁绊", "洛基"), (3, 2, "契约连接", "洛基"),
    (4, 0, "命运恩泽", "洛基"), (5, 1, "雷鸣不绝", "雷神"),
    (5, 2, "命运时钟", "洛基"), (6, 0, "屏障扩散", "洛基"),
    (8, 0, "诡计之神", "洛基"), (30, 1, "诡术赠礼", "洛基"),
]

# 截图、右侧棋盘、格位、英雄、星级。朝向依仓库约定：左盘朝右。
SPRITES = [
    (17, False, 5, "洛基", 1), (12, False, 4, "洛基", 2),
    (29, False, 6, "洛基", 3), (35, False, 10, "洛基", 4),
    (12, False, 8, "雷神", 1), (12, False, 6, "雷神", 2),
    (35, False, 9, "雷神", 1),
    (12, True, 5, "雷神", 2),
    (12, False, 5, "妲己", 1), (17, True, 9, "妲己", 2),
    (17, True, 6, "妲己", 3),
    (12, True, 10, "死亡骑士", 1), (12, False, 9, "死亡骑士", 3),
    (34, True, 7, "死亡骑士", 1),
    (35, False, 6, "雷神", 2),
]


def main() -> None:
    files = [SOURCE / name for name in json.loads((SOURCE / "帧索引.json").read_text(encoding="utf-8"))]
    if len(files) != 39:
        raise ValueError("帧索引须保留 39 张原始截图的编号；只需保存实际参与取材的图片")
    regions = load_regions_config()
    star_detector = StarDetector.build()
    records = []

    def frame(number: int) -> Image.Image:
        with Image.open(files[number]) as source:
            return source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)

    for number, index, skill, hero in CARDS:
        image = frame(number)
        crop = image.crop(regions[CARD_REGION_NAMES[index]].to_pixels(*image.size))
        path = ROOT / "技能" / "提取卡片" / hero / f"{skill}_{hero}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(path)
        records.append({"文件": path.relative_to(ROOT).as_posix(), "取材截图": files[number].name, "卡位": index})

    manifest_path = ROOT / "config" / "星级模板取材.json"
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    # 本批取材可重复生成。原始整帧只用于开发回归，不作为运行依赖进入安装包。
    entries = [entry for entry in entries if "洛基雷神1104/" not in entry["取材截图"]]
    runtime_sources = {}
    for number, mirrored, index, hero, star in SPRITES:
        image = frame(number)
        left, top, right, bottom = slot_region_for(index, mirrored=mirrored).to_pixels(*image.size)
        # 只裁英雄身体，避开台座和下方邻居；4 星身体更高，保留变身外形。
        crop_box = (left - 2, top - (16 if star == 4 else 12), right + 2, bottom - (6 if star == 4 else 10))
        facing = "朝左" if mirrored else "朝右"
        path = ROOT / "英雄" / hero / f"绿圈1104_{number}_{index}" / f"{hero}_{star}星_{facing}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        image.crop(crop_box).save(path)
        if star_detector.estimate_offset(_to_gray(image), mirrored=mirrored) is None:
            raise ValueError(f"星级取材整盘定位失败：{files[number].name}，镜像={mirrored}")
        if number not in runtime_sources:
            # 保留全部棋盘格及对齐锚点的像素与坐标，清掉运行中从不读取的页头、战场和底栏。
            runtime_sources[number] = Image.new("RGB", image.size)
        board_box = (360, 550, 530, 900) if mirrored else (70, 550, 237, 900)
        runtime_sources[number].paste(image.crop(board_box), board_box[:2])
        runtime_path = SOURCE / "星级取材" / files[number].name
        source = runtime_path.relative_to(ROOT).as_posix()
        entry = {"英雄": hero, "星级": star, "朝向": facing, "取材截图": source, "格位": index, "镜像": mirrored}
        if entry not in entries:
            entries.append(entry)
        records.append({"文件": path.relative_to(ROOT).as_posix(), "取材截图": files[number].name, "格位": index, "镜像": mirrored, "裁框": crop_box})
    for number, image in runtime_sources.items():
        path = SOURCE / "星级取材" / files[number].name
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, optimize=True)
    manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (SOURCE / "取材记录.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
