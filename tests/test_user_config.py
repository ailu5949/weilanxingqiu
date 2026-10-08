# -*- coding: utf-8 -*-
"""配置分成两份：系统参数与用户设置。

`config/runtime.json` 里原先混着两类东西——**装好就别动的**（窗口标题、热键、
置信度阈值、缓存策略）和**打游戏时经常改的**（合成规则、每天局数、要不要真点）。
改错前者会让程序跑不起来，而为了调后者又不得不天天打开同一个文件。

拆开之后：

- `config/runtime.json`——系统参数，英文键，一般不用碰；
- `config/用户设置.json`——用户设置，中文键，自带「说明」，日常只改这一份。

两边合起来仍然装进同一个 `RuntimeConfig`，调用方无感。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import (
    DEFAULT_PRESET_ROOT,
    DEFAULT_RUNTIME_CONFIG_PATH,
    DEFAULT_USER_CONFIG_PATH,
    ROLE_NAMES,
    ConfigError,
    load_runtime_config,
)
from tests._live_config import live_user_payload
from wechat_helper.policy.battle_policy import MergeRules


def _valid_user_payload() -> dict:
    """真实用户设置的副本，供各用例只改自己关心的那一项。

    方案名由 `tests._live_config` 钉回「默认方案」——那份文件是使用者天天在改的，
    不隔离的话他们换个方案就能把本模块十几条用例带红。理由详见该模块。
    """
    return live_user_payload()


def _valid_preset(role: str) -> dict:
    """真实出厂方案的副本。角色的打法住在 `config/方案/{角色}/{名字}.json`。"""
    return json.loads(
        (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
    )


def _load_user(user: dict, presets: dict[str, dict] | None = None):
    """只改用户设置（可选连方案一起改）、系统参数照旧地加载一次配置。"""
    system = json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
    return _load(system, user, presets)


def _payloads():
    system = json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
    return system, _valid_user_payload()


def _load(system: dict, user: dict, presets: dict[str, dict] | None = None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "runtime.json").write_text(
            json.dumps(system, ensure_ascii=False), encoding="utf-8"
        )
        (root / "用户设置.json").write_text(
            json.dumps(user, ensure_ascii=False), encoding="utf-8"
        )
        preset_root = root / "方案"
        for role in ROLE_NAMES:
            content = (presets or {}).get(role) or _valid_preset(role)
            # 固定写成「默认方案」，**不跟着用户设置里那个「当前方案」走**。
            # 跟着走的话，把「当前方案」改成一个不存在的名字时这里会顺手把文件造出来，
            # 于是「方案不存在」这条用例永远测不到——写这个 helper 时就踩过一次。
            target = preset_root / role / "默认方案.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(
            root / "runtime.json",
            user_path=root / "用户设置.json",
            preset_root=preset_root,
        )


class ConfigSplitTests(unittest.TestCase):
    def test_both_files_exist_and_load(self):
        config = load_runtime_config()

        self.assertEqual(config.window_titles[0], "永远的蔚蓝星球")
        self.assertIsInstance(config.dry_run, bool)
        self.assertTrue(config.merge_rules.heroes)

    def test_user_file_carries_the_explanatory_note(self):
        """「说明」必须留着——这一份是给人读的，JSON 没有注释语法。"""
        _system, user = _payloads()

        self.assertTrue(user["说明"])

    def test_system_file_no_longer_holds_user_settings(self):
        """用户设置不该同时留在系统文件里，否则改了哪份生效说不清。"""
        system, _user = _payloads()

        for key in ("dry_run", "英雄合成规则", "队长每天最多局数", "队员每天最多局数"):
            self.assertNotIn(key, system)

    def test_user_settings_reach_the_config(self):
        system, user = _payloads()
        user["演练模式"] = True
        user["队长每天最多局数"] = 7
        user["队员每天最多局数"] = 3

        config = _load(system, user)

        self.assertTrue(config.dry_run)
        self.assertEqual(config.captain_battle_limit, 7)
        self.assertEqual(config.member_battle_limit, 3)
        self.assertEqual(config.daily_battle_limit, 7)  # 旧字段 = 队长局数

    def test_旧的单个每天最多局数两个角色都用它(self):
        system, user = _payloads()
        del user["队长每天最多局数"], user["队员每天最多局数"]
        user["每天最多局数"] = 9

        config = _load(system, user)

        self.assertEqual((config.captain_battle_limit, config.member_battle_limit), (9, 9))

    def test_新键优先于旧键(self):
        system, user = _payloads()
        user["每天最多局数"] = 9
        user["队员每天最多局数"] = 2

        config = _load(system, user)

        self.assertEqual((config.captain_battle_limit, config.member_battle_limit), (user["队长每天最多局数"], 2))

    def test_局数不是非负整数就报错用中文名(self):
        system, user = _payloads()
        user["队员每天最多局数"] = -1

        with self.assertRaises(ConfigError) as ctx:
            _load(system, user)

        self.assertIn("队员每天最多局数", str(ctx.exception))

    def test_missing_user_file_is_reported_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            system, _user = _payloads()
            (root / "runtime.json").write_text(
                json.dumps(system, ensure_ascii=False), encoding="utf-8"
            )

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(root / "runtime.json", user_path=root / "用户设置.json")

        self.assertIn("用户设置", str(ctx.exception))

    def test_missing_user_setting_is_reported_with_its_chinese_name(self):
        """报错要用使用者在文件里看到的那个名字，不是内部字段名。"""
        system, user = _payloads()
        del user["队长每天最多局数"], user["队员每天最多局数"]

        with self.assertRaises(ConfigError) as ctx:
            _load(system, user)

        self.assertIn("每天最多局数", str(ctx.exception))

    def test_delay_range_is_a_pair_in_the_user_file(self):
        system, user = _payloads()
        user["点击后等待毫秒"] = {"最短": 900, "最长": 1200}

        config = _load(system, user)

        self.assertEqual(
            (config.post_action_delay_min_ms, config.post_action_delay_max_ms), (900, 1200)
        )

    def test_reversed_delay_range_is_rejected(self):
        system, user = _payloads()
        user["点击后等待毫秒"] = {"最短": 1500, "最长": 800}

        with self.assertRaises(ConfigError):
            _load(system, user)


if __name__ == "__main__":
    unittest.main()


class RoleSettingsTests(unittest.TestCase):
    """队长与队员各带一套设置——两者定位不同，出英雄和技能的优先级也不同。

    使用者的原话：「队长的话主要是辅助，队员主要是输出」。所以**合成规则和技能
    优先级都得分角色**，不能共用一份。

    技能表刻意**仍然是 TXT**，配置里只写用哪个文件。调优先级的动作是「上下移动
    整行」——那正是当初特意去掉序号换来的；搬进 JSON 数组后每行要带引号和逗号，
    移动行更容易改坏，而收益只是少一个文件。

    两个开关都开时按**票券驱动**切换：有挑战票就当队长发起，票用完了转当队员去
    蹭别人的队。选它不是因为顺手——两条路线消耗的是不同资源，按资源切换才不会
    出现「有票却去蹭队」这种浪费。
    """

    def test_both_roles_are_loaded(self):
        config = load_runtime_config()

        self.assertEqual(sorted(config.roles), ["队员", "队长"])

    def test_each_role_carries_its_own_skill_priorities_and_merge_rules(self):
        """两个角色各带一套，且**技能表是内容不是路径**。

        原先这里存的是 TXT 路径，于是「配置里指着哪份表」和「实机真的读了哪份表」
        是两件事——实测 `runner.py` 读的是全局那份，角色各自的从来没生效过。
        """
        config = load_runtime_config()

        for role in config.roles.values():
            with self.subTest(角色=role.name):
                self.assertGreater(len(role.skill_priorities), 0)
                self.assertIsInstance(role.merge_rules, MergeRules)
                self.assertEqual(
                    [item.rank for item in role.skill_priorities],
                    list(range(1, len(role.skill_priorities) + 1)),
                    msg="rank 必须是 1..N 的行序，不是写在名字里的数字",
                )

    def test_the_switches_are_read(self):
        config = load_runtime_config()

        self.assertIsInstance(config.play_as_captain, bool)
        self.assertIsInstance(config.play_as_member, bool)

    def test_turning_both_switches_off_is_refused(self):
        """两个都关等于「什么都不做」，装好却跑不起来比启动即报错更难查。

        **前提是整块开着**，所以这里显式写上：整块关掉时这两个开关本就不生效
        （见 `test_daily_task_config` 里那一组），再要求选一个是无谓的门槛。
        靠仓库里那份配置的当前值当前提，测试会随使用者拨开关时红时绿。
        """
        payload = _valid_user_payload()
        payload["合作模式"]["启用"] = True
        payload["合作模式"]["当队长"] = False
        payload["合作模式"]["当队员"] = False
        # 第三个开关也得显式关掉。三个开关**只要开着一个就算数**（只开「接受战斗
        # 邀请」＝纯被动挂机，是合法配置），所以它开着时前两个都关并不构成错误。
        # 不写这一行就等于拿仓库里那份配置的当前值当前提——使用者一打开这个开关，
        # 这条用例就红，而红的原因与它想测的东西毫无关系。实测已经发生过一次。
        payload["合作模式"]["接受战斗邀请"] = False

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        self.assertIn("当队长", str(caught.exception))

    def test_a_missing_role_section_is_refused(self):
        payload = _valid_user_payload()
        del payload["合作模式"]["队员"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        self.assertIn("队员", str(caught.exception))

    def test_a_missing_preset_is_refused_at_startup(self):
        """方案名写错只会在打到强化面板时才发作，那时人早就不在电脑前了。

        报错要带**完整路径**：方案按角色分目录，只说名字的话，
        「队长/冲榜.json 有而队员/冲榜.json 没有」这种情况看不出差别。
        """
        payload = _valid_user_payload()
        payload["合作模式"]["队员"]["当前方案"] = "根本没存过这份"

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        message = str(caught.exception)
        self.assertIn("根本没存过这份", message)
        self.assertIn("队员", message)

    def test_a_preset_name_with_a_path_separator_is_refused(self):
        """名字直接拼进路径，放行分隔符就能读到方案目录外面去。"""
        payload = _valid_user_payload()
        payload["合作模式"]["队长"]["当前方案"] = "../../跑掉"

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        self.assertIn("当前方案", str(caught.exception))


class DifficultyLayerTests(unittest.TestCase):
    """队员要按配置勾选难度层数——招募频道里那个多选列表。

    实机截图里的标签是「合作模式-第10层」「合作模式-彩虹1层」，前缀恒定，
    真正区分的是后半截。因此配置写 `["第10层", "第11层", "第12层"]`：与画面
    上的字一一对应（后面还要拿它去比对列表项），而且**彩虹层天然放得进去**
    ——写成数字 `[10, 11, 12]` 的话，等彩虹层出现就得再改一次格式。

    这一项只属于队员：队长是自己发起，不需要在招募频道里筛难度。因此放在
    「角色配置 → 队员」里，而不是再往顶层堆一个键——顶层平铺正是上一轮
    刚清理掉的毛病。
    """

    def test_the_member_role_carries_the_layers(self):
        """这一项挂在**队员**名下，队长没有——断言的是归属，不是里面有几层。

        原先写的是 `assertTrue(config.roles["队员"].difficulty_layers)`，即要求
        使用者此刻至少勾了一层。可**一层都不勾 = 不限难度**是明确支持的合法配置
        （见 CLAUDE.md：键必填、值可为 `[]`，「没写」和「写了空」不能长得一样），
        使用者 2026-08-10 把层全取消之后这条就红了——而那既不是回归也不是配置
        错误。「层数真的能读进来」由下面 `test_layers_keep_the_configured_order`
        用测试自带的输入去证明，那才是不受使用者选择影响的写法。
        """
        config = load_runtime_config()

        self.assertIsInstance(config.roles["队员"].difficulty_layers, tuple)
        self.assertEqual(config.roles["队长"].difficulty_layers, ())

    def test_layers_keep_the_configured_order(self):
        preset = _valid_preset("队员")
        preset["难度层数"] = ["第12层", "第10层"]

        config = _load_user(_valid_user_payload(), {"队员": preset})

        self.assertEqual(config.roles["队员"].difficulty_layers, ("第12层", "第10层"))

    def test_rainbow_layers_are_accepted(self):
        preset = _valid_preset("队员")
        preset["难度层数"] = ["彩虹1层", "彩虹2层"]

        config = _load_user(_valid_user_payload(), {"队员": preset})

        self.assertEqual(config.roles["队员"].difficulty_layers, ("彩虹1层", "彩虹2层"))

    def test_an_empty_list_means_no_difficulty_filter(self):
        """一个都不勾 = **不限难度，有队就进**，不是配置错误。

        原先这里要求非空，理由是「一个都不勾等于筛不出任何队伍，程序会空转」。
        那个理由是错的：`member_policy.difficulty_filter_applies` 在配置为空时
        返回假，队员路线**整段跳过**难度筛选、直接抢最底部那个「加入」——恰恰
        不会空转。而且没有难度控件的账号本来就走的是同一条路。

        于是非空校验拦住的不是一个坏配置，是一个**合法且有人要用**的配置。
        """
        preset = _valid_preset("队员")
        preset["难度层数"] = []

        config = _load_user(_valid_user_payload(), {"队员": preset})

        self.assertEqual(config.roles["队员"].difficulty_layers, ())

    def test_a_non_list_is_still_refused(self):
        """放开的只是「空」，不是「不是列表」。

        写成一个字符串是常见手误，而它一旦被当成可迭代对象就会拆成单个汉字，
        表现是一堆认不出的层——正是当场报错要防的那种症状。
        """
        preset = _valid_preset("队员")
        preset["难度层数"] = "第10层"

        with self.assertRaises(ConfigError) as caught:
            _load_user(_valid_user_payload(), {"队员": preset})

        self.assertIn("难度层数", str(caught.exception))

    def test_a_malformed_layer_is_refused(self):
        """写错了要当场报错——否则只会表现为「一直找不到队伍」，极难查。"""
        preset = _valid_preset("队员")
        preset["难度层数"] = ["第10层", "十二层"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(_valid_user_payload(), {"队员": preset})

        self.assertIn("十二层", str(caught.exception))

    def test_duplicates_are_refused(self):
        preset = _valid_preset("队员")
        preset["难度层数"] = ["第10层", "第10层"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(_valid_user_payload(), {"队员": preset})

        self.assertIn("第10层", str(caught.exception))

    def test_the_captain_role_does_not_need_layers(self):
        """队长自己发起，不进招募频道，这一项对它没有意义。"""
        config = load_runtime_config()

        self.assertEqual(config.roles["队长"].difficulty_layers, ())


class RoleSwitchDrivesTheRouteTests(unittest.TestCase):
    """「当队长/当队员」必须真的决定跑哪条路线。

    这是一根断过的接缝：路线 `team_mode` 原先只取自 `config/runtime.json`，
    而两个开关在 `用户设置.json` 里被解析成另外两个字段，**中间没有连线**。
    使用者把「当队员」打开、「当队长」关掉，跑的仍然是队长路线，而且没有任何
    提示——只会看到程序在合作待机页点「开始挑战」自己开队。

    路线属于「日常要改的」那一类，因此以用户设置为准，`runtime.json` 里不再
    保留这一项：两处都能配就一定会有说不清以哪边为准的那天。
    """

    def test_member_only_runs_the_member_route(self):
        from wechat_helper.config import TeamMode

        payload = _valid_user_payload()
        payload["合作模式"]["当队长"] = False
        payload["合作模式"]["当队员"] = True

        self.assertIs(_load_user(payload).team_mode, TeamMode.MEMBER_JOIN)

    def test_captain_only_runs_the_captain_route(self):
        from wechat_helper.config import TeamMode

        payload = _valid_user_payload()
        payload["合作模式"]["当队长"] = True
        payload["合作模式"]["当队员"] = False

        self.assertIs(_load_user(payload).team_mode, TeamMode.CAPTAIN_RECRUIT)

    def test_both_switches_on_is_a_legal_configuration(self):
        """两个开关**不是互斥的**——两条路线消耗的资源不同（队长花自己的挑战

        票，队员花的是队长的），同时打开是合理配置。既定设计是按票券驱动轮换。

        轮换还没实现，因此暂按队长跑；报错等于否掉一个使用者明确要的配置，
        但也不能一声不吭——启动时会明确提示一句（见 `app.preflight_check`）。
        """
        from wechat_helper.config import TeamMode

        payload = _valid_user_payload()
        payload["合作模式"]["当队长"] = True
        payload["合作模式"]["当队员"] = True

        config = _load_user(payload)

        self.assertIs(config.team_mode, TeamMode.CAPTAIN_RECRUIT)
        self.assertTrue(config.play_as_captain and config.play_as_member)

    def test_disabling_coop_is_fine_now_that_daily_tasks_exist(self):
        """「关掉合作模式等于什么都不做」这条**已经不成立了**。

        原先它确实成立——那时只实现了合作模式这一项。日常任务（矿鼠之家）落地
        之后，「只跑采矿」是个说得通的配置，再拦就是否掉一个使用者要的用法。

        真正该拦的搬到了 `tests/test_daily_task_config.py`：**两个都关掉**才是
        什么都不做。
        """
        payload = _valid_user_payload()
        payload["合作模式"]["启用"] = False

        config = _load_user(payload)

        self.assertTrue(config.daily_tasks.enabled)

    def test_the_system_file_no_longer_carries_the_route(self):
        """两处都能配，就一定会有说不清以哪边为准的那天。"""
        system, _user = _payloads()

        self.assertNotIn("team_mode", system)


class BattleResultRecordingConfigTests(unittest.TestCase):
    """「记录战斗结果」：开了就把每局结算页按日期存下来。

    **默认关闭**。这是个常驻程序，一天几十局就是几十张图；没被要求就往硬盘上
    堆东西，与「截图默认只留内存，仅异常/超时/调试时才落盘」是同一个考虑。
    """

    def test_the_switch_defaults_to_off_when_a_fresh_config_is_written(self):
        """**不钉配置文件里当前的值**——那一项使用者随时会开关。

        真正要保证的是「默认关」这件事写在文件的说明里，以及解析层认得 false。
        钉住实际取值的话，使用者开一次记录就得顺手改一次测试。
        """
        _system, user = _payloads()

        self.assertTrue(
            any("默认关闭" in line for line in user["说明"]),
            msg="「记录战斗结果」默认关闭这件事得写在说明里",
        )

        payload = _valid_user_payload()
        payload["记录战斗结果"] = False

        self.assertFalse(_load_user(payload).record_battle_results)

    def test_turning_it_on_hands_the_runner_a_directory(self):
        payload = _valid_user_payload()
        payload["记录战斗结果"] = True

        config = _load_user(payload)

        self.assertTrue(config.record_battle_results)
        self.assertIsNotNone(config.battle_result_dir)

    def test_the_directory_is_a_system_parameter_not_a_daily_one(self):
        """存到哪儿属于「装好就别动」，要改的是**记不记**，不是路径。"""
        system, _user = _payloads()

        self.assertIn("battle_result_dir", system)

    def test_a_missing_switch_is_reported_with_its_chinese_name(self):
        payload = _valid_user_payload()
        del payload["记录战斗结果"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        self.assertIn("记录战斗结果", str(caught.exception))


class 接受战斗邀请开关Tests(unittest.TestCase):
    """合作模式的第三个开关：别人邀请你打副本时自动接。

    与「当队长」「当队员」同层，因为它是**第三条进副本的路**——前两条是主动的
    （自己开队 / 去招募频道抢队），这一条是被动的。
    """

    def _payload(self, **coop):
        payload = _valid_user_payload()
        payload["合作模式"].update(coop)
        return payload

    def test_开关读得进配置(self):
        config = _load_user(self._payload(启用=True, 当队员=True, 接受战斗邀请=True))

        self.assertTrue(config.accept_battle_invite)

    def test_缺这个键要报错(self):
        """「没写」和「写了 false」不能长得一样——缺键是漏填，写 false 是明确表达。"""
        payload = _valid_user_payload()
        del payload["合作模式"]["接受战斗邀请"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(payload)

        self.assertIn("接受战斗邀请", str(caught.exception))

    def test_不是布尔值要报错(self):
        with self.assertRaises(ConfigError) as caught:
            _load_user(self._payload(接受战斗邀请="是"))

        self.assertIn("接受战斗邀请", str(caught.exception))

    def test_只开接受邀请是合法配置(self):
        """纯被动挂机：不主动找队，有人邀请就打。与「只跑采矿」同理。

        原先的规则是「当队长/当队员不能都关」，那条在这个开关出现之后就太严了
        ——它会把一个说得通的用法拦在门外。
        """
        config = _load_user(
            self._payload(启用=True, 当队长=False, 当队员=False, 接受战斗邀请=True)
        )

        self.assertTrue(config.accept_battle_invite)
        self.assertFalse(config.play_as_captain)
        self.assertFalse(config.play_as_member)

    def test_三个全关才报错(self):
        with self.assertRaises(ConfigError) as caught:
            _load_user(
                self._payload(启用=True, 当队长=False, 当队员=False, 接受战斗邀请=False)
            )

        message = str(caught.exception)
        self.assertIn("当队长", message)
        self.assertIn("接受战斗邀请", message)

    def test_合作模式关着时不要求开任何一个(self):
        config = _load_user(
            self._payload(启用=False, 当队长=False, 当队员=False, 接受战斗邀请=False)
        )

        self.assertFalse(config.coop_enabled)


class 出厂配置要带上新开关Tests(unittest.TestCase):
    def test_仓库里那份用户设置有这个键(self):
        """漏在出厂配置里的话，程序装好就起不来，而错误信息指向的是使用者没动过的地方。"""
        _system, user = _payloads()

        self.assertIn("接受战斗邀请", user["合作模式"])
