from pathlib import Path
import argparse
import ctypes
import logging
import threading
import time

from wechat_helper.assets.catalog import AssetCatalog
from wechat_helper.config import load_runtime_config
from wechat_helper.loop_assembly import EXECUTED_OUTCOMES, build_capture_step
from wechat_helper.policy.ticket_policy import (
    CAPTAIN_TICKET_COST,
    DEMOTE_CONFIRM_FRAMES,
)
from wechat_helper.policy.stamina_policy import (
    RECOVER_SECONDS_PER_POINT,
    STAMINA_PER_BATTLE,
    STAMINA_PER_DOUBLE_REWARD,
)
from wechat_helper.runtime import RuntimeController, START_HOTKEY, STOP_HOTKEY
from wechat_helper.console import use_utf8_output
from wechat_helper.first_run import ensure_user_config
from wechat_helper.window import enable_dpi_awareness


#: 表示「确实发出了输入或通过了全部门控」的结果。
#:
#: 定义搬到了 `loop_assembly`——配置界面的工作线程也要用它，而让界面从本模块
#: 导入会把热键与消息循环一起拖进界面的依赖里。这里保留别名是为了不动
#: `run_resident()` 里那行读得通顺的代码；两处指向同一个对象，不会漂移
#: （`tests/test_loop_assembly.py` 有一条断言盯着这个同一性）。
_EXECUTED_OUTCOMES = EXECUTED_OUTCOMES


def build_asset_summary(hero_root: Path) -> dict[str, int]:
    """素材数量小结。

    技能优先级的条数不在这里——它住在**各角色的方案文件**
    （`config/方案/{角色}/{当前方案}.json`）里，每个角色各一份，不再是一个可以用
    一个数字概括的全局量。条数与两类缺口由 :func:`preflight_check` 逐角色报出。
    """
    catalog = AssetCatalog(hero_root)
    return {
        "hero_template_count": len(catalog.hero_templates),
        "board_reference_count": len(catalog.board_references),
    }


def describe_difficulty_filter(layers: tuple[str, ...]) -> str:
    """`--check` 里那句难度筛选说明。

    单独成一个纯函数是为了能直接测到**空的那一支**：出厂配置是配了层的，只断言
    命令输出的话，那一支永远跑不到，等于没测。

    空列表不是「没填」而是「不限难度」，必须说出来。跳过难度筛选是个有后果的决定
    （这一轮会抢到任意难度的队伍），运行时日志每轮会说一次，但那要等程序跑起来；
    控制台入口的使用者又看不到配置界面上那行提示，这里是开跑前唯一说得出的地方。
    """
    if not layers:
        return "不限难度，有队就进（一层都没勾）"
    return "、".join(layers)


def describe_battle_invite(
    *, accept: bool, play_as_captain: bool, layers: tuple = ()
) -> str:
    """`--check` 里那句「接受战斗邀请」说明。

    单独成纯函数的理由与 `describe_difficulty_filter` 一样：几个分支里只有一个
    对得上当前配置，只断言命令输出的话其余分支永远跑不到、等于没测。

    三件事都必须说出来：**按不按难度筛**（筛的话筛哪几层）、**一层都不勾等于
    不限难度**（那时会被拉进任意层），以及 **当队长开着时它整个不生效**（队长
    优先）。最后一条不说的话，表现是「开关开着却从来不接邀请」，而日志上看不出
    任何原因。
    """
    if not accept:
        return "关（别人邀请也不接）"
    if play_as_captain:
        return "开，但**本次不生效**——「当队长」也开着，队长优先，完全不看邀请"
    head = "开：任意非战斗页面上浮出邀请就接，作为队员开打。"
    if not layers:
        return head + "⚠ 队员一层都没勾 = 不限难度，会被拉进任意层"
    return head + (
        f"只接 {'、'.join(layers)}（复用队员那份名单）；"
        "层数读不出的那一条跳过"
    )


def describe_mine_task(mine: dict) -> str:
    """`--check` 里那句矿鼠之家说明。

    单独成纯函数的理由与 `describe_difficulty_filter` 一样：几个分支里只有一个
    对得上当前配置，只断言命令输出的话其余分支永远跑不到、等于没测。

    **关掉也要说出来。** 静默跳过是本项目一直在防的失效模式——日志安静、程序照跑、
    事情没做，而使用者以为它在做。
    """
    if not mine.get("自动采矿"):
        return "关（不去收矿、也不雇佣）"
    parts = [f"每 {mine.get('检查间隔分钟')} 分钟去主城看一眼气泡"]
    every = mine.get("每打完几局检查一次") or 0
    if every:
        # 填 0 是关掉这一路。照样说「每 0 局」会让人以为它每局都跑。
        parts.append(f"或每打完 {every} 局")
    parts.append("有采完的矿就收、有空坑就雇")
    if mine.get("自动兑换黄金罗盘"):
        parts.append(
            f"顺带兑换黄金罗盘（每天最多 {mine.get('每天兑换个数')} 个，"
            f"钻石留够 {mine.get('钻石保留下限')} 才买）"
        )
    return "开：" + "，".join(parts)


