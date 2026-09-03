from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class HeroTemplate:
    hero_name: str
    star_level: int
    direction: str
    #: 皮肤名 = `英雄/{英雄}/{皮肤}/` 里那一层目录名；没穿皮肤（文件直接放在
    #: 英雄目录下）时为空串。
    #:
    #: **它必须进键，否则两套皮肤会撞成一条**——后扫到的把先扫到的顶掉，
    #: `--check` 报的模板数会少，而少了哪一张完全看不出来。
    skin: str = ""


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
                skin=self._skin_of(path),
            )
            self.hero_templates[template] = HeroAsset(path=path, is_single_cell=True)

    def _skin_of(self, path: Path) -> str:
        """`英雄/{英雄}/{皮肤}/xxx.png` → 皮肤名；`英雄/{英雄}/xxx.png` → 空串。

        **只认「英雄下面正好一层」**：再深就不是皮肤了，取最靠近文件的那一层
        没有意义，取最靠近英雄的那一层又会把更深的目录悄悄并进来。层级本身
        就是契约，与文件名一样（「命名即契约」，见 `HeroDetector.build`）。
        """
        相对 = path.relative_to(self.hero_root).parts
        return 相对[1] if len(相对) == 3 else ""
