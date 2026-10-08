# -*- coding: utf-8 -*-
"""`tools/verify.py` 的 `--skip-corpus`：五个整库扫描类测试要真的被跳过。"""
import unittest

from tools.verify import CORPUS_CLASSES, without_corpus


class 跳过整库扫描Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = unittest.defaultTestLoader.discover("tests")

    def test_每个整库扫描类都真的有测试可跳(self):
        """改了类名而这里没跟着改，`--skip-corpus` 就悄悄什么都不跳了。"""
        ids = [t.id() for t in self._flat(self.suite)]
        for 类 in CORPUS_CLASSES:
            with self.subTest(类=类):
                self.assertTrue(any(i.removeprefix("tests.").startswith(类) for i in ids))

    def test_跳过之后其余测试原样保留(self):
        全 = self.suite.countTestCases()
        剩 = without_corpus(self.suite).countTestCases()
        self.assertLess(剩, 全)
        self.assertGreater(剩, 全 - 100)  # 只去掉那五个类，不是大半个套件

    @classmethod
    def _flat(cls, suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from cls._flat(item)
            else:
                yield item


if __name__ == "__main__":
    unittest.main()