def describe_claims(claims: dict) -> str:
    """`--check` 里那句「竞技币／挂机奖励」说明。

    **两样都关也要说出来。** 静默跳过是本项目一直在防的失效模式；何况这一节是
    后加的、整节可缺，「配置里根本没这一节」与「配了但关着」看起来一模一样，
    而前者需要去补一节配置、后者只要拨个开关。
    """
    on = [
        name
        for name, enabled in (
            ("竞技币", claims.get("自动领取竞技币")),
            ("挂机奖励", claims.get("自动领取挂机奖励")),
        )
        if enabled
    ]
    if not on:
        return "关（竞技币与挂机奖励都不领）"
    return f"开：每 {claims.get('领取间隔分钟')} 分钟领一次 " + "、".join(on)


def named_friend_gap(modes) -> str | None:
    """配了指定好友却没有名字图时返回那个名字，否则 ``None``。

    **这不是配置错误**（`config.py` 刻意不报错——报错会让程序起不来），而是
    一类静默失效：那一项永远轮不到，程序照跑、日志安静。与「配了没有卡片模板
    的技能」「配了没有字模的难度层」「配了没有图标的坐骑技能」同一套约定，
    代价就是必须在 `--check` 与配置界面里被点名。

    没开这一项时不算缺口——那是「没配」，不是「配了但用不了」。
    """
    from wechat_helper.friend_catalog import has_template

    if modes is None or not modes.named_friend:
        return None
    name = (modes.friend_name or "").strip()
    if not name or has_template(name):
        return None
    return name


def mount_plan_gaps(plan, skills) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """坐骑技能的两个缺口：`(配了但没图标, 有图标但没配波次)`。

    分开报是因为两者的处理方式完全不同：前者要补一张图标模板（在那之前那一条
    永远放不出去、且不报错），后者只要在界面上填个波次。与技能卡片那两类是
    同一套约定。
    """
    known = set(skills)
    missing = tuple(sorted(name for name in plan if name not in known))
    unused = tuple(name for name in skills if name not in plan)
    return missing, unused


#: 材料行现场读数用的出厂截图——**上线前必须实测过的那一张**，做成 `--check`
#: 的日常常驻检查（见模块 docstring「材料行：两套独立字模，读不出不猜」）。
_MISC_MATERIAL_SAMPLE = (
    Path(__file__).resolve().parents[1] / "用户游戏截图" / "装备洗炼" / "04洗炼页面.png"
)


