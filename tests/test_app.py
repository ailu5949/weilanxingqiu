import unittest
from pathlib import Path

from wechat_helper.app import build_asset_summary


class AssetSummaryTests(unittest.TestCase):
    def test_builds_summary_without_requiring_complete_templates(self):
        summary = build_asset_summary(Path("英雄"))

        self.assertGreaterEqual(summary["hero_template_count"], 6)
        self.assertGreaterEqual(summary["board_reference_count"], 5)


class PreflightTests(unittest.TestCase):
    """`--check` 必须把**生产装配**真的跑一遍，否则它检查的不是将要启动的东西。

    起因：`--check` 原先只统计英雄模板与技能配置，而星级模板清单
    （`config/星级模板取材.json`）是按路径引用 9 张棋盘截图的——路径失效、
    截图被移动，只有实机启动时才会炸。起飞前检查就该在这里拦住。
    """

    def test_preflight_builds_the_production_runner(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertTrue(report["runner_ok"], msg=report.get("runner_error", ""))

    def test_preflight_reports_star_template_coverage(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        # 类别总数 = 英雄数 x 4 星，**跟着素材目录走**。写死 16 的话，加一个英雄
        # 之后这里会红，而红的原因跟被测的东西无关；更糟的是有人顺手把它改回
        # 去，覆盖率就永远按旧英雄数报，缺口看不出来。
        from wechat_helper.game_catalog import heroes

        self.assertEqual(report["star_class_total"], len(heroes()) * 4)
        # 覆盖数**不跟着英雄数走**：新英雄进来时星级模板未必同时有，缺了就是
        # 「星级读不出」这个安全状态（计数算它、配对不算它），不是错误。
        # 但**已经有的不许退**——曾经因为取材裁错格位而整个撤掉美人鱼星级，
        # 撤掉之后这条断言若跟着放宽，下次再退化就没人拦得住了。
        #
        # 上面那句话原先写着，断言却是 `>= len(heroes()) * 4`——**跟着英雄数走**，
        # 与注释自相矛盾。2026-08-17 加海王时当场暴露：海王没有 4 星模板（使用者
        # 手上只有两张裁好的小图，缩放系数推不出来，见
        # `tests/test_haiwang_assets.py` 的模块说明），于是 27/28 判红，而红的
        # 原因与「有没有退化」无关。
        #
        # 改成**逐条点名的棘轮**：缺口写在下面这张表里，少一类会红（退化），
        # 多补上一类也会红（该把它从表里划掉）。两个方向都拦得住，而且缺口是
        # 明写出来的，不是被一个更宽松的下界糊过去。
        # 2026-08-18 起没有缺口了：海王 4 星补上身份精灵图之后，
        # `_synthesise_missing` 拿它凑出了那一类的星级模板（`--check` 会如实
        # 印「由手工精灵图合成」）。**真实取材仍然缺**——星级取材必须从整帧按
        # 「取材截图 + 格位」裁，而手上那两张 4 星海王是裁好的小图，没有格位可标。
        # 拿到一张含 4 星海王的完整战斗截图时补 `config/星级模板取材.json`。
        #
        # 2026-08-20 加天使时又多出一条：**31 张实机截图里一张 4 星天使都没有**，
        # 所以既没有身份精灵图、也没有星级取材，连合成都无从合起。使用者当天
        # 拍板「暂时不考虑，反正 4 星后也不能再合成」——合成那一头确实无所谓，
        # 但那一格会变成「占用却认不出身份」，`runner.SCENERY_UNIDENTIFIED_FRAMES`
        # 那条布景兜底恰好够得着它（合出来的 4 星落在原本就占用的格上，从没空过），
        # 代价是场面被少算一格。方向安全，但别忘了它还在。
        # 拿到一张含 4 星天使的完整战斗截图时，身份与星级一起补，然后划掉这一条。
        #
        # 2026-09-11 加孙悟空，同一种情形：2026-09-09 那 31 张截图里没有 4 星孙悟空，
        # 见 `tests/test_wukong_assets.py` 的模块说明。
        #
        # 2026-09-29 加强袭／死亡骑士／妲己：标注过的截图里没有 4 星，妲己也没有 3 星，
        # 见 `tests/test_three_new_heroes_board.py` 的模块说明。
        _已知缺口: set[tuple[str, int]] = {
            ("天使", 4), ("孙悟空", 4),
            ("妲己", 4), ("强袭", 4), ("死亡骑士", 4),
            # 11/13已补二星幻洛基取材，三、四星仍缺真实素材。
            ("幻洛基", 3), ("幻洛基", 4),
            # 2026-11-30 接入白蛇：手上没有 4 星白蛇的画面。
            ("白蛇", 4),
            # 2026-12-28 合作棋盘接入青蛇：同样没有 4 星的画面。
            ("青蛇", 4),
        }
        self.assertEqual(
            report["star_class_covered"],
            len(heroes()) * 4 - len(_已知缺口),
            "星级模板覆盖数变了：要么是退化（补回去），要么是补上了缺口"
            "（把它从 `_已知缺口` 里划掉）",
        )

    def test_preflight_surfaces_the_settings_that_decide_safety(self):
        """dry_run 与客户区尺寸是这次实机验证的全部重点，必须打出来。"""
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertIn("dry_run", report)
        self.assertEqual(len(report["client_size"]), 2)


class CheckCommandTests(unittest.TestCase):
    """`--check` 必须**整条命令**跑通，而不只是 `preflight_check()` 返回字典。

    起因：`6cfb2f0` 规整配置时删掉了 `report["post_action_delay_range_ms"]` 的
    赋值，却留着下面读它的那一行。`preflight_check()` 的三条测试全绿，命令本身
    却每次都以 `KeyError` 退出——报告的**生产方与消费方之间**没有任何东西守着，
    而这正是「各部件单测全绿、接起来却不工作」的老毛病。

    坏了整整四次提交没被发现，还有一个原因：核实时用的是 `--check | tail`，
    管道把退出码和 stderr 上的 traceback 一起吞了。因此这条测试**断言返回码**，
    不看输出好不好看。
    """

    def _run_check(self) -> tuple[int, str]:
        import contextlib
        import io

        from wechat_helper.app import main

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--check"])
        return code, buffer.getvalue()

    def test_check_command_exits_zero(self):
        code, output = self._run_check()

        self.assertEqual(code, 0, msg=output)

    def test_check_command_names_the_missing_star_classes(self):
        """「覆盖 27/28 类」说不出少的是谁——而少的那一类就是静默失效本身。

        差一类时人只知道有个缺口，不知道该去补哪张图；而这行报告存在的全部
        理由就是告诉人下一步去做什么。断言**不写死是哪一类**：缺口补上之后
        这条测试应当照样过（那时它什么都不要求），补上又退化时才红。
        """
        from wechat_helper.app import preflight_check

        report = preflight_check()
        缺 = [
            名
            for 名 in report["star_class_missing"]
            if 名 not in report["star_class_synthetic"]
        ]
        _code, output = self._run_check()

        for 名 in 缺:
            self.assertIn(名, output, f"缺了 {名} 却没在 --check 里点名")

    def test_check_command_prints_every_section_of_the_report(self):
        """打到一半就崩会让人以为「没打出来的那几项不存在」，比直接报错更误导。"""
        _code, output = self._run_check()

        for section in ("素材检查", "星级模板", "dry_run", "英雄合成规则",
                        "今日局数", "点击后等待", "主循环装配"):
            self.assertIn(section, output)


class DifficultyLayerTemplateCheckTests(unittest.TestCase):
    """配了没有字模的难度层是**静默失效**，控制台入口必须有一处说出来。

    招募频道里认层名靠字模，目前只有 8 个层有取材（彩虹1~5层、第10~12层）。
    `recruit_detector._row_layer()` 对没字模的层返回 None 并跳过那一行、绝不凑
    最接近的。于是配一个第9层的表现是：程序照跑、日志安静、那一层永远勾不上，
    没有任何一处报错。

    配置界面能把这类层置灰，但用 `python -m wechat_helper` 的人看不到界面。

    这几条测试刻意**不断言当前配置里有没有这种层**——难度层数是使用者随时会改
    的日常配置项，那样断言等于每次调难度都要顺带改测试。断言的是「报告与配置
    自洽」以及「非空时命令确实会警告」。
    """

    @classmethod
    def setUpClass(cls):
        """报告与命令输出各取一次就够——两者都是只读断言的对象。

        `preflight_check()` 要建星级识别器与整条主循环装配，约 1.5 秒；每个用例
        各跑一次纯属浪费，而慢测试会磨掉 TDD 循环。
        """
        import contextlib
        import io

        from wechat_helper.app import main, preflight_check

        cls.report = preflight_check()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            cls.exit_code = main(["--check"])
        cls.output = buffer.getvalue()

    def test_report_always_carries_the_key(self):
        """键恒存在：条件性存在的键会让消费方不得不写 .get() 并猜默认值。"""
        self.assertIn("难度层缺字模", self.report)

    def test_report_has_one_entry_per_role(self):
        self.assertEqual(sorted(self.report["难度层缺字模"]), ["队员", "队长"])

    def test_report_agrees_with_the_configured_layers(self):
        """报告必须真的由配置算出来，而不是恒为空——恒为空的检查等于没有检查。"""
        from wechat_helper.config import load_runtime_config
        from wechat_helper.difficulty_catalog import layers_without_templates

        config = load_runtime_config()

        for role, settings in config.roles.items():
            self.assertEqual(
                self.report["难度层缺字模"][role],
                layers_without_templates(settings.difficulty_layers),
            )

    def test_captain_has_no_configured_layers_so_never_reports_missing_ones(self):
        """队长不进招募频道筛难度，`difficulty_layers` 恒为空元组。"""
        self.assertEqual(self.report["难度层缺字模"]["队长"], ())

    def test_check_command_warns_exactly_when_a_configured_layer_lacks_a_template(self):
        has_missing = any(self.report["难度层缺字模"].values())

        self.assertEqual(
            "没有字模的难度层" in self.output,
            has_missing,
            msg=f"报告说 {self.report['难度层缺字模']}，但命令输出与之不符",
        )

    def test_check_command_describes_the_members_difficulty_filter(self):
        """输出里那句难度筛选说明必须真的由配置算出来。

        与上面几条同样**不断言当前配置是哪几层**——难度层是日常会改的项，写死
        断言等于每次调难度都要顺带改测试。
        """
        from wechat_helper.app import describe_difficulty_filter
        from wechat_helper.config import load_runtime_config

        layers = load_runtime_config().roles["队员"].difficulty_layers

        self.assertIn(describe_difficulty_filter(layers), self.output)

    def test_no_layers_reads_as_unrestricted_rather_than_as_a_blank(self):
        """队员一层都没配是合法的「不限难度」，但**必须说出来**。

        跳过难度筛选是个有后果的决定（这一轮会抢到任意难度的队伍）。运行时日志
        每轮会说一次，可那要等程序跑起来；`--check` 是开跑前唯一能看到它的地方，
        而控制台入口的使用者根本看不到配置界面上那行提示。
        """
        from wechat_helper.app import describe_difficulty_filter

        self.assertIn("不限难度", describe_difficulty_filter(()))

    def test_configured_layers_are_listed_instead(self):
        from wechat_helper.app import describe_difficulty_filter

        described = describe_difficulty_filter(("第10层", "彩虹1层"))

        self.assertIn("第10层、彩虹1层", described)
        self.assertNotIn("不限难度", described)




class MineCheckTests(unittest.TestCase):
    """`--check` 要说清采矿这一块的状态。

    与技能缺模板、难度层缺字模同一类考虑：控制台入口的使用者看不到配置界面，
    开跑前唯一能看到「这一块到底开没开、多久看一次」的地方就是这里。
    """

    @classmethod
    def setUpClass(cls):
        import contextlib
        import io

        from wechat_helper.app import main, preflight_check

        cls.report = preflight_check()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            cls.exit_code = main(["--check"])
        cls.output = buffer.getvalue()

    def test_报告里恒有矿鼠之家一节(self):
        """键恒存在：条件性存在的键会让消费方不得不写 .get() 并猜默认值。"""
        self.assertIn("矿鼠之家", self.report)

    def test_报告与配置自洽(self):
        from wechat_helper.config import load_runtime_config

        mine = load_runtime_config().daily_tasks.mine

        self.assertEqual(self.report["矿鼠之家"]["自动采矿"], mine.auto_mine)
        self.assertEqual(
            self.report["矿鼠之家"]["检查间隔分钟"], mine.check_interval_minutes
        )

    def test_输出里说清了开没开(self):
        self.assertIn("矿鼠之家", self.output)

    def test_关掉时说的是关掉了而不是沉默(self):
        """静默跳过是本项目一直在防的失效模式：日志安静、程序照跑、事情没做。"""
        from wechat_helper.app import describe_mine_task

        self.assertIn("关", describe_mine_task({"自动采矿": False}))

    def test_开着时把两个触发条件都说出来(self):
        from wechat_helper.app import describe_mine_task

        described = describe_mine_task(
            {"自动采矿": True, "检查间隔分钟": 30, "每打完几局检查一次": 5}
        )

        self.assertIn("30", described)
        self.assertIn("5", described)

    def test_按局数填零时不说局数(self):
        """填 0 是关掉那一路。照样说「每 0 局」会让人以为它每局都跑。"""
        from wechat_helper.app import describe_mine_task

        described = describe_mine_task(
            {"自动采矿": True, "检查间隔分钟": 30, "每打完几局检查一次": 0}
        )

        self.assertNotIn("0 局", described)

if __name__ == "__main__":
    unittest.main()


class 接受战斗邀请要在check里说出来Tests(unittest.TestCase):
    """开着它可能被拉进没勾的层——有后果的决定必须说出来。

    这一项在三处各说一次：运行日志每次接受时、配置界面的提示、以及这里。
    控制台入口的使用者看不到配置界面，`--check` 是开跑前唯一说得出的地方。
    """

    def test_关着时说关着(self):
        from wechat_helper.app import describe_battle_invite

        self.assertIn("关", describe_battle_invite(accept=False, play_as_captain=False))

    def test_开着时说清按哪几层筛(self):
        from wechat_helper.app import describe_battle_invite

        text = describe_battle_invite(
            accept=True, play_as_captain=False, layers=("第12层", "彩虹1层")
        )

        self.assertIn("第12层", text)
        self.assertIn("队员", text, msg=f"要说清名单是复用队员那份：{text}")

    def test_一层都不勾时要提醒会进任意层(self):
        """空名单不是「没配」而是「不限难度」，这是个有后果的状态。"""
        from wechat_helper.app import describe_battle_invite

        text = describe_battle_invite(accept=True, play_as_captain=False, layers=())

        self.assertIn("不限难度", text)

    def test_当队长开着时说明它不生效(self):
        """队长优先。不说的话表现是「开关开着却从来不接邀请」，看不出为什么。"""
        from wechat_helper.app import describe_battle_invite

        text = describe_battle_invite(accept=True, play_as_captain=True)

        self.assertIn("当队长", text)


class 材料行缺字模要点名Tests(unittest.TestCase):
    """材料行缺一个数字的字模 = 那一屏永远读不出，而读不出一律按「不够」处理。

    实机 2026-08-18 12:57：拥有量 `546290` 的最后一位 `0` 没有字模，于是整轮洗炼
    在「进场→洗炼页签→这一轮做完了」之间空转。而当时的 `--check` 印的是
    **「材料行：读得出」**——它拿一张固定的出厂截图去试，那张里恰好没有缺的数字。

    `material_missing_digits()` 早就把缺口暴露出来了，注释也写着「供 --check／
    诊断页／配置界面消费」，**但从来没有人消费它**。缺卡片模板的技能、缺字模的
    难度层、没有名字模板的洗炼目标都会被点名，只有这一处漏了，于是它是这几类
    静默失效里唯一真正静默的一个。

    这条断言**不写死缺的是哪个数字**：补齐之后它什么都不要求，补上又退化时才红。
    """

    def setUp(self) -> None:
        # 图腾洗炼已停用时 `--check` 只说一句「已停用」，这里测的是停用前那份报告
        # 本身（代码还在，恢复只翻一个常量），所以临时拨回去。
        from unittest import mock

        补丁 = mock.patch("wechat_helper.config.TOTEM_REFORGE_RETIRED", False)
        补丁.start()
        self.addCleanup(补丁.stop)

    def _报告(self) -> str:
        """**输入由这条测试自己给，不读使用者那份配置。**

        原先它是 `load_runtime_config().misc_tasks`，于是使用者在界面上把图腾
        洗炼关掉之后，`report_misc_tasks` 只印「启用：否 / 图腾洗炼：关」，这
        一组当场全红——而那既不是回归也不是配置错误。判据是 CLAUDE.md 里那句：
        **这条断言描述的是「代码该怎么样」还是「使用者现在配成什么样」？**
        这里要测的显然是前者（缺字模就得点名），所以输入必须写在测试里。
        """
        import contextlib
        import io

        from wechat_helper.app import report_misc_tasks
        from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings

        settings = MiscTaskSettings(
            enabled=True,
            reforge=TotemReforgeSettings(
                enabled=True, slots=("戒指",), targets=("银币装",), match_all=False
            ),
        )
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            report_misc_tasks(settings)
        return buffer.getvalue()

    def test_缺的数字要逐个印出来(self):
        from wechat_helper.reforge_detector import material_missing_digits

        拥有缺口, 花费缺口 = material_missing_digits()
        输出 = self._报告()

        if not (拥有缺口 or 花费缺口):
            self.skipTest("字模已补齐，没有缺口可点名")
        for 数字 in 拥有缺口 + 花费缺口:
            self.assertIn(数字, 输出, f"缺数字 {数字} 的字模却没在 --check 里点名")

    def test_要说清是哪一半缺(self):
        """两半是两套独立字模，说成「材料行缺 3」的话人会去翻花费那半的截图。"""
        from wechat_helper.reforge_detector import material_missing_digits

        拥有缺口, _ = material_missing_digits()
        if not 拥有缺口:
            self.skipTest("拥有量那半已补齐")

        self.assertIn("拥有量", self._报告())


class 杂项任务启动提示Tests(unittest.TestCase):
    """常驻入口（`python -m wechat_helper`）看不到 `--check` 的输出。

    「杂项任务开着 = 本次运行跳过合作模式」是重大行为改变，只在 `--check`
    里说、常驻入口一声不响的话，人直接跑起来就会遇上「怎么一整晚一局副本
    都没打」却找不到原因——与合作券不够降级为队员那条要求启动提示同一个理由。
    判据必须用 `active`（与 runner 实际驱动跳过合作模式的判据一致），不是
    裸 `enabled`。
    """

    def test_关着时不提示(self):
        from wechat_helper.app import describe_misc_startup_notice

        self.assertIsNone(describe_misc_startup_notice(False))

    def test_开着时提示会跳过合作模式(self):
        from wechat_helper.app import describe_misc_startup_notice

        notice = describe_misc_startup_notice(True)

        self.assertIsNotNone(notice)
        self.assertIn("跳过合作模式", notice)

    def test_只开外层没开洗炼时不提示(self):
        """`active` 已经把这种情况算成 False，启动提示的判据要跟它一致。

        真构造一份「只开外层没开洗炼」的 `MiscTaskSettings`，走它的 `.active`
        取值——不能直接传字面量 `False`，那与 `test_关着时不提示` 完全等价，
        测不出「两层都要看」这条判据本身有没有被改错。
        """
        from wechat_helper.app import describe_misc_startup_notice
        from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings

        settings = MiscTaskSettings(enabled=True, reforge=TotemReforgeSettings())

        self.assertFalse(settings.active)
        self.assertIsNone(describe_misc_startup_notice(settings.active))
