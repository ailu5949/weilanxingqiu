from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class HeroTemplate:
    hero_name: str
    star_level: int
    direction: str


@dataclass(frozen=True)
class HeroAsset:
    path: Path
    is_single_cell: bool


class AssetCatalog:
    _hero_pattern = re.compile(r"^(?P<hero>.+)_(?P<star>[1-4])星_(?P<direction>朝左|朝右)\.png$")

    def __init__(self, hero_root: Path):
        self.hero_root = hero_root
        self.hero_templates: dict[HeroTemplate, HeroAsset] = {}
        self.board_references: list[Path] = []
        self._scan()

    def _scan(self) -> None:
        if not self.hero_root.exists():
            return
        for path in self.hero_root.rglob("*.png"):
            if "棋盘+英雄" in path.parts:
                self.board_references.append(path)
                continue
            match = self._hero_pattern.match(path.name)
            if not match:
                continue
            template = HeroTemplate(
                hero_name=match.group("hero"),
                star_level=int(match.group("star")),
                direction=match.group("direction"),
            )
            self.hero_templates[template] = HeroAsset(path=path, is_single_cell=True)