def report_misc_tasks(settings) -> None:
    """``--check`` 里「杂项任务」一段：图腾洗炼开着时必须说清的三件事。

    1. **杂项开着 = 本次运行整块跳过合作模式**——不说的话，「怎么一整晚一局
       副本都没打」在日志里找不到原因，与「合作券不够改当队员是单向的」同一
       个理由（`config.MiscTaskSettings.active`）。
    2. **配了却缺名字模板的洗炼目标**：永远达不成且不报错，与缺卡片模板的
       技能、缺字模的难度层同一类（`effect_catalog.effects_without_templates`）。
    3. **材料行读不读得出**：它同时是刹车（拥有量 < 花费就停手）与心跳（判断
       洗没洗起来），读不出就等于两件事一起失明。这里现场用一张出厂截图跑一遍
       `ReforgeDetector`——把「上线前必须实测」做成日常常驻的检查，而不是
       只信一句「模板都在」。
    """
    from wechat_helper import effect_catalog
    from wechat_helper.reforge_detector import ReforgeDetector

    print("杂项任务")
    跳过合作模式 = (
        " —— **本次运行跳过合作模式**（当队长/当队员/接受战斗邀请三条路都不走）"
        if settings.active
        else ""
    )
    print(f"  启用：{'是' if settings.enabled else '否'}{跳过合作模式}")
    reforge = settings.reforge
    if settings.enabled and not reforge.enabled:
        # **必须看全两层**（见 `MiscTaskSettings.active` 说明）：`active` 已经把
        # 这种状态算成 False，`engine_router._misc_only` 因此为 False，
        # `_coop_running` 完全不受影响——合作模式照常跑。这里只说清「这一节
        # 配置未生效」，绝不能说「合作模式已让路」：那句话说的是 `active` 的
        # docstring 里那个**假设性的反例场景**（哪天有人误用裸 `enabled` 当
        # `misc_active` 的判据才会发生），当前实现全程用 `active`，那个场景
        # 根本不会发生——说了等于给一句确定的假话，人会以为副本不打了，
        # 实际照打。
        print("    ⚠ 图腾洗炼未开：这一节配置未生效（不影响合作模式），杂项任务整体等同于关闭")
    print(f"  图腾洗炼：{'开' if reforge.enabled else '关'}")
    if not reforge.enabled:
        return
    print(f"    洗炼位置：{'、'.join(reforge.slots)}")
    print(
        f"    洗炼目标：{'、'.join(reforge.targets)}"
        + ("（同时满足）" if reforge.match_all else "（任一满足）")
    )
    missing_effects = effect_catalog.effects_without_templates(reforge.targets)
    if missing_effects:
        print(f"    ⚠ 这几个目标没有名字模板，配了也永远达不成：{'、'.join(missing_effects)}")
        print("       补一张带该特效的洗炼页截图，裁进 装备特效/ 即可")
    if not _MISC_MATERIAL_SAMPLE.is_file():
        print(f"    ⚠ 材料行：找不到出厂截图 {_MISC_MATERIAL_SAMPLE}，这条检查跳过")
        return
    try:
        from PIL import Image

        with Image.open(_MISC_MATERIAL_SAMPLE) as image:
            snapshot = ReforgeDetector().detect(image.convert("RGB"))
    except Exception as exc:  # noqa: BLE001 —— 检查本身绝不能把 --check 带崩
        print(f"    ⚠ 材料行：现场识别失败（{exc}），去看 {_MISC_MATERIAL_SAMPLE}")
        return
    if snapshot.material_owned is None or snapshot.material_cost is None:
        print(
            "    ⚠ 材料行：读不出（拥有="
            f"{snapshot.material_owned}，花费={snapshot.material_cost}）"
            "——它是刹车也是心跳，读不出这条流水线多半跑不起来，去补字模"
        )
        return
    print(
        f"    材料行：读得出（拥有 {snapshot.material_owned} / 单次 {snapshot.material_cost}，"
        f"取自 {_MISC_MATERIAL_SAMPLE}）"
    )


def describe_misc_startup_notice(active: bool) -> str | None:
    """常驻入口启动时要不要多印一行「本次运行跳过合作模式」。

    「杂项任务开着」是本次运行的重大行为改变：只在 `--check` 里说、常驻入口
    一声不响的话，人直接 `python -m wechat_helper` 跑起来就看不到——那正是
    「怎么一整晚一局副本都没打」找不到原因的场景，与 CLAUDE.md 里合作券不够
    降级为队员那条「`--check` 与启动提示必须说清」同一个理由。

    判据用 `active`（`MiscTaskSettings.active`），与 `engine_router` 真正驱动
    跳过合作模式的判据一致——不是裸 `enabled`：只开外层没开洗炼时 `active`
    是 False，此时合作模式并未让路，不该提示。
    """
    if not active:
        return None
    return (
        "杂项任务（图腾洗炼）已开启：本次运行整块跳过合作模式"
        "（当队长/当队员/接受战斗邀请三条路都不走）"
    )


