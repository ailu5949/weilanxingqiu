import tempfile
import unittest
from pathlib import Path

from wechat_helper.assets.catalog import AssetCatalog, HeroTemplate


class AssetCatalogTests(unittest.TestCase):
    def test_indexes_single_cell_hero_templates_by_hero_star_and_direction(self):
        catalog = AssetCatalog(Path("英雄"))

        template = catalog.hero_templates[HeroTemplate("暴风", 1, "朝左")]

        self.assertEqual(template.path.name, "暴风_1星_朝左.png")
        self.assertTrue(template.is_single_cell)

    def test_does_not_treat_board_screenshots_as_single_cell_templates(self):
        catalog = AssetCatalog(Path("英雄"))

        board_paths = catalog.board_references

        self.assertTrue(board_paths)
        self.assertTrue(all("棋盘+英雄" in path.parts for path in board_paths))

    def test_keeps_incomplete_template_set_without_failing(self):
        """素材不全时只收录已有文件，不报错也不臆造缺失项。

        用临时目录构造「只有朝右、缺朝左」的素材，而不是断言真实素材目录
        当前恰好缺哪一张——后者会随用户补图而失效。
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            hero_dir = Path(tmp_dir) / "雪姬"
            hero_dir.mkdir()
            (hero_dir / "雪姬_2星_朝右.png").touch()

            catalog = AssetCatalog(Path(tmp_dir))

            self.assertIn(HeroTemplate("雪姬", 2, "朝右"), catalog.hero_templates)
            self.assertNotIn(HeroTemplate("雪姬", 2, "朝左"), catalog.hero_templates)


if __name__ == "__main__":
    unittest.main()


class 皮肤子目录Tests(unittest.TestCase):
    """一个英雄可以有多套皮肤，每套一个子目录：`英雄/{英雄}/{皮肤}/`。

    **层级只能是「英雄在前、皮肤在后」。** `英雄/` 的一级子目录名就是
    `game_catalog.heroes()` 的权威——界面的英雄列表、方案里逐英雄那四项设置、
    `--check` 全靠它。皮肤放第一层的话，「圣诞老人」会被当成一个英雄列进配置界面。

    没有皮肤的英雄保持现状（文件直接放在英雄目录下），**一个文件都不用挪**。
    """

    def _素材(self, tmp_dir: str) -> Path:
        root = Path(tmp_dir)
        (root / "剑仙").mkdir()
        (root / "剑仙" / "剑仙_1星_朝左.png").touch()  # 没皮肤：原样放在英雄目录下
        (root / "海王" / "圣诞老人").mkdir(parents=True)
        (root / "海王" / "圣诞老人" / "海王_1星_朝左.png").touch()
        (root / "海王" / "默认").mkdir(parents=True)
        (root / "海王" / "默认" / "海王_1星_朝左.png").touch()
        return root

    def test_两套皮肤各自索引_不互相覆盖(self):
        """**这一条是防静默失效的**：`hero_templates` 原先按 (英雄,星级,朝向)
        做键，两套皮肤会撞成一条，后扫到的把先扫到的顶掉——`--check` 报的模板
        数会少，而少了哪一张完全看不出来。
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            catalog = AssetCatalog(self._素材(tmp_dir))

            self.assertIn(HeroTemplate("海王", 1, "朝左", "圣诞老人"), catalog.hero_templates)
            self.assertIn(HeroTemplate("海王", 1, "朝左", "默认"), catalog.hero_templates)

    def test_没有皮肤的英雄皮肤名为空(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            catalog = AssetCatalog(self._素材(tmp_dir))

            self.assertIn(HeroTemplate("剑仙", 1, "朝左"), catalog.hero_templates)

    def test_皮肤名不会被当成英雄(self):
        from wechat_helper.game_catalog import heroes

        with tempfile.TemporaryDirectory() as tmp_dir:
            名单 = heroes(asset_root=self._素材(tmp_dir))

            self.assertEqual(("剑仙", "海王"), 名单)
