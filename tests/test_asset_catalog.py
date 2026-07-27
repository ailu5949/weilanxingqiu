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
        catalog = AssetCatalog(Path("英雄"))

        self.assertIn(HeroTemplate("冰姬", 2, "朝右"), catalog.hero_templates)
        self.assertNotIn(HeroTemplate("冰姬", 2, "朝左"), catalog.hero_templates)


if __name__ == "__main__":
    unittest.main()