def preflight_check() -> dict:
    """起飞前检查：把**生产装配**真的跑一遍，并报出决定安全性的两个设置。

    只统计素材数量是不够的——真正容易坏的是那些按路径引用截图的清单
    （尤其 `config/星级模板取材.json` 引用 9 张棋盘截图）。装配失败在这里
    暴露，比等到实机启动时才炸要好得多。

    装配异常会被捕获并记进 `runner_error`，而不是抛出：这是一份**检查报告**，
    调用方应当看到全部结论，而不是在第一个问题上中断。
    """
    from collections import Counter
    import json

    from wechat_helper.star_detector import DEFAULT_MANIFEST

    report: dict = {}

    config = load_runtime_config()
    report["misc_tasks"] = config.misc_tasks
    report["client_size"] = tuple(config.client_size)
    report["dry_run"] = config.dry_run
    report["verbose_log"] = config.verbose_log
    report["window_title"] = config.window_title
    report["team_mode"] = config.team_mode.value
    report["accept_battle_invite"] = config.accept_battle_invite
    report["record_battle_results"] = config.record_battle_results
    report["play_as_captain"] = config.play_as_captain
    report["can_demote_to_member"] = config.play_as_member
    if config.play_as_captain and config.play_as_member:
        # 两个开关都开时的既定设计是「票券驱动轮换」。**现在只实现了单向的
        # 一半**：有票当队长，票用完转当队员；转过去之后本次运行内不再转回来。
        # 这一句必须说清楚是单向的——说成「轮换」的话，人会以为票券恢复后它
        # 自己会转回队长，然后对着「怎么一整晚都在当队员」找不到原因。
        report["role_rotation_pending"] = (
            "「当队长」「当队员」都开着：本次按队长起跑，"
            f"合作券不足 {CAPTAIN_TICKET_COST} 张时自动改当队员。"
            "**转过去就不再转回来**（重启才恢复当队长）；"
            "只想跑队员的话，把「当队长」改成 false"
        )
    report["merge_rules"] = config.merge_rules
    # 队长这一轮用哪几种方式招人。**键恒存在**（没配也在），理由与「难度层缺
    # 字模」同：只在有内容时才建键的话，「这一项没问题」与「这一项根本没查」
    # 在报告里长得一样。
    _captain_modes = config.roles["队长"].recruit_modes
    report["队长招募方式"] = tuple(
        name
        for name, on in (
            ("公开招募", _captain_modes.public if _captain_modes else True),
            ("工会招募", _captain_modes.guild if _captain_modes else False),
            ("好友招募", _captain_modes.friends if _captain_modes else False),
            ("指定好友招募", _captain_modes.named_friend if _captain_modes else False),
        )
        if on
    )
    report["指定好友"] = (
        _captain_modes.friend_name if _captain_modes else ""
    )
    report["指定好友缺图"] = named_friend_gap(_captain_modes)
    # 配了没有字模的难度层不会报错，只会永远勾不上：招募频道里那一行被判成
    # 「认不出」并跳过（`recruit_detector._row_layer` 刻意不凑最接近的）。配置
    # 界面能把这类层置灰，但控制台入口的使用者看不到界面，这里是唯一说得出这件
    # 事的地方。**键恒存在**（干净时为空元组）：条件性存在的键会让消费方不得不
    # 写 `.get()` 并自己猜一个默认值。
    from wechat_helper.difficulty_catalog import layers_without_templates

    # 日常任务·矿鼠之家。**键恒存在**（关掉时也在），理由与「难度层缺字模」同：
    # 条件性存在的键会让消费方不得不写 `.get()` 并自己猜一个默认值。
    _mine = config.daily_tasks.mine
    report["矿鼠之家"] = {
        "整节启用": config.daily_tasks.enabled,
        "自动采矿": _mine.auto_mine,
        "检查间隔分钟": _mine.check_interval_minutes,
        "每打完几局检查一次": _mine.check_every_games,
        "自动兑换黄金罗盘": _mine.auto_buy_compass,
        "每天兑换个数": _mine.daily_buy_quantity,
        "钻石保留下限": _mine.gem_floor,
    }
    # 顺手领的那两样。**键恒存在**，理由同上：整节可缺，而「没这一节」与
    # 「配了但关着」在报告里必须长得一样，消费方不该去猜默认值。
    _claims = config.daily_tasks.claims
    report["竞技场与挂机奖励"] = {
        "自动领取竞技币": _claims.arena_coin,
        "自动领取挂机奖励": _claims.idle_reward,
        "领取间隔分钟": _claims.interval_minutes,
    }
    from wechat_helper.daily_progress import DailyProgress as _DP

    report["今日已兑换罗盘"] = _DP(
        config.daily_compass_file,
        limit=_mine.daily_buy_quantity,
        label="每日罗盘",
    ).describe()
    report["难度层数"] = {
        role: settings.difficulty_layers for role, settings in config.roles.items()
    }
    # 接邀请那条路另有一套字模（浅底棕字，第三套），目前缺 4 与 6。**键恒存在**，
    # 理由同上：条件性存在的键会让消费方不得不写 `.get()` 并自己猜默认值。
    from wechat_helper.invite_layer_reader import MISSING_DIGITS, layers_without_glyphs

    report["邀请缺的数字"] = MISSING_DIGITS
    report["邀请缺字模的层"] = layers_without_glyphs(
        config.roles["队员"].difficulty_layers
    )
    report["难度层缺字模"] = {
        role: layers_without_templates(settings.difficulty_layers)
        for role, settings in config.roles.items()
    }
    # 同一类静默失效的另一半：配了却没有卡片模板的技能永远选不上（强化面板把那张卡
    # 判成「认不出」）。实测出厂配置里超过一半的条目属于这种，量级比难度层大得多。
    from wechat_helper.skill_catalog import (
        entries_without_templates,
        templates_not_configured,
    )

    _priorities = {
        role: tuple(
            f"{item.skill_name}_{item.hero_name}" for item in settings.skill_priorities
        )
        for role, settings in config.roles.items()
    }
    report["技能优先级条数"] = {role: len(items) for role, items in _priorities.items()}
    report["技能缺卡片模板"] = {
        role: entries_without_templates(entries)
        for role, entries in _priorities.items()
    }
    # 反方向的缺口：有模板、认得出，但没进优先级表，因而永远不会被主动选。
    # **这不是错误而是选择**，所以只提示不告警——但值得说出来：它不需要任何新素材。
    report["有模板未进优先级"] = {
        role: templates_not_configured(entries)
        for role, entries in _priorities.items()
    }
    # 坐骑技能：与技能卡片那两类完全对应的两个缺口。**认不出的技能名不是配置
    # 错误**（游戏加坐骑时「配置先写、模板后补」是正常的中间状态，报错会让程序
    # 起不来），代价就是它必须在这里被点名。
    from wechat_helper.mount_detector import mount_skills

    _mounts = mount_skills()
    report["坐骑技能清单"] = _mounts
    report["坐骑技能波次"] = {
        role: dict(settings.mount_plan) for role, settings in config.roles.items()
    }
    report["坐骑技能缺图标"] = {}
    report["坐骑技能未配波次"] = {}
    for role, settings in config.roles.items():
        missing, unused = mount_plan_gaps(settings.mount_plan, _mounts)
        report["坐骑技能缺图标"][role] = missing
        report["坐骑技能未配波次"][role] = unused
    report["post_action_delay_range_ms"] = (
        config.post_action_delay_min_ms,
        config.post_action_delay_max_ms,
    )
    from wechat_helper.daily_progress import DailyProgress

    report["daily_progress"] = DailyProgress(
        config.daily_progress_file, limit=config.daily_battle_limit
    ).describe()
    entries = json.loads(Path(DEFAULT_MANIFEST).read_text(encoding="utf-8"))
    covered = Counter((e["英雄"], e["星级"]) for e in entries)
    report["star_template_count"] = len(entries)
    from wechat_helper.game_catalog import heroes as _heroes

    report["star_class_total"] = len(_heroes()) * 4  # 英雄数 x 4 星；朝向不计入类别
    report["star_class_missing"] = sorted(
        f"{hero}{star}星"
        # **英雄名单取自素材目录**，不在这里另抄一份——抄一份的后果是新加英雄
        # 时这里悄悄漏掉，而「星级覆盖 N/16」会一直按旧的英雄数报，看不出缺口。
        for hero in __import__(
            "wechat_helper.game_catalog", fromlist=["heroes"]
        ).heroes()
        for star in (1, 2, 3, 4)
        if (hero, star) not in covered
    )
    # 缺口由手工精灵图合成补上，实际可识别的类别数要把它们算进来——只数
    # 真实取材会把「已覆盖」报少，让人以为还缺素材。
    from wechat_helper.star_detector import StarDetector

    detector = StarDetector.build()
    report["star_class_covered"] = len({(t.hero, t.star) for t in detector.templates})
    report["star_class_synthetic"] = sorted(
        f"{hero}{star}星"
        for hero, star in {(t.hero, t.star) for t in detector.templates if t.synthetic}
    )

    try:
        # 调**两个入口共用的那个装配函数**，而不是只 build 一个 runner：本函数的
        # 全部意义是「检查将要启动的东西」，而将要启动的是 build_capture_step()
        # 的产物。只 build runner 会漏掉 CaptureLoopStep 的接线与配置加载。
        build_capture_step(RuntimeController())
        report["runner_ok"] = True
    except Exception as exc:  # noqa: BLE001 - 检查报告要如实记录失败原因
        report["runner_ok"] = False
        report["runner_error"] = f"{type(exc).__name__}: {exc}"
    return report


