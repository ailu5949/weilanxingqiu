# -*- coding: utf-8 -*-
"""打包素材清单必须盖住程序**实际读过**的每一个文件。

## 这条测试防的是什么

打包版漏一张素材的表现是「某个页面永远认不出」——程序照跑、日志安静，只有
实机才发现。与「配了没有卡片模板的技能」「配了没有字模的难度层」是同一种静默
失效，而那两类都已经有测试守着了，这一类没理由没有。

**日后有人加一个新识别器、新素材而没重新生成清单，这条会红**，而不是等打包版
发到朋友手里才发现。

## 权威是「跑一遍装配，看它开了哪些文件」

不是手抄的名单。`AutomationRunner.build()` 会把全部模板建起来，所以它读过的
集合定义上就是运行时需要的。两种读法都要拦（`open()` 与 `np.fromfile`），
理由见 `tools/asset_manifest` 的模块说明。

## 副作用说明

`sys.addaudithook` 装上就摘不掉，`numpy.fromfile` 也被包了一层——两者在本进程
里会一直存在。都用 `recording` 开关关成一次布尔判断，不会拖慢别的用例。
"""
from __future__ import annotations

import unittest

from tools.asset_manifest import (
    DIRECTORY_RULES,
    PROJECT_ROOT,
    collect_opened_assets,
    covered_by_directory_rule,
    load_manifest,
)


class 清单盖得住实际读过的文件Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 装配一次要几秒（几百张 PNG 建成模板），全类共用这一次结果。
        cls.opened = collect_opened_assets()
        cls.listed = load_manifest()

    def test_装配确实读到了素材(self):
        """先证明这条测试自己是有效的——收集不到文件的话下面全是假绿。"""
        self.assertGreater(len(self.opened), 20)

    def test_每个读过的文件都在清单或目录规则里(self):
        漏掉 = sorted(
            relative
            for relative in self.opened
            if relative not in self.listed and not covered_by_directory_rule(relative)
        )

        self.assertEqual(
            漏掉,
            [],
            msg=(
                "这些文件运行时会读，但打包清单里没有——"
                "跑一次 `python -m tools.asset_manifest --写清单` 重新生成：\n"
                + "\n".join(漏掉)
            ),
        )

    def test_清单里的文件都还在(self):
        """素材改名／挪位置之后清单会指向不存在的文件，打包时才报错就晚了。"""
        不存在 = sorted(
            relative for relative in self.listed if not (PROJECT_ROOT / relative).is_file()
        )

        self.assertEqual(不存在, [], msg=f"清单指向不存在的文件：{不存在}")

    def test_目录规则指向的目录都还在(self):
        缺目录 = sorted(
            rule for rule in DIRECTORY_RULES if not (PROJECT_ROOT / rule).is_dir()
        )

        self.assertEqual(缺目录, [], msg=f"目录规则指向不存在的目录：{缺目录}")


if __name__ == "__main__":
    unittest.main()
