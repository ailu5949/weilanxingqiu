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
    DIRECTORY_RULE_EXCEPTIONS,
    DIRECTORY_RULES,
    LAZY_DIRECTORY_RULES,
    PROJECT_ROOT,
    collect_opened_assets,
    covered_by_directory_rule,
    files_under_directory_rules,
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


class 目录规则不许夹带Tests(unittest.TestCase):
    """整份带走的目录里，**每一个文件都得真的被读过**。

    ## 由来（2026-08-17）

    使用者要求「打包时只保留用到的素材，训练用的截图一律不放进构建产物」。查下来
    `DIRECTORY_RULES` 保守过头了：`状态/` 10 张只读 3 张、`英雄/棋盘+英雄/` 9 张
    只读 7 张，另外两个截图目录也各夹带几张，合计约 **8 MB** 从来没被打开过。

    ## 「没读过」这个判断在哪成立、在哪不成立

    审计只看得见**装配时**读的文件，而且读取集**与配置无关**——实测把指定好友招募、
    队员路线、杂项任务、日常任务逐个打开各装配一遍，四个变体读到的都是同一批 268 个
    文件，一个不差（`AutomationRunner.build()` 无条件建全部识别器）。所以不必穷举
    配置组合；曾经写过一版「多配置取并集」，量下来并集恒等于单跑，那是**假的安全感**，
    已经删掉。

    **真正看不见的是运行中按需打开的那一类。** `好友/` 的名字模板由
    `invite_dialog_detector`（第 171 行）在**匹配那一刻**才 `Image.open`，而且只开
    配置里那一个名字，于是审计报这个目录读 0 次。照那个结果删掉，「指定好友招募」
    当场失效；只带配置里那一个也不行，使用者换个好友就得重新打包。这类目录登记在
    `LAZY_DIRECTORY_RULES` 里，本测试**跳过它们**——对它们来说「没读过」是常态，
    不是浪费。

    ## 例外怎么处理

    目录规则里混着开发资料（取材图、待标注的参考图）时，把那条路径写进
    `DIRECTORY_RULE_EXCEPTIONS` **把它从目录规则里摘出来**——摘出来之后它并不是
    「一律不带」，而是**回到按实际读取逐个列出**：`英雄/棋盘+英雄/` 读到的那 7 张
    照样进清单，没读的 2 张不进。所以例外**不会**误删正在用的东西。
    """

    @classmethod
    def setUpClass(cls):
        cls.opened = collect_opened_assets()

    def test_目录规则下没有一个从没被读过的文件(self):
        夹带 = sorted(f for f in files_under_directory_rules() if f not in self.opened)

        self.assertEqual(
            夹带,
            [],
            msg=(
                "这些文件会被整份带进安装包，但装配跑一遍没有任何代码读过它们。\n"
                "三条出路，按可取程度排：把它们从素材目录挪走；写进 "
                "DIRECTORY_RULE_EXCEPTIONS 并说明理由（那之后它们改为按实际读取"
                "逐个列出）；确认它是运行中才按需打开的，登记进 LAZY_DIRECTORY_RULES：\n"
                + "\n".join(夹带)
            ),
        )

    def test_懒加载目录必须真的是目录规则的一员(self):
        """写在规则外面的豁免一个字都不起作用，而它看上去像是起作用的。"""
        游离 = sorted(r for r in LAZY_DIRECTORY_RULES if r not in DIRECTORY_RULES)

        self.assertEqual(游离, [], msg=f"这些懒加载目录不在 DIRECTORY_RULES 里：{游离}")

    def test_懒加载豁免不许被顺手扩大(self):
        """**这条挡的是「测试红了就把目录塞进豁免名单」。**

        豁免等于放弃对那个目录的全部体检，所以每加一条都必须先证明它真的是运行中
        才读的（像 `好友/` 那样指得出是哪一行代码在匹配时打开的）。写死名单是为了
        让「又加了一条」这件事必须经过一次有意识的修改，而不是顺手绕过。
        """
        self.assertEqual(("好友",), LAZY_DIRECTORY_RULES)

    def test_打包脚本必须走同一个筛子(self):
        """**例外只写在这边不算数，spec 那边得真的用它。**

        2026-08-17 就是这么漏的：清单逻辑算得好好的、上面几条测试全绿，**包里
        却一张没少**——因为 spec 里写的是 `items.append((整个目录, rule))`，
        PyInstaller 原样复制整个目录，`DIRECTORY_RULE_EXCEPTIONS` 一个字都不起作用。
        是量打包产物才发现的。

        扫源码而不是跑打包：打一次包要好几分钟，而这条要防的是「有人改回整目录
        复制」，扫源码就够了。
        """
        source = (PROJECT_ROOT / "打包" / "助手.spec").read_text(encoding="utf-8")

        self.assertIn("files_under_directory_rules", source)
        self.assertNotIn(
            "for rule in DIRECTORY_RULES",
            source,
            "spec 不许自己遍历目录规则——那样会绕过 DIRECTORY_RULE_EXCEPTIONS",
        )

    def test_例外路径都还在(self):
        """例外是手写的，素材改名之后会变成一条谁也想不起来的死规则。"""
        不存在 = sorted(
            p for p in DIRECTORY_RULE_EXCEPTIONS if not (PROJECT_ROOT / p).exists()
        )

        self.assertEqual(不存在, [], msg=f"例外指向不存在的路径：{不存在}")

    def test_例外必须落在某条目录规则里面(self):
        """写在规则外面的例外一个字都不起作用，而它看上去像是起作用的。"""
        游离 = sorted(
            p
            for p in DIRECTORY_RULE_EXCEPTIONS
            if not any(p.startswith(f"{rule}/") for rule in DIRECTORY_RULES)
        )

        self.assertEqual(游离, [], msg=f"这些例外不在任何目录规则之下：{游离}")


if __name__ == "__main__":
    unittest.main()