def run_resident() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )
    # 必须在任何窗口查询或截图之前声明，否则 Windows 会对本进程做显示器
    # 虚拟化：GetClientRect 返回逻辑像素、ImageGrab 抓到降采样画面。实测在
    # 125% 缩放下真实 602x1125 的窗口被报成 482x900，锚点模板反而比搜索区大，
    # 所有识别失效且只表现为「页面状态 UNKNOWN」——根因藏得很深。
    dpi_level = enable_dpi_awareness()
    if dpi_level == "unaware":
        logging.warning(
            "无法声明进程 DPI 感知：若系统显示缩放不是 100%%，截图会被降采样，"
            "所有识别都不可信。请把显示缩放设为 100%% 后重试"
        )
    else:
        logging.info("已声明进程 DPI 感知：%s", dpi_level)

    controller = RuntimeController()
    stop_event = threading.Event()
    user32 = ctypes.windll.user32
    # 控制台入口自己注册热键，配置界面另有一份（绑在窗口句柄上，见 ui/hotkeys.py）。
    # **同一个 F8 只能被一处注册**，因此两个入口不能同时跑：先跑起来的那个占住热键，
    # 后启动的会在这里（或界面底栏）如实报注册失败。这不是缺陷，只是必须说清楚，
    # 否则表现是「按 F8 没反应」而两边都看不出原因。
    hotkey_registered = user32.RegisterHotKey(None, 1, 0x4000, START_HOTKEY)
    stop_registered = user32.RegisterHotKey(None, 2, 0x4000, STOP_HOTKEY)
    if not hotkey_registered or not stop_registered:
        if hotkey_registered:
            user32.UnregisterHotKey(None, 1)
        if stop_registered:
            user32.UnregisterHotKey(None, 2)
        raise OSError("无法注册 F8/F9 全局热键，可能已被其他程序占用")

    try:
        assembled = build_capture_step(controller)
    except Exception as exc:  # noqa: BLE001 - 配置/素材问题必须说清楚再退出
        user32.UnregisterHotKey(None, 1)
        user32.UnregisterHotKey(None, 2)
        logging.error("主循环装配失败，无法启动：%s", exc)
        raise
    runtime_config = assembled.config
    step = assembled.step

    logging.info("组队路线：%s", runtime_config.team_mode.value)
    misc_notice = describe_misc_startup_notice(runtime_config.misc_tasks.active)
    if misc_notice is not None:
        logging.warning(misc_notice)
    if runtime_config.dry_run:
        logging.info("dry_run=true：只记录日志，不会发送任何真实点击")
    else:
        # 这一条必须显眼。原先写成「dry_run=False（为真时只记录日志…）」，
        # 把最要紧的事说反了——读的人得先在脑子里取一次反才知道会不会真点。
        logging.warning(
            "dry_run=false：将发送真实鼠标点击并消耗挑战票。"
            "F8 暂停，F9 停止退出"
        )
    def worker() -> None:
        while not stop_event.is_set():
            report = step.run_once()
            if report is not None and report.outcome in _EXECUTED_OUTCOMES:
                # 点击会让画面进入切换过程，立刻抓下一帧只会拍到中间态——既浪费
                # 一次识别，又容易把过场误判成未知页面。实测点完「开始挑战」
                # 0.49 秒后截图，拍到的还是加载中的画面。
                #
                # 等待时长在配置区间内随机：固定间隔本身就是「非人操作」的特征。
                # 随机化不影响任何判定——等待只是让界面稳定，等多等少都不改变决策。
                time.sleep(runtime_config.next_post_action_delay_seconds())
            time.sleep(runtime_config.capture_interval_ms / 1000.0)

    thread = threading.Thread(target=worker, name="game-worker", daemon=True)
    thread.start()
    message = ctypes.wintypes.MSG()
    logging.info("程序已常驻，F8 启动/暂停，F9 停止并退出")
    try:
        while not stop_event.is_set() and user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:
                if message.wParam == 1:
                    controller.toggle()
                    logging.info("运行状态：%s", controller.state.value)
                elif message.wParam == 2:
                    controller.stop()
                    stop_event.set()
                    logging.info("程序已停止")
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
    finally:
        user32.UnregisterHotKey(None, 1)
        user32.UnregisterHotKey(None, 2)
        stop_event.set()
        thread.join(timeout=1)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="永远的蔚蓝星球窗口辅助工具")
    parser.add_argument("--check", action="store_true", help="只检查素材，不启动常驻程序")
    parser.add_argument(
        "--gui",
        action="store_true",
        help="打开配置界面（它同时也是运行入口；等同于 python -m wechat_helper.ui）",
    )
    args = parser.parse_args(argv)
    # **第一件事**：把输出切到 UTF-8。整份报告都是中文，而简中 Windows 控制台
    # 默认 GBK——报告里那个「⚠」会让 print 直接抛 UnicodeEncodeError，程序以
    # 退出码 1 结束在最后一行上。见 `wechat_helper.console`。
    use_utf8_output()
    # 打包版首次启动时，exe 旁边还没有 config/。**三条支路都要在读配置之前铺**
    # ——`--check` 与常驻入口同样会读配置。源码模式下这一句什么都不做。
    ensure_user_config()
    if args.gui:
        # 界面入口延后导入：它会拉起 PySide6，而控制台入口不该因为没装 Qt 就起不来。
        from wechat_helper.ui.__main__ import main as gui_main

        return gui_main()
    if not args.check:
        return run_resident()
    project_root = Path(__file__).resolve().parents[1]
    summary = build_asset_summary(project_root / "英雄")
    print("素材检查完成")
    print(f"单格英雄模板：{summary['hero_template_count']} 张")
    print(f"棋盘参考图：{summary['board_reference_count']} 张")

    report = preflight_check()
    print(
        f"星级模板：{report['star_template_count']} 条真实取材，"
        f"覆盖 {report['star_class_covered']}/{report['star_class_total']} 类"
        + (
            f"（其中 {'、'.join(report['star_class_synthetic'])} 由手工精灵图合成）"
            if report["star_class_synthetic"]
            else ""
        )
    )
    print(f"组队路线：{report['team_mode']}；窗口标题：{report['window_title']}")
    if "role_rotation_pending" in report:
        print(f"⚠ {report['role_rotation_pending']}")
    print(
        "记录战斗结果："
        + ("开（每局结算页存一张到 战斗记录/年-月-日/）" if report["record_battle_results"] else "关")
    )
    # 只说队员：队长自己发起、不进招募频道，它那一项恒为空，说了反而像漏配。
    print(f"队员难度筛选：{describe_difficulty_filter(report['难度层数']['队员'])}")
    print(
        "接受战斗邀请："
        + describe_battle_invite(
            accept=report["accept_battle_invite"],
            play_as_captain=report.get("play_as_captain", False),
            layers=tuple(report["难度层数"]["队员"]),
        )
    )
    if report["邀请缺字模的层"]:
        print(
            f"⚠ 这几层的邀请接不了：{'、'.join(report['邀请缺字模的层'])}"
            "　← 邀请弹框里的层数是第三套字形，还缺数字 "
            f"{'、'.join(report['邀请缺的数字'])} 的字模。"
            "碰到带这些数字的邀请截图就能补齐；在那之前这几层的邀请会被跳过（不会报错）"
        )
    _mine_report = report["矿鼠之家"]
    if not _mine_report["整节启用"]:
        print("日常任务·矿鼠之家：整节关闭")
    else:
        print(f"日常任务·矿鼠之家：{describe_mine_task(_mine_report)}")
        if _mine_report["自动兑换黄金罗盘"]:
            print(
                f"　　今日已兑换罗盘：{report['今日已兑换罗盘']}"
                "　← 一次只买一个；钻石读不出就一个都不买"
            )
        print(
            "日常任务·竞技场与挂机奖励："
            f"{describe_claims(report['竞技场与挂机奖励'])}"
            "　← 上一次领的时刻只记在内存里，重启会多领一次（最多白点两下）"
        )
    for role, missing in report["难度层缺字模"].items():
        if missing:
            print(
                f"⚠ {role} 配了没有字模的难度层：{'、'.join(missing)}"
                "　← 招募频道里认不出这些层，配了也永远勾不上（不会报错）。"
                "要用它们得先补 recruit_detector 的字模取材"
            )
    print(
        "技能优先级："
        + "，".join(
            f"{role} {count} 条" for role, count in report["技能优先级条数"].items()
        )
        + "　← 存在 config/方案/{角色}/{当前方案}.json 里，不在 用户设置.json"
    )
    for role, missing in report["技能缺卡片模板"].items():
        if missing:
            print(
                f"⚠ {role} 的技能优先级里有 {len(missing)} 条没有卡片模板、"
                f"永远选不上：{'、'.join(missing)}"
            )
            print(
                "    强化面板会把这些卡判成「认不出」。要用它们得先往 "
                "技能/提取卡片/英雄名/ 里补 技能名_英雄名.png"
            )
    for role, unused in report["有模板未进优先级"].items():
        if unused:
            print(
                f"· {role} 有 {len(unused)} 个技能认得出、但没进优先级表，"
                f"因而不会被主动选：{'、'.join(unused)}"
            )
            print(
                "    这一类不需要任何新素材，在配置界面的「技能优先级」页把它们"
                "从左栏加进右栏即可（要不要加由你决定）"
            )
    for role, plan in report["坐骑技能波次"].items():
        if plan:
            print(
                f"坐骑技能：{role} "
                + "，".join(f"{skill} 第{wave}波" for skill, wave in plan.items())
            )
        else:
            print(f"· {role} 一条坐骑技能波次都没配 = 整局不放技能")
    for role, missing in report["坐骑技能缺图标"].items():
        if missing:
            print(
                f"⚠ {role} 配的坐骑技能里有 {len(missing)} 个没有图标模板、"
                f"永远放不出去：{'、'.join(missing)}"
            )
            print("    要用它们得先往 坐骑技能/ 里补 技能名.png（从战斗页右侧那个六边形裁）")
    print("队长招募方式：" + "、".join(report["队长招募方式"]))
    if report["指定好友缺图"]:
        print(
            f"⚠ 配了「指定好友招募 → {report['指定好友缺图']}」，但没有他的名字截图，"
            "这一项永远轮不到而且不报错"
        )
        print(
            f"    把好友列表里那个名字裁下来存成 好友/{report['指定好友缺图']}.png"
            "（在参考尺度 598×1116 上裁）"
        )
    elif report["指定好友"] and "指定好友招募" not in report["队长招募方式"]:
        print(
            f"· 有「{report['指定好友']}」的名字图，但没开「指定好友招募」"
            "——认得出、不会用（要不要开由你决定）"
        )
    for role, unused in report["坐骑技能未配波次"].items():
        if unused:
            print(
                f"· {role} 有 {len(unused)} 个坐骑技能认得出、但没配波次，"
                f"因而不会被放：{'、'.join(unused)}"
            )
    print(
        f"客户区尺寸（配置值）：{report['client_size'][0]}x{report['client_size'][1]}"
        "　← 实机首帧会自检，不符会告警"
    )
    print(
        f"dry_run：{report['dry_run']}"
        + ("（只记日志，不发送真实点击）" if report["dry_run"] else "　⚠ 会发送真实鼠标点击")
    )
    rules = report["merge_rules"]
    print("英雄合成规则（自上而下优先，命中即止）：")
    order = rules.merge_priority
    print(
        f"  ① 棋盘僵局强制合成　（坐满且格子未开满 12 时，下面各项全部让路）"
    )
    print(
        f"  ② 场上英雄数下限：{rules.min_heroes_on_board or '不限制'}"
        "　（不够就谁都不合）"
    )
    print("  ③ 逐个英雄：")
    for hero, rule in sorted(rules.heroes.items()):
        print(
            f"       {hero}  最高{rule.max_star}星"
            f"  保留{rule.min_keep}个"
            f"  总星级{rule.max_total_star or '不限'}"
            f"  棋盘未满{'不合' if rule.merge_only_when_full else '照合'}"
        )
    # **顺序要单独印一行、而且要说清它两处都生效**：它原先叫「僵局合成顺序」、
    # 只在僵局里管用，这一行照旧写在①里的话，改动最大的那件事反而看不出来。
    print(
        f"  ④ 其余候选按合成优先级 {' > '.join(order) if order else '未指定 → 退回先合低星'}"
        "，同一英雄内先合低星"
    )
    if order:
        print(
            "     ← 这个顺序**僵局与常规局面都生效**；它压过「先合低星」，"
            "高星的高优先英雄会插到低星前面"
        )
    print(
        f"今日局数：{report['daily_progress']}"
        "　← 打满就暂停（票券还有也不打，暂停后不再截图），跨天自动清零"
    )
    print(
        f"体力门槛：打一局 {STAMINA_PER_BATTLE} 点，领双倍再额外 {STAMINA_PER_DOUBLE_REWARD} 点"
        f"（每 {RECOVER_SECONDS_PER_POINT // 60} 分钟恢复 1 点）"
    )
    print(
        f"　← 不够 {STAMINA_PER_BATTLE} 点就只做日常、合作模式等着；"
        f"够 {STAMINA_PER_BATTLE} 不够 {STAMINA_PER_BATTLE + STAMINA_PER_DOUBLE_REWARD} 时**照常打**，"
        "只是这一局跳过双倍。读不出体力时按「够用」处理"
    )
    # 这道闸不说出来的话是台安静的机器：它只在票用光那一刻改变行为，而那一刻
    # 人多半不在电脑前，事后只会看到「怎么整晚都在当队员」。
    print(
        f"合作券（队长票）：不足 {CAPTAIN_TICKET_COST} 张就不当队长"
        + (
            "，改当队员去蹭别人的队（队员不花这个）"
            if report["can_demote_to_member"]
            else "；配置里没开「当队员」，那时合作模式停手、日常任务照做"
        )
    )
    print(
        f"　← 连续 {DEMOTE_CONFIRM_FRAMES} 帧判定不够才降级（一次误读不该锁死整晚），"
        "读不出票数按「不够」处理；**本次运行内不再当队长**，重启即恢复"
    )
    low, high = report["post_action_delay_range_ms"]
    print(
        f"点击后等待：{low}~{high} 毫秒随机"
        + ("（两端相等 = 固定节奏）" if low == high else "　← 避免固定间隔的机械节奏")
    )
    # 说出来的理由：日志少了一大半是个**看得见的变化**，不说的话人会以为程序
    # 出了问题（「怎么只剩几行了」）。反过来开着时也要说，否则又会以为是它自己在刷屏。
    print(
        "详细日志：开　← 页面状态、动作意图、每一帧的合成决策都记（一局能有几百行）"
        if report["verbose_log"]
        else "详细日志：关　← 只留结果（点成了什么、合成了什么、这一局完了、为什么停手）；"
        "查问题时打开它。警告与错误不受影响"
    )
    report_misc_tasks(report["misc_tasks"])
    if report["runner_ok"]:
        print("主循环装配：通过（识别、决策、执行三层均可加载）")
    else:
        print(f"主循环装配：失败 —— {report['runner_error']}")
        return 1
    return 0
