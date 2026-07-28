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
