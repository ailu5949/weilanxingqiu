# -*- coding: utf-8 -*-
"""配置加载与校验模块。

本模块负责：

- 从 ``config/runtime.json`` 加载运行时配置（窗口标题、热键、截图间隔、
  置信度阈值、截图缓存策略、`dry_run` 演练开关等），并做严格的格式与
  取值范围校验；
- 从 ``config/regions.json`` 加载所有界面区域的相对坐标（取值范围
  ``0.0～1.0``），并校验其合法性；
- 提供 ``CaptureConfig`` 数据类描述截图缓存参数，并支持由
  ``RuntimeConfig`` 派生构建；
- 复用 ``wechat_helper.policy.skill_policy.parse_skill_priorities`` 解析
  每个角色的「技能优先级」数组（格式、重复条目），不重复实现解析逻辑。

所有配置文件均要求 UTF-8 编码；读取时显式指定 ``encoding="utf-8"``，
校验失败时抛出携带中文说明的 :class:`ConfigError` 异常，便于在
Windows 环境下直接定位问题。
"""
from dataclasses import dataclass, field, replace
from typing import Mapping
from enum import Enum
from pathlib import Path
import json
import logging
import random
import re

from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    DEFAULT_MAX_STAR,
    DEFAULT_MIN_HEROES_ON_BOARD,
    HeroMergeRule,
    MergeRules,
)
from wechat_helper.policy.skill_policy import SkillPriority, parse_skill_priorities
from wechat_helper.policy.relogin_policy import MAX_WAIT_MINUTES, ReloginSettings
from wechat_helper.policy.transform_policy import MAX_TRANSFORMS_PER_BATTLE, TransformSettings
from wechat_helper.policy.arena_policy import ArenaSettings
from wechat_helper.policy.campaign_policy import (
    CampaignSettings, MODE_HISTORY, MODES, SCHEME_CHOICES, SCHEME_FOLLOW, SkillTrigger,
    TRIGGER_OFF, TRIGGERS,
)
from wechat_helper.policy.guild_policy import MAX_BARGAIN_HOUR
from wechat_helper.paths import runtime_root, writable_path
from wechat_helper.vision import Region
from wechat_helper.battle_pace import BattlePace, parse_battle_pace, delay_key, is_battle_state, summon_actions


class ConfigError(Exception):
    """配置文件校验失败时抛出的异常，异常信息始终为中文说明。"""


def _project_root() -> Path:
    """配置文件的根。

    源码运行时就是项目根（`wechat_helper` 包所在目录的上一级），与改动之前
    逐字相同；打包成 exe 之后是 **exe 所在目录**——配置必须留在包外面，否则
    界面上改了、保存了、也没报错，重启却全部复原（写进了下次启动就重建的解包
    目录）。判据只有 `paths.runtime_root()` 一处。
    """
    return runtime_root()


# 默认配置文件路径，均相对于项目根目录，调用方也可传入自定义路径覆盖。
DEFAULT_RUNTIME_CONFIG_PATH = _project_root() / "config" / "runtime.json"
#: 用户设置：日常要改的那些，中文键、自带「说明」。
#:
#: 与 `runtime.json` 分开是因为那里面混着两类东西——装好就别动的系统参数
#: （窗口标题、热键、置信度阈值、缓存策略）和打游戏时经常改的偏好（合成规则、
#: 每天局数、要不要真点）。改错前者会让程序跑不起来，而为了调后者又不得不
#: 天天打开同一个文件。两份合起来仍然装进同一个 `RuntimeConfig`，调用方无感。
DEFAULT_USER_CONFIG_PATH = _project_root() / "config" / "用户设置.json"
DEFAULT_REGIONS_CONFIG_PATH = _project_root() / "config" / "regions.json"


class TeamMode(Enum):
    """组队路线：整条自动化流程走哪一种组队方式（单选）。

    当前实现的是 `CAPTAIN_RECRUIT`——自己当队长，进合作模式后开新队伍、
    发布招募并一键邀请，等野队队友加入后发起挑战（见
    `wechat_helper.team_workflow.TeamWorkflowEngine`）。

    这是若干可能路线中的一条。将来若要支持别的路线（例如加入他人已开的
    队伍、与固定好友组队），在此枚举中新增成员，并在 `TeamWorkflowEngine`
    的路线分派处补上对应实现即可；未实现的取值不会被配置校验放行，
    因此不存在「配了一个模式却悄悄跑成另一条流程」的情况。
    """

    #: 自己当队长，招募野区队友。
    CAPTAIN_RECRUIT = "captain_recruit"

    #: 当队员，去招募频道抢别人已经开好的队。
    #:
    #: 与队长路线消耗的资源不同：队长花自己的挑战票，队员花的是队长的
    #: （加入队伍后那一页明写着「本次合作券由队长提供」）。
    MEMBER_JOIN = "member_join"


def _active_role(team_mode: TeamMode) -> str:
    """组队路线 → 这一局按哪个角色的方案跑。

    独立成函数是因为**加载期还没有 `RuntimeConfig` 实例**，而
    `RuntimeConfig.active_role` 又必须给运行期用；两处各写一遍
    `if team_mode is MEMBER_JOIN` 正是 `merge_rules` 漏接的由来。
    """
    return "队员" if team_mode is TeamMode.MEMBER_JOIN else "队长"


@dataclass(frozen=True)
class MineSettings:
    """矿鼠之家：隔一阵去把采完的矿收掉、把空坑重新雇上。

    两个触发条件（`check_interval_minutes` 与 `check_every_games`）是**或**的关系：
    任一到点就去主城看一眼那个气泡。按局数填 0 表示关掉这一路，只看时间。
    """

    auto_mine: bool
    #: 距上次检查超过多少分钟就去看一眼。矿的计时器实测 1~5 小时，30 分钟绰绰有余。
    check_interval_minutes: int
    #: 打完多少局去看一眼。0 = 不按局数触发。
    check_every_games: int
    #: 以下三项属于 P2（兑换黄金罗盘），**目前配了也不会生效**——缺购买确认弹框的
    #: 素材，没法给那一步做页面签名。先解析先存，界面上置灰注明，是为了避免
    #: 「界面上有、配置里没有」这种半截状态。
    auto_buy_compass: bool
    #: 一天买几个黄金罗盘。**上限 4 不是游戏规则**——游戏那边写的是「今日可购买 95/99」，
    #: 4 是经济上限：每买一个下一个就涨价，买到第 5 个就不划算了。
    daily_buy_quantity: int
    #: 钻石低于这个数就不买。钻石是硬通货，无上限自动花钱得留个刹车。
    gem_floor: int
    #: 好友喂养：拿友情萝卜去喂好友的矿鼠（`friend_feed_workflow`）。
    #: **可缺省，默认关**——这一项是后加的，设成必填会让升级前写好的配置起不来，
    #: 与「坐骑技能波次可以整节缺」同一条。
    feed_friends: bool = False
    #: 雇佣时白银罗盘优先：弹框默认选中数量非 0 的最高一档（彩虹＞黄金＞白银），白银每天
    #: 免费刷新、不用就浪费。开着时先点白银，白银是 0 再点黄金。**可缺省，默认关**
    #: （＝游戏默认的从高到低，行为与从前逐字相同）。
    silver_first: bool = False


@dataclass(frozen=True)
class CommonSettings:
    """「通用」一节：每天做一次就够的那几样（使用者 2026-10-05）。

    **整节可缺 = 都不做**，与「竞技场与挂机奖励」同一条——这一节是后加的，设成必填
    会让升级前写好的用户设置直接起不来。
    """

    #: 星球矿场：扫到「剩余次数」为 0（绝不花钻石买次数）。
    planet_mine_sweep: bool = False
    #: 遗迹夺宝：每天扫一次（按钮变成「挑战」就说明扫过了）。
    relic_hunt_sweep: bool = False
    #: 自动强化一次（**只为完成每日任务**，不是强化到金币不够）。
    enhance_once: bool = False
    #: 自动洗炼一次（同上）。
    reforge_once: bool = False


@dataclass(frozen=True)
class GuildSettings:
    """工会任务（使用者 2026-10-05）。**整节可缺 = 都不做。**

    任务奖励按间隔复查；每日捐献、美人鱼砍价各每天一次。
    """

    #: 公会任务弹窗里逐条领奖 + 三个进度宝箱。
    claim_tasks: bool = False
    #: 任务奖励可随时完成，按间隔复查；旧配置缺省两小时。
    claim_interval_minutes: int = 120
    #: 每日捐献：免费一次 + 钻石两次（次数写死，见 `guild_workflow.GEM_DONATIONS`）。
    donate: bool = False
    #: 美人鱼砍价，每天一次。砍完**不点「我要购买」**。
    bargain: bool = False
    #: 几点以后才去砍（0 = 立即，1~24 = 那个钟点以后）。砍价是公会里所有人一起砍
    #: 同一件商品，砍得越晚价格越低，所以使用者要能把自己这一刀留到晚上
    #: （2026-10-06）。判定见 `policy.guild_policy.bargain_due`。
    bargain_after_hour: int = 0
    #: 迷宫寻宝（公会 → 远征大厅，使用者 2026-12-18）。**只领奖励，不走格子、不打怪**。
    #: 领任务奖励：任务页里金黄的「领取」逐条点。
    maze_tasks: bool = False
    #: 领礼包：探索补给里免费的那两份（每日福利；每日特权礼需要广告会员）。
    maze_gift: bool = False
    #: 迷宫寻宝检查间隔（分钟）。行动力每小时回 1 点，任务与礼包每天刷新。
    maze_interval_minutes: int = 120
    #: 自动探索：翻开地图上没翻开的方块把行动力花掉（每块 1 点），遇荆棘先「请求互助」。
    #: 不点怪、不走格子之外的东西。缺省关。
    maze_explore: bool = False
    #: 每一趟最多翻几块。
    maze_explore_max: int = 10
    #: 广告会员：取自用户设置**顶层**的「广告会员」（全局开关，不属于这一节），
    #: 由 `load_runtime_config` 并进来，好让工会流程拿得到。会员可点广告按钮快速领取。
    ad_member: bool = False


@dataclass(frozen=True)
class ClaimSettings:
    """顺手领的那两样：竞技场的竞技币、首页黄金猪的挂机奖励。

    **共用一个间隔**，因为它们是同一类东西：进去点一下就走，没有任何判断，
    也不消耗任何资源。分成两个间隔要多一份配置、多一处界面、多一处说明，
    换来的只是「一个 120 一个 240」这种没人会用的自由度。

    两样都**不需要「有没有可领」的识别**：竞技币点了就领（攒了多少领多少），
    挂机奖励那颗按钮灰着点下去也什么都不会发生。少认一样东西就少一处会坏。
    """

    #: 竞技场：领地页左上角进去，点左下角那一大块。
    arena_coin: bool = False
    #: 挂机奖励：首页左侧那只黄金猪。**它在首页，不在领地页**，所以这一趟要多
    #: 走一次「领地 ↔ 首页」的来回。
    idle_reward: bool = False
    #: 隔多久领一次。挂机奖励最多攒 12 小时，竞技币按小时产出，两小时一次绰绰有余。
    interval_minutes: int = 120


@dataclass(frozen=True)
class DailyTaskSettings:
    """日常任务。**不分角色**，因此留在用户设置里、不进打法方案。

    方案装的是「这个角色怎么打副本」；矿是账号级的，队长队员共用同一个。混进方案
    的话，换个方案就会换掉采矿设置，而那两件事之间没有任何关系。
    """

    enabled: bool
    mine: MineSettings
    #: 竞技币与挂机奖励。**可整节缺**（= 两样都不领），见 `ClaimSettings`。
    claims: ClaimSettings = ClaimSettings()
    #: 每天做一次就够的那几样（星球矿场扫荡、遗迹夺宝扫荡）。**可整节缺**。
    common: CommonSettings = CommonSettings()
    #: 工会任务（领奖、捐献、砍价）。**可整节缺**。
    guild: GuildSettings = GuildSettings()
    #: 启动后**先把日常任务做一遍**，再去打副本。
    #:
    #: 不加这一项时，绕道要等「距上次检查够久」或「打够几局」，而两个计时器都从
    #: 启动那一刻起算——于是刚开机反而一定不去看矿，非要先打满一个间隔。开着它就是
    #: 反过来：开机先把矿收了、坑雇上，再开始打。只管开机第一趟，做完交还常规判定。
    #:
    #: **可缺省，默认关**。设成必填会让升级前写好的用户设置直接起不来，与
    #: 「坐骑技能波次可以整节缺」同一条。
    startup_first: bool = False


#: 六个装备部位。**顺序即执行顺序**，由游戏里底部六个图标从左到右定死，
#: 与使用者勾选的先后无关——写成「按勾选顺序」的话，同一份配置换个写法就换个行为。
REFORGE_SLOTS = ("项链", "戒指", "皇冠", "号角", "靴子", "铠甲")

#: 四个洗炼目标。前两个数特效条数，后两个比特效名字。
REFORGE_TARGETS = ("两条属性", "三条属性", "银币装", "图腾装")

REFORGE_MATCH_ANY = "任一满足"
REFORGE_MATCH_ALL = "同时满足"

#: 「图腾洗炼」启用时必须写全的项。理由与 `_CLAIM_REQUIRED_FIELDS` 一字不差：
#: 只写一半、剩下的悄悄取默认，会让「这项到底怎么设的」需要同时记住默认值才拼得出来。
_REFORGE_REQUIRED_FIELDS = ("洗炼位置", "洗炼目标", "目标判定")

_MISC_SECTION = "杂项任务"
_REFORGE_SECTION = "杂项任务 → 图腾洗炼"


@dataclass(frozen=True)
class TotemReforgeSettings:
    """图腾洗炼：洗哪几个部位、洗成什么样。"""

    enabled: bool = False
    #: 要洗的部位，已按 `REFORGE_SLOTS` 归一化排序。
    slots: tuple[str, ...] = ()
    #: 洗炼目标，已按 `REFORGE_TARGETS` 归一化排序。
    targets: tuple[str, ...] = ()
    #: True = 「同时满足」，False = 「任一满足」。
    match_all: bool = False


@dataclass(frozen=True)
class MiscTaskSettings:
    """杂项任务。**它开着时本次运行整块跳过合作模式**，见 `engine_router`。

    与日常任务并列、与合作模式互斥：人在洗炼页时进不了副本，这两件事表达不出
    「同时做」。
    """

    enabled: bool = False
    reforge: TotemReforgeSettings = TotemReforgeSettings()
    #: 配置里原本开着图腾洗炼、却因 `TOTEM_REFORGE_RETIRED` 被按关处理。只用来
    #: 提示（启动时说一句），不驱动任何行为。
    retired_requested: bool = False
    #: 杂项任务 → 擂鼓招募。一次性任务：招到券不足为止，做完其余功能照常。
    drum_recruit: bool = False

    @property
    def drum_active(self) -> bool:
        return self.enabled and self.drum_recruit

    @property
    def active(self) -> bool:
        """这条流水线到底有没有事情做。

        **必须看全两层。** 只看 `enabled` 的话，「开了杂项、关了洗炼」会静静地
        既不洗炼也不打副本（合作模式被跳过了，而杂项这边无事可做），
        而日志一切正常——`_daily_enabled` 那次「只看自动采矿」的翻版。
        """
        return self.enabled and self.reforge.enabled


def _parse_string_set(
    value: object, *, section: str, field: str, allowed: tuple[str, ...]
) -> tuple[str, ...]:
    """解析一个「从固定清单里挑几项」的数组，按清单顺序归一化。

    重复项**当场报错**而不是去重：与技能优先级里重复条目报错同一条——
    悄悄去重会让「我明明写了两遍」和「我写错了一个」长得一样。
    """
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError(f"用户设置的「{section} → {field}」必须是字符串数组")
    seen: list[str] = []
    for item in value:
        if item not in allowed:
            raise ConfigError(
                f"用户设置的「{section} → {field}」里有不认识的项「{item}」，"
                f"只能是：{'、'.join(allowed)}"
            )
        if item in seen:
            raise ConfigError(
                f"用户设置的「{section} → {field}」里「{item}」写了不止一次"
            )
        seen.append(item)
    if not seen:
        raise ConfigError(
            f"用户设置的「{section} → {field}」不能为空——一个都不勾的话，"
            f"这一项表达不出任何东西"
        )
    return tuple(name for name in allowed if name in seen)


def _parse_totem_reforge(value: object) -> TotemReforgeSettings:
    """解析并校验「图腾洗炼」。

    **关着时不校验里面**：人把开关关掉之后不该被里面的旧内容拦住，
    与「外层关着时不看内层」同一条。
    """
    if value is None:
        return TotemReforgeSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_REFORGE_SECTION}」必须是对象")
    enabled = value.get("启用")
    if not isinstance(enabled, bool):
        raise ConfigError(f"用户设置的「{_REFORGE_SECTION} → 启用」必须是 true 或 false")
    if not enabled:
        return TotemReforgeSettings()

    for name in _REFORGE_REQUIRED_FIELDS:
        if name not in value:
            raise ConfigError(f"用户设置的「{_REFORGE_SECTION}」缺少「{name}」")

    slots = _parse_string_set(
        value["洗炼位置"], section=_REFORGE_SECTION, field="洗炼位置", allowed=REFORGE_SLOTS
    )
    targets = _parse_string_set(
        value["洗炼目标"], section=_REFORGE_SECTION, field="洗炼目标", allowed=REFORGE_TARGETS
    )
    mode = value["目标判定"]
    if mode not in (REFORGE_MATCH_ANY, REFORGE_MATCH_ALL):
        raise ConfigError(
            f"用户设置的「{_REFORGE_SECTION} → 目标判定」只能是"
            f"「{REFORGE_MATCH_ANY}」或「{REFORGE_MATCH_ALL}」"
        )
    return TotemReforgeSettings(
        enabled=True, slots=slots, targets=targets, match_all=mode == REFORGE_MATCH_ALL
    )


#: 图腾洗炼已停用（使用者 2026-10-03 拍板：官方已改版，那一套不再需要）。
#:
#: **配置里写开还是关，一律按关处理，而且里面的内容不再校验。** 只在界面上置灰
#: 不够：旧配置可能开着它，而杂项任务一开，本次运行就整块跳过合作模式——整晚
#: 一局副本都不打；界面置灰之后人还关不掉它。也不能因为这一节写得不全就报错：
#: 那是一节已经不生效的内容，为它让程序起不来说不过去。
#:
#: 停用不是删掉：流水线的代码与测试原样留着，哪天要恢复，把它改回 False 即可。
TOTEM_REFORGE_RETIRED = True
TOTEM_REFORGE_RETIRED_NOTICE = "图腾洗炼已停用：官方已改版，配置里开着也一律按关闭处理"


def _parse_misc_tasks(value: object) -> MiscTaskSettings:
    """解析并校验「杂项任务」。**整节可缺 = 整块关掉。**"""
    drum = False
    if isinstance(value, dict) and value.get("启用") is True and "擂鼓招募" in value:
        section = value["擂鼓招募"]
        if not isinstance(section, dict) or not isinstance(section.get("启用"), bool):
            raise ConfigError(f"用户设置的「{_MISC_SECTION} → 擂鼓招募 → 启用」必须是 true 或 false")
        drum = section["启用"]
    if TOTEM_REFORGE_RETIRED:
        requested = (
            isinstance(value, dict)
            and value.get("启用") is True
            and isinstance(value.get("图腾洗炼"), dict)
            and value["图腾洗炼"].get("启用") is True
        )
        return MiscTaskSettings(enabled=drum, drum_recruit=drum, retired_requested=requested)
    if value is None:
        return MiscTaskSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_MISC_SECTION}」必须是对象")
    enabled = value.get("启用")
    if not isinstance(enabled, bool):
        raise ConfigError(f"用户设置的「{_MISC_SECTION} → 启用」必须是 true 或 false")
    if not enabled:
        # 外层关着时里面不校验——同上。
        return MiscTaskSettings(enabled=False)
    return MiscTaskSettings(
        enabled=True, drum_recruit=drum, reforge=_parse_totem_reforge(value.get("图腾洗炼")))


#: 抢队节奏能配的范围。**上下限都不是拍脑袋的**：
#:
#: - 次数上限 20——配了个大数等于没有闸，而这道闸挡的正是「点了没反应还一直点」
#:   （实机连点 11 下之后游戏窗口没了）；
#: - 休息下限 3 秒——0 秒是点满立刻清零重来，与「永远点下去」没有区别。
#:   **能配的最积极姿势也仍然得是一道闸**。
JOIN_ATTEMPTS_RANGE = (1, 20)
JOIN_REST_RANGE = (3.0, 300.0)

#: 抢队时「加入」那一颗的点击速度：**基本页那个「点击后等待」的倍率**，不是另一
#: 张绝对值表。再写一张表就有了第二份权威，改了基本页却发现抢队不跟着变，而谁说
#: 了算在配置里看不出来。倍率还让「中」= 1.0 = **与这个功能上线前逐字相同**。
#:
#: **快档的实际收益比看上去小**：真正卡住上限的是 `action_cooldown_seconds`
#: （0.5 秒，按动作名算），同一颗按钮两次之间再快也得隔半秒，早到的那一下会被门控
#: 以 `rejected_cooldown` 挡掉（好在门控拒绝不吃点击预算）。800~1600 → 400~800 是
#: 从约 0.95 秒缩到约 0.65 秒，不是快一倍。
JOIN_SPEED_SCALES = {"快": 0.5, "中": 1.0, "慢": 2.0}
JOIN_SPEED_DEFAULT = "中"
#: 队员路线「难度筛选」每隔几局重新确认一次（使用者 2026-10-09）。
#:
#: 原先**每局**都去招募频道打开「选择难度」弹框、读一遍勾选、再关掉，要多花几次点击与
#: 几秒钟——而难度筛选是游戏里的持久设置，不改的话上一局勾好的这一局还在。现在确认过一次
#: 之后沿用，每隔这么多局复核一次兜底；被队长请离、换角色时照样立刻重新确认。
#: 0 = 只在启动后确认第一次；1 = 每局都确认（这个功能之前的行为）。
DIFFICULTY_RECHECK_KEY = "难度每几局复核一次"
DEFAULT_DIFFICULTY_RECHECK_GAMES = 10
DIFFICULTY_RECHECK_RANGE = (0, 999)


@dataclass(frozen=True)
class JoinPace:
    """队员在招募频道里抢队的节奏：连点几下没进队就歇、歇多少秒再抢。

    **点击的快慢不在这里**——那由「点击后等待毫秒」加截图间隔加动作冷却叠出来
    （约 1.0~1.8 秒一下）。这里管的只是「连点几下算够了」与「歇多久」。
    """

    #: 连点几下「加入」还没进队就收手。
    attempts: int
    #: 收手之后歇多少秒。**不暂停**——招募列表自己在刷新，等一等就有新队伍，
    #: 而暂停会让整条挂机路线断掉（这一页的既定取舍是「读不出来也不暂停」）。
    rest_seconds: float
    #: 「加入」那一颗的点击速度：`快`／`中`／`慢`。**可缺省 = `中`**，所以只写了
    #: 前两项的配置行为一字不变。
    click_speed: str = JOIN_SPEED_DEFAULT
    #: 难度筛选每隔几局复核一次，见 `DIFFICULTY_RECHECK_KEY`。可缺省 = 10。
    difficulty_recheck_games: int = DEFAULT_DIFFICULTY_RECHECK_GAMES

    @property
    def delay_scale(self) -> float:
        """点击后等待的倍率。表在 `JOIN_SPEED_SCALES`。"""
        return JOIN_SPEED_SCALES[self.click_speed]


@dataclass(frozen=True)
class RuntimeConfig:
    """运行时配置：窗口信息、热键、截图、置信度、组队路线与各项行为开关。

    **所有面向用户的可调参数都集中在这里**，不散落到各模块的默认值中——
    将来做可视化界面时，UI 只需绑定这一个数据类即可枚举出全部可配置项。
    各检测器内部的算法阈值（模板匹配分数线等）不属于此列：那些是实现细节，
    调错会直接让识别失效，不应暴露给使用者。
    """

    #: 按哪些标题去找游戏窗口，**顺序即优先级**。
    #:
    #: 两条跑法：Windows 微信小程序（标题就是「永远的蔚蓝星球」）与安卓模拟器
    #: （雷电的顶层窗口标题是「雷电模拟器」，游戏名只是它画在标签页上的字，
    #: `GetWindowTextW` 读不到）。两个都开着时按这里的先后定，不按窗口 z 序
    #: ——否则「今天抓到哪一个」全看运气，而抓错的那个宽高比完全不同。
    #: 抖音版系统标题是「小游戏」：配置含本游戏名但未命中时，窗口层通过
    #: 同PID或douyin.exe程序身份确认可见小游戏，不要求用户添加宽泛标题。
    window_titles: tuple[str, ...]
    #: 各窗口客户区要裁掉的一圈 `(左, 上, 右, 下)`，按标题子串匹配；缺省不裁。
    #:
    #: 模拟器的客户区里混着它自己的壳（顶部标签栏、可能还有工具条），而全套区域
    #: 都是相对坐标——不裁掉就整体偏移。小程序那条路必须保持全 0。
    client_insets: dict[str, tuple[int, int, int, int]]
    client_size: tuple[int, int]
    start_hotkey: str
    stop_hotkey: str
    capture_interval_ms: int
    min_state_confidence: float
    cache_dir: Path
    save_error_screenshots: bool
    max_error_screenshots: int
    dry_run: bool
    team_mode: TeamMode
    #: 胜利结算是否领取双倍奖励。默认 False——它会额外消耗每日次数，
    #: 且可能需要观看广告，属于用户自行决定的行为。
    claim_double_reward: bool
    #: 发出邀请后等待队友的上限（秒），超时暂停交由人工处理。
    invite_timeout_seconds: float
    #: 宝箱页两次「点空白处关闭」之间的间隔（秒）。
    chest_retry_seconds: float
    #: 同一动作两次点击之间的最小间隔（秒），防止连点。
    action_cooldown_seconds: float
    #: 启动时是否把游戏窗口调整到 `client_size`。**默认关闭**。
    #:
    #: 微信小程序窗口**保持固定宽高比、但每次启动大小不同**（实测四次为
    #: 598×1116、600×1119、600×1120、603×1125，宽高比 0.5358~0.5362，
    #: 差异在 0.1% 以内即取整误差）。相对坐标本身完全不受尺寸影响，因此
    #: 归一化不是运行的必要条件，只是让模板匹配工作在与取材相同的尺度上。
    #:
    #: **默认关闭的原因**：当前 `client_size` 为 598×1062，比值 0.563，与实测
    #: 的 0.536 对不上；照它去调窗口，要么被窗口的宽高比约束拒绝，要么真把
    #: 画面压扁——后者会让所有模板失效。而 `client_size` 到底该填多少，取决于
    #: `GetClientRect` 是否包含那条标题栏，这只能实机测出来。等首帧自检报出
    #: 真实尺寸、`client_size` 据此改正之后，再打开本开关才有意义。
    normalize_window_size: bool
    #: 启动（按下启动热键）时是否把游戏窗口切到前台。默认开启。
    #:
    #: 启动热键通常是在终端里按的，此时键盘焦点还在终端上，而点击是发到屏幕
    #: 坐标的——前台门控会把第一个动作挡下来，日志只说「窗口不在前台」，而
    #: 使用者看着游戏就在眼前，很容易以为是误判（「置顶」只是画在最上层，与
    #: 持有焦点是两回事）。主动切一次可以省去这一步人工操作。
    #:
    #: 切换可能被系统拒绝（Windows 不允许后台进程随意抢焦点），届时会如实
    #: 告警并提示手动点击，而不是假装已经切好。
    focus_game_window: bool
    #: 页面认不出时，等待多久才暂停（秒）。
    #:
    #: 页面切换必然经过认不出的画面——加载页、过场动画、弹窗淡入。宽限期内
    #: **照样不产生任何动作**（看不懂的画面上永远不点），只是不停掉流程。
    #: 实测点完「开始挑战」后 0.49 秒截图，拍到的还是加载中的画面，当帧暂停
    #: 就等于每换一次页都要人工按 F8 恢复。置 0 恢复「立刻暂停」的旧行为。
    unknown_grace_seconds: float
    #: 成功执行一个动作后等待多久再抓下一帧（毫秒），**每次在区间内随机取值**。
    #:
    #: 等待本身的作用：点击会让画面进入切换过程，立刻截图只会拍到中间态——
    #: 既浪费一次识别，又容易把过场误判成未知页面。等界面稳定下来再看，
    #: 和人的操作节奏一致。
    #:
    #: 之所以是区间而不是定值：固定值意味着每两次点击的间隔完全一致，这种
    #: 规律性本身就是「非人操作」的特征。随机化不影响任何判定——等待只是让
    #: 界面稳定，等多等少都不改变决策，因此这是一处零风险的改动。
    #: 两端取相等即可关掉波动（排查问题时想固定节奏很有用）。
    post_action_delay_min_ms: int
    post_action_delay_max_ms: int
    #: 战斗内合成的全部规则，来自配置里的「英雄合成规则」一节。
    #:
    #: 这五项原先是平铺的顶层键（hero_max_star / hero_min_keep /
    #: hero_max_total_star / hero_merge_priority / min_heroes_before_merge），
    #: 看不出哪些属于同一组，也没地方写清楚它们之间的优先级。现在收进一个
    #: 带「说明」的小节，逐个英雄一组设置，配置文件本身即是文档。
    #:
    #: **这是当前生效角色的那一套**，等于 `roles[当前角色].merge_rules`。
    #: 队员路线尚未接入，因此现在恒为队长那套；调用方要按角色取时用 `roles`。
    merge_rules: MergeRules
    #: 合作模式**整块**要不要跑（`合作模式 → 启用`）。
    #:
    #: 与下面两个角色开关**不是一回事**：关掉整块表示「这次不打副本」，而
    #: 「两个角色都不跑」在配置文件里是另一种表达、界面上也是另外的开关。
    #: 这一项此前只被读来做校验、读完就丢了，装配层于是拿
    #: `play_as_captain or play_as_member` 去代替它——实机第一次跑就栽在这里：
    #: 使用者关掉整块只留日常任务，程序照样在主城点了「合作模式入口」去打副本。
    coop_enabled: bool
    #: 是否当队长（自己发起招募）。
    play_as_captain: bool
    #: 是否当队员（去别人的招募里找队伍）。
    play_as_member: bool
    #: 是否自动接受别人发来的战斗邀请。
    #:
    #: 这是**第三条进副本的路**——前两条是主动的（自己开队 / 去招募频道抢队），
    #: 这一条是被动的，所以三者只要开着一个，合作模式就不算「什么都不做」。
    #:
    #: **按难度筛，用的是队员那份难度层名单**（接邀请就是以队员身份开打，另配
    #: 一份的话两份不一致时没有任何提示）。队员那边一层都不勾时等于不限难度，
    #: 那时会被拉进任意层——这一点在运行日志、`--check` 与配置界面三处都要说出来。
    accept_battle_invite: bool
    #: 队员在招募频道抢队的节奏（`JoinPace`）。**整节可缺省**，缺了就是
    #: `team_workflow` 那两个常量——旧配置直接复制进新版本就该能跑。
    join_pace: "JoinPace"
    #: 逐角色的设置：`{"队长": RoleSettings, "队员": RoleSettings}`。
    #:
    #: 两个开关都打开时按**票券驱动**切换：有挑战票就当队长发起，票用完了转当
    #: 队员去蹭别人的队。两条路线消耗的是不同资源，按资源切换才不会出现「有票
    #: 却去蹭队」这种浪费。
    roles: Mapping[str, "RoleSettings"]
    #: 每天最多打几局（队长视角）。达到就停手，**票券还有也不打**。0 表示不限制。
    #:
    #: 进度**不写回本文件**：这里有「说明」注释块和使用者手工维护的配置，程序
    #: 反复重写它有三重风险——写入中途崩溃会毁掉整份配置、使用者正在编辑时会
    #: 互相覆盖、每局一次的重写会不断改动一个本该稳定的文件。因此上限在这里
    #: （人写、程序只读），进度另存 `每日局数文件`（只有程序写）。
    daily_battle_limit: int
    #: 开启后每局打完把结算页存一张；关闭则完全不写盘。
    record_battle_results: bool
    #: 战斗结果留档目录（系统参数：要改的是**记不记**，不是存到哪儿）。
    battle_result_dir: Path
    #: 当日局数的存放位置，相对项目根目录。跨天自动清零。
    daily_progress_file: Path
    #: 当日已兑换的黄金罗盘个数存哪儿。跨天自动清零。
    #:
    #: **为什么要另存而不是从游戏里读**：设计时写的是「已买数 = 99 − 弹框里那个
    #: 可购买数，游戏自己写着，不必另存计数文件」。实测推翻了它——「今日可购买
    #: 95/99」是**浅底深字**，而现有数字字模的掩码只保留白字与红字（买不起时变红），
    #: 会把它整个滤掉。钻石数倒是读得出（白字），所以真正的刹车「钻石保留下限」
    #: 仍然成立，这个计数器只管配额。
    daily_compass_file: Path
    #: 日常任务（目前只有矿鼠之家）。与合作模式并列，可以只开其中一个。
    daily_tasks: DailyTaskSettings
    #: 广告会员（用户设置顶层，全局开关；可缺省 = 否）：会员可以点任何广告的快捷按钮
    #: 直接领奖励而不看广告。眼下只有迷宫礼包的「每日特权礼」用到它。
    ad_member: bool = False
    #: 杂项任务。**可整节缺**（= 整块关掉）。它 `active` 时本次运行整块跳过合作模式。
    misc_tasks: MiscTaskSettings = MiscTaskSettings()
    #: 「变身术」一节（账号能力：有没有、每局几次、能变几星）。可缺省 = 原来的行为。
    transform: TransformSettings = TransformSettings()
    #: 顶号重连（用户设置「顶号重连」一节）。整节可缺 = 关。
    relogin: ReloginSettings = ReloginSettings()
    #: 画面规格：「小程序窗口」（默认）或「9:16应用窗口」（`frame_profile`）。
    frame_profile: str = "小程序窗口"
    #: 小程序窗口的宽高比偏离标准时自动把窗口拉回（默认开）。运行时配置可缺省。
    auto_fix_window_aspect: bool = True
    #: 竞技场对战（用户设置「竞技场」一节）。整节可缺 = 关。
    arena: ArenaSettings = ArenaSettings()
    #: 自动推主线历史关卡（用户设置「历史关卡」一节）。整节可缺 = 关。
    campaign: CampaignSettings = CampaignSettings()
    #: 按角色拆开的每天最多局数（队长局数／队员局数），0 表示不限制。`daily_battle_limit`
    #: 是旧字段，值等于队长局数，只为不动老调用方。
    captain_battle_limit: int = 0
    member_battle_limit: int = 0
    #: 日志要不要带明细（页面状态、动作意图、每一帧的合成决策）。
    #:
    #: **可缺省，默认关**：这一项是后加的，设成必填会让升级前写好的用户设置直接
    #: 起不来，与「坐骑技能波次可以整节缺」同一条。关掉之后剩下的是「结果」那一类
    #: ——点成了什么、合成了什么、这一局完了、为什么停手，见 `log_detail`。
    #:
    #: 摆在最后是 dataclass 的硬要求（带默认值的字段必须排在没默认值的后面），
    #: 不是按重要性排的。
    verbose_log: bool = False
    battle_pace: BattlePace = field(default_factory=BattlePace)
    #: 「合作模式 → 先打保卫宠物」：先打保卫宠物（只有入口不同，见 `pet_mode`），
    #: 宠物币打满后转打合作模式，跨天再从保卫宠物开始。
    pet_first: bool = False

    @property
    def active_role(self) -> str:
        """当前这一局按谁的打法跑：`"队员"` 或 `"队长"`。

        **按角色拆开的配置，每一项都要在装配层逐项接线**，而「哪个角色」这个
        判据一度散落成三处一模一样的 `if team_mode is MEMBER_JOIN`
        （`runner.py` 的技能优先级、坐骑波次，以及这里）。漏接一项时校验照过、
        日志照样安静——`merge_rules` 就是这么漏的：写死成队长，实机上当队员时
        整局用队长的合成规则，队员方案里逐个英雄的设置统统不生效。判据收成一份。
        """
        return _active_role(self.team_mode)

    def next_post_action_delay_seconds(self, action: str | None = None, *, state: str | None = None) -> float:
        """取一次「点击后等待多久」（秒），在配置区间内随机。

        两端相等时恒定返回该值，因此想固定节奏只需把 min/max 设成一样。

        战斗节奏里的独立区间优先；未覆盖的动作仍沿用全局值及原有倍率。
        两条运行入口都调用本方法，招募速度与准备召唤倍率维持原语义。

        `action` 缺省时不缩放，老调用方行为一字不变。
        """
        override = self.battle_pace.delays.get(delay_key(action, state))
        if override is not None:
            return random.randint(*override) / 1000.0
        base = random.randint(
            self.post_action_delay_min_ms, self.post_action_delay_max_ms
        ) / 1000.0
        if action is None:
            return base

        from wechat_helper.team_workflow import (
            ACTION_JOIN_TEAM,
            ACTION_SUMMON_FAST,
            FAST_SUMMON_DELAY_SCALE,
        )

        if action == ACTION_SUMMON_FAST:
            # 「准备完成」阶段铺场用的召唤：连点得快一些（使用者 2026-10-09）。
            return base * FAST_SUMMON_DELAY_SCALE
        if action != ACTION_JOIN_TEAM:
            return base
        return base * self.join_pace.delay_scale

    def next_capture_interval_seconds(self, state: str | None = None) -> float:
        interval = self.battle_pace.capture_interval_ms
        return (interval if interval is not None and is_battle_state(state) else self.capture_interval_ms) / 1000.0

    def action_cooldown_for(self, action: str, state: str | None = None, *, default_seconds: float | None = None) -> float:
        cooldown = self.battle_pace.summon_cooldown_ms
        if cooldown is not None and is_battle_state(state) and action in summon_actions():
            return cooldown / 1000.0
        return self.action_cooldown_seconds if default_seconds is None else default_seconds

    def describe_battle_pace(self) -> str:
        parts = [f"{key}={low}~{high}" for key, (low, high) in self.battle_pace.delays.items()]
        if self.battle_pace.capture_interval_ms is not None:
            parts.append(f"截图间隔={self.battle_pace.capture_interval_ms}毫秒")
        if self.battle_pace.summon_cooldown_ms is not None:
            parts.append(f"召唤冷却={self.battle_pace.summon_cooldown_ms}毫秒")
        for key, value in (("宝箱关闭等待", self.battle_pace.chest_wait_ms),
                           ("准备阶段最长", self.battle_pace.ready_max_ms)):
            if value is not None:
                parts.append(f"{key}={value}毫秒")
        if self.battle_pace.ready_fill_only:
            parts.append("准备阶段招满即开战：开启")
        return "；".join(parts) if parts else "全部沿用原有等待"


@dataclass(frozen=True)
class CaptureConfig:
    """截图缓存配置接口。

    `cache_dir` 既可以是相对路径（相对于程序运行目录），也可以是绝对路径。
    """

    interval_ms: int = 150
    save_frames: bool = False
    save_error_frames: bool = True
    cache_dir: Path = Path("cache")
    max_error_frames: int = 100


# 合法热键格式：字母 F 加数字（例如 F1～F24），仅校验格式本身，
# 是否与系统保留键（如 F12）冲突由运行时逻辑另行处理。
_HOTKEY_PATTERN = re.compile(r"^F([1-9]|1[0-9]|2[0-4])$")

def _parse_window_titles(value: object) -> tuple[str, ...]:
    """`window_title` 允许写一个字符串，也允许写一个数组。

    **字符串那种写法必须一直认**：使用者手上已有的 `runtime.json` 全是那种，
    改成只认数组等于升级即起不来——与「新加的配置节一律可缺省」是同一条纪律，
    那条纪律就是升级路径本身。

    空串会命中第一个可见窗口（`"" in 任何字符串` 恒为真），所以显式拒掉：
    那种错法的表现是「抓到了一个完全不相干的窗口」，比找不到窗口难查得多。
    """
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list) or not values:
        raise ConfigError(
            "运行时配置中的 window_title 必须是非空字符串，或非空的字符串数组"
            "（多条跑法时按先后定优先级）"
        )
    titles: list[str] = []
    for item in values:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(
                f"运行时配置中的 window_title 里有空项或非字符串：{item!r}"
            )
        titles.append(item.strip())
    return tuple(titles)


def _optional_bool(data: dict, key: str, default: bool) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"运行时配置中的 {key} 必须是布尔值")
    return value


def _parse_client_insets(value: object) -> dict[str, tuple[int, int, int, int]]:
    """`client_inset`：按窗口标题配「客户区要裁掉的一圈」，**整节可缺**。

    缺省等于一个像素都不裁，也就是微信小程序那条路的现状。
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(
            "运行时配置中的 client_inset 必须是「窗口标题 → [左, 上, 右, 下]」的对象"
        )
    insets: dict[str, tuple[int, int, int, int]] = {}
    for title, edges in value.items():
        if not isinstance(title, str) or not title.strip():
            raise ConfigError(f"运行时配置中的 client_inset 有空的窗口标题：{title!r}")
        if (
            not isinstance(edges, list)
            or len(edges) != 4
            or not all(isinstance(e, int) and not isinstance(e, bool) and e >= 0 for e in edges)
        ):
            # 负数等于往外扩，会把窗口外面的桌面抓进来当游戏画面。
            raise ConfigError(
                f"运行时配置中 client_inset[{title}] 必须是四个非负整数 "
                f"[左, 上, 右, 下]，当前值：{edges!r}"
            )
        insets[title.strip()] = (int(edges[0]), int(edges[1]), int(edges[2]), int(edges[3]))
    return insets


_RUNTIME_CONFIG_REQUIRED_KEYS = (
    "window_title",
    "client_size",
    "start_hotkey",
    "stop_hotkey",
    "capture_interval_ms",
    "min_state_confidence",
    "cache_dir",
    "save_error_screenshots",
    "max_error_screenshots",
    "battle_result_dir",
    "chest_retry_seconds",
    "action_cooldown_seconds",
    "normalize_window_size",
    "unknown_grace_seconds",
    "每日局数文件",
    "每日罗盘文件",
)

#: 用户设置里必须写全的项，用的是使用者在文件里看到的那些名字——报错时也用
#: 这些名字，不要拿内部字段名去说话。
_USER_CONFIG_REQUIRED_KEYS = (
    "演练模式",
    "记录战斗结果",
    "领取双倍奖励",
    "等待队友超时秒数",
    "点击后等待毫秒",
    "启动时切到前台",
    "合作模式",
    "日常任务",
)

#: 支持的角色。两者定位不同——队长偏辅助、队员偏输出，因此各带一套设置。
ROLE_NAMES = ("队长", "队员")

#: 每个角色必填的字段。刻意**按角色区分**而不是取并集：
#: 「难度层数」只对队员有意义（队长自己发起，不进招募频道筛难度），
#: 要求队长也写一份等于逼人填一个不会被读的值。
_ROLE_REQUIRED_FIELDS = {name: ("当前方案",) for name in ROLE_NAMES}

#: 方案文件里必须写全的项。**按角色区分**，理由同上：「难度层数」只对队员有意义。
_PRESET_REQUIRED_FIELDS = {
    "队长": ("技能优先级", "英雄合成规则"),
    "队员": ("技能优先级", "难度层数", "英雄合成规则"),
}

#: 方案根目录。`config/方案/{角色}/{名字}.json`。
DEFAULT_PRESET_ROOT = _project_root() / "config" / "方案"

#: 难度层名。招募频道里的标签是「合作模式-第10层」「合作模式-彩虹1层」，
#: 前缀恒定，配置只写后半截。用全名而不是数字，是因为**彩虹层放不进数字**。
_DIFFICULTY_LAYER_PATTERN = re.compile(r"^(第\d+层|彩虹\d+层)$")


#: 方案里那一节的键名。
_MOUNT_PLAN_KEY = "坐骑技能波次"
_MECHANISM_KEY = "机关技能"


def _parse_mechanism_plan(value: object, source: str):
    """解析「机关技能」：按城墙血量放定格时钟／爆燃改装。**整节可缺 = 一个都不放**。

    形如 ``{"爆燃改装": {"城墙血量低于": 0.95, "十秒内掉血超过": 0.03}, "定格时钟": {...},
    "开局保护秒数": 20}``。两条触发条件任写一条或两条，满足任一即放；写了的技能才放。
    """
    from wechat_helper.policy.mechanism_policy import MechanismPlan, MechanismRule, SKILLS

    if value is None:
        return MechanismPlan()
    if not isinstance(value, dict):
        raise ConfigError(f"{source} 的「{_MECHANISM_KEY}」必须是 JSON 对象")

    def ratio(raw, name, skill):
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 < raw <= 1:
            raise ConfigError(
                f"{source} 的「{_MECHANISM_KEY}」里「{skill}」的「{name}」必须是 0~1 之间的小数，实际是 {raw!r}"
            )
        return float(raw)

    rules = {}
    for skill in SKILLS:
        raw = value.get(skill)
        if raw is None:
            continue
        if not isinstance(raw, dict):
            raise ConfigError(f"{source} 的「{_MECHANISM_KEY}」里「{skill}」必须是 JSON 对象")
        rule = MechanismRule(
            hp_below=ratio(raw.get("城墙血量低于"), "城墙血量低于", skill),
            hp_drop=ratio(raw.get("十秒内掉血超过"), "十秒内掉血超过", skill),
        )
        if rule.hp_below is None and rule.hp_drop is None:
            raise ConfigError(f"{source} 的「{_MECHANISM_KEY}」里「{skill}」至少要写一个触发条件")
        rules[skill] = rule
    guard = value.get("开局保护秒数", 20)
    if isinstance(guard, bool) or not isinstance(guard, (int, float)) or guard < 0:
        raise ConfigError(f"{source} 的「{_MECHANISM_KEY}」里「开局保护秒数」必须是不小于 0 的数")
    return MechanismPlan(rules=rules, opening_guard=float(guard))


def _parse_mount_plan(value: object, source: str) -> dict[str, int]:
    """解析「坐骑技能波次」：技能名 → 从第几波起可以放。

    **整节可以缺**（返回空字典 = 一条都不放）。这是有意的向后兼容：使用者手上
    已有若干份方案文件，设成必填的话程序升级后直接起不来。与「英雄合成规则里
    列了某个英雄就必须写全四项」不矛盾——那条管的是同一节内部不许半吊子，
    而整节缺席的含义是明确的：这个功能不用。

    **技能名认不出不报错**，与「没有卡片模板的技能」同一条：游戏加坐骑时
    「配置先写、模板后补」是正常的中间状态，报错会让程序起不来。代价是静默
    失效，所以 `--check` 与配置界面必须点名说出来。

    波次必须是 **≥1 的整数**：波次从 1 起算，0 和负数没有对应的游戏状态。
    `bool` 要单独挡——它是 `int` 的子类，`True` 会被当成第 1 波悄悄放行。
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{source} 的「{_MOUNT_PLAN_KEY}」必须是 JSON 对象（技能名: 波次）")

    plan: dict[str, int] = {}
    for skill, wave in value.items():
        if not isinstance(skill, str) or not skill.strip():
            raise ConfigError(f"{source} 的「{_MOUNT_PLAN_KEY}」里有空的技能名")
        if isinstance(wave, bool) or not isinstance(wave, int) or wave < 1:
            raise ConfigError(
                f"{source} 的「{_MOUNT_PLAN_KEY}」里「{skill}」的波次必须是不小于 1 的"
                f"整数，实际是 {wave!r}"
            )
        plan[skill.strip()] = wave
    return plan


def _parse_difficulty_layers(value: object, role: str) -> tuple[str, ...]:
    """解析并校验「难度层数」。写错了要当场报错——否则只会表现为「一直找不到
    队伍」，那是最难查的一类症状。

    **空列表是合法的，含义是「不限难度，有队就进」**：队员路线此时整段跳过难度
    筛选，直奔招募列表最底部那个「加入」（`member_policy.difficulty_filter_applies`
    与没有难度控件的账号走的是同一条路）。这一项原先要求非空，理由写的是「一个都
    不勾等于筛不出任何队伍，程序会空转」——那个理由不成立，拦住的不是坏配置而是
    一个有人要用的配置。

    键本身仍然必填：**「没写」和「写了空」不能长得一样**。写了 `[]` 是明确表达
    「我就要不限」，缺了这个键才是漏填。
    """
    where = f"用户设置的「合作模式 → {role} → 难度层数」"
    if not isinstance(value, list):
        raise ConfigError(
            f"{where}必须是列表，例如 [\"第10层\", \"彩虹1层\"]；"
            "留空 [] 表示不限难度，有队就进"
        )
    seen: list[str] = []
    for item in value:
        if not isinstance(item, str) or not _DIFFICULTY_LAYER_PATTERN.match(item):
            raise ConfigError(
                f"{where}里的「{item}」格式不对，应形如「第10层」或「彩虹1层」"
            )
        if item in seen:
            raise ConfigError(f"{where}里的「{item}」重复了")
        seen.append(item)
    return tuple(seen)


#: 「矿鼠之家」这一节必须写全的项。缺项/多项都当场报错——半吊子状态（只写一半、
#: 剩下的悄悄取默认）会让「这项到底怎么设的」需要同时记住默认值才拼得出来，
#: 与「英雄合成规则」那四项是同一条。
_MINE_REQUIRED_FIELDS = (
    "自动采矿",
    "检查间隔分钟",
    "每打完几局检查一次",
    "自动兑换黄金罗盘",
    "每天兑换个数",
    "钻石保留下限",
)

#: 黄金罗盘一天最多买几个。**这不是游戏上限**——游戏那边写的是「今日可购买 95/99」。
#: 4 是**经济上限**：每买一个，下一个的钻石价就往上涨（实测第一个 48 钻、打 6.0 折），
#: 买到第 5 个就不划算了。使用者的原话：「一次性购买 4 个即可，超过了就不划算，
#: 这个一定要注意，切勿乱买」。
#:
#: 拿它当校验上限而不是只写进说明，是因为这一项**花的是钻石**——配错的代价是真金
#: 白银，而且花出去收不回来。配置里能填 99 的话，手滑多打一个 0 就是一次没法撤销的
#: 损失，这类项目值得在校验层拦一道。
MAX_DAILY_COMPASS_BUYS = 4


#: 「竞技场与挂机奖励」这一节必须写全的项。理由与 `_MINE_REQUIRED_FIELDS` 一字不差。
_CLAIM_REQUIRED_FIELDS = ("自动领取竞技币", "自动领取挂机奖励", "领取间隔分钟")

_CLAIM_SECTION = "日常任务 → 竞技场与挂机奖励"


def _parse_claims(value: object) -> "ClaimSettings":
    """解析并校验「竞技场与挂机奖励」。

    **整节可缺 = 两样都不领。** 这一项是后加的，设成必填会让升级前写好的用户设置
    直接起不来——与「坐骑技能波次可以整节缺」同一条。但**写了这一节就得写全**：
    只写一半、剩下的悄悄取默认，会让「这项到底怎么设的」需要同时记住默认值才拼
    得出来。缺省与半吊子是两回事，前者是「我没打算用」，后者是漏填。
    """
    if value is None:
        return ClaimSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_CLAIM_SECTION}」必须是对象")
    for name in _CLAIM_REQUIRED_FIELDS:
        if name not in value:
            raise ConfigError(f"用户设置的「{_CLAIM_SECTION}」缺少「{name}」")
    for name in ("自动领取竞技币", "自动领取挂机奖励"):
        if not isinstance(value[name], bool):
            raise ConfigError(
                f"用户设置的「{_CLAIM_SECTION} → {name}」必须是 true 或 false"
            )
    interval = value["领取间隔分钟"]
    if not _is_positive_int(interval):
        # 0 会让程序每一轮日常都去领一次——竞技币按小时产出，那样只是白跑路。
        raise ConfigError(
            f"用户设置的「{_CLAIM_SECTION} → 领取间隔分钟」必须是正整数"
        )
    return ClaimSettings(
        arena_coin=value["自动领取竞技币"],
        idle_reward=value["自动领取挂机奖励"],
        interval_minutes=interval,
    )


_COMMON_SECTION = "日常任务 → 通用"
_COMMON_KEYS = ("星球矿场扫荡", "遗迹夺宝扫荡", "自动强化一次", "自动洗炼一次")


def _parse_common(value: object) -> "CommonSettings":
    """「通用」。**整节可缺 = 都不做**；写了就得写全（与别处同一条）。"""
    if value is None:
        return CommonSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_COMMON_SECTION}」必须是对象")
    for name in _COMMON_KEYS:
        if name not in value:
            raise ConfigError(f"用户设置的「{_COMMON_SECTION}」缺少「{name}」")
        if not isinstance(value[name], bool):
            raise ConfigError(
                f"用户设置的「{_COMMON_SECTION} → {name}」必须是 true 或 false"
            )
    return CommonSettings(
        planet_mine_sweep=value["星球矿场扫荡"],
        relic_hunt_sweep=value["遗迹夺宝扫荡"],
        enhance_once=value["自动强化一次"],
        reforge_once=value["自动洗炼一次"],
    )


_GUILD_SECTION = "工会任务"
_GUILD_KEYS = ("领取任务奖励", "每日捐献", "美人鱼砍价")
#: 「迷宫寻宝」子节（2026-12-18）。**整节可缺 = 都不做**，写了的项也都可缺。
_MAZE_KEY = "迷宫寻宝"
_MAZE_BOOL_KEYS = ("领取任务奖励", "领取礼包", "自动探索")
#: 用户设置顶层的「广告会员」。可缺省 = 否。
_AD_MEMBER_KEY = "广告会员"
#: 「砍价时间」**可缺省**（= 立即购买）：它是后加的，设成必填会让升级前写好的
#: 配置直接起不来，与别处那条纪律一样。
_GUILD_BARGAIN_HOUR_KEY = "砍价时间"


def _parse_guild(value: object) -> "GuildSettings":
    """「工会任务」。**整节可缺 = 都不做**；写了就得写全（与别处同一条）。

    **它与「日常任务」并列、不在它下面**：界面上也是左侧导航的同级菜单
    （使用者 2026-10-05）。但跑的时候跟着日常那一趟走——公会就在领地页底栏上，
    任务奖励有独立检查间隔；捐献和砍价仍按当天完成记录判定。
    """
    if value is None:
        return GuildSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_GUILD_SECTION}」必须是对象")
    for name in _GUILD_KEYS:
        if name not in value:
            raise ConfigError(f"用户设置的「{_GUILD_SECTION}」缺少「{name}」")
        if not isinstance(value[name], bool):
            raise ConfigError(
                f"用户设置的「{_GUILD_SECTION} → {name}」必须是 true 或 false"
            )
    小时 = value.get(_GUILD_BARGAIN_HOUR_KEY, 0)
    if (
        isinstance(小时, bool)
        or not isinstance(小时, int)
        or not 0 <= 小时 <= MAX_BARGAIN_HOUR
    ):
        raise ConfigError(
            f"用户设置的「{_GUILD_SECTION} → {_GUILD_BARGAIN_HOUR_KEY}」必须是 "
            f"0~{MAX_BARGAIN_HOUR} 的整数（0 = 立即购买）"
        )
    间隔 = value.get("检查间隔分钟", 120)
    if not _is_positive_int(间隔) or 间隔 > 1440:
        raise ConfigError(
            f"用户设置的「{_GUILD_SECTION} → 检查间隔分钟」必须是 1~1440 的整数"
        )
    迷宫 = value.get(_MAZE_KEY, {})
    if not isinstance(迷宫, dict):
        raise ConfigError(f"用户设置的「{_GUILD_SECTION} → {_MAZE_KEY}」必须是对象")
    for name in _MAZE_BOOL_KEYS:
        if name in 迷宫 and not isinstance(迷宫[name], bool):
            raise ConfigError(
                f"用户设置的「{_GUILD_SECTION} → {_MAZE_KEY} → {name}」必须是 true 或 false"
            )
    探索上限 = 迷宫.get("每轮最多翻几块", 10)
    if not _is_positive_int(探索上限) or 探索上限 > 60:
        raise ConfigError(
            f"用户设置的「{_GUILD_SECTION} → {_MAZE_KEY} → 每轮最多翻几块」必须是 1~60 的整数"
        )
    迷宫间隔 = 迷宫.get("检查间隔分钟", 120)
    if not _is_positive_int(迷宫间隔) or 迷宫间隔 > 1440:
        raise ConfigError(
            f"用户设置的「{_GUILD_SECTION} → {_MAZE_KEY} → 检查间隔分钟」必须是 1~1440 的整数"
        )
    return GuildSettings(
        claim_tasks=value["领取任务奖励"],
        claim_interval_minutes=间隔,
        donate=value["每日捐献"],
        bargain=value["美人鱼砍价"],
        bargain_after_hour=小时,
        maze_tasks=迷宫.get("领取任务奖励", False),
        maze_gift=迷宫.get("领取礼包", False),
        maze_interval_minutes=迷宫间隔,
        maze_explore=迷宫.get("自动探索", False),
        maze_explore_max=探索上限,
    )


def _parse_daily_tasks(value: object, *, guild: object = None) -> "DailyTaskSettings":
    """解析并校验「日常任务」。报错一律用文件里那个中文名。

    **「工会任务」是顶层的一节**（与「日常任务」并列，界面上也是同级菜单），
    所以由调用方取好了传进来。装在 `DailyTaskSettings` 里是因为跑的时候它跟着
    日常那一趟走——**配置的层级与运行时的归属是两回事**，别为了对齐其中一个
    去改另一个。放在 `data["日常任务"]` 里面找的话，顶层那一节会被静默忽略：
    配了也不生效，而日志一切正常。
    """
    if not isinstance(value, dict):
        raise ConfigError("用户设置中的「日常任务」必须是对象")
    if "启用" not in value or not isinstance(value["启用"], bool):
        raise ConfigError("用户设置的「日常任务 → 启用」必须是 true 或 false")

    mine = value.get("矿鼠之家")
    if not isinstance(mine, dict):
        raise ConfigError("用户设置的「日常任务 → 矿鼠之家」必须是对象")
    for name in _MINE_REQUIRED_FIELDS:
        if name not in mine:
            raise ConfigError(f"用户设置的「日常任务 → 矿鼠之家」缺少「{name}」")

    for name in ("自动采矿", "自动兑换黄金罗盘"):
        if not isinstance(mine[name], bool):
            raise ConfigError(
                f"用户设置的「日常任务 → 矿鼠之家 → {name}」必须是 true 或 false"
            )

    interval = mine["检查间隔分钟"]
    if not _is_positive_int(interval):
        # 0 会让程序每一帧都想绕道，把整个挂机变成来回跑路。
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 检查间隔分钟」必须是正整数"
        )

    every_games = mine["每打完几局检查一次"]
    if not isinstance(every_games, int) or isinstance(every_games, bool) or every_games < 0:
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 每打完几局检查一次」必须是非负整数"
            "（0 表示不按局数触发，只看时间）"
        )

    buys = mine["每天兑换个数"]
    if (
        not isinstance(buys, int)
        or isinstance(buys, bool)
        or not 0 <= buys <= MAX_DAILY_COMPASS_BUYS
    ):
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 每天兑换个数」必须是 0~"
            f"{MAX_DAILY_COMPASS_BUYS} 的整数。这**不是游戏上限**（游戏写的是"
            "「今日可购买 95/99」），是经济上限：每买一个下一个就涨价，"
            f"买到第 {MAX_DAILY_COMPASS_BUYS + 1} 个就不划算了"
        )

    # 可缺省，默认关；写了就必须是布尔。缺省是为了让老配置照样起得来，
    # **但写错类型不能静默当假**——人明明配了却不生效，且没有任何提示。
    feed = mine.get("好友喂养", False)
    if not isinstance(feed, bool):
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 好友喂养」必须是 true 或 false"
        )

    silver_first = mine.get("白银罗盘优先", False)
    if not isinstance(silver_first, bool):
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 白银罗盘优先」必须是 true 或 false"
        )

    floor = mine["钻石保留下限"]
    if not isinstance(floor, int) or isinstance(floor, bool) or floor < 0:
        raise ConfigError(
            "用户设置的「日常任务 → 矿鼠之家 → 钻石保留下限」必须是非负整数"
        )

    # 可缺省，默认关；写了就必须是布尔。缺省是为了让升级前写好的配置照样起得来，
    # 但**写错类型不能放过**——静默当成假的话，人明明配了却不生效，且没有任何提示。
    startup_first = value.get("启动时先做一遍", False)
    if not isinstance(startup_first, bool):
        raise ConfigError(
            "用户设置的「日常任务 → 启动时先做一遍」必须是 true 或 false"
        )

    return DailyTaskSettings(
        enabled=value["启用"],
        startup_first=startup_first,
        claims=_parse_claims(value.get("竞技场与挂机奖励")),
        common=_parse_common(value.get("通用")),
        guild=_parse_guild(guild),
        mine=MineSettings(
            auto_mine=mine["自动采矿"],
            check_interval_minutes=interval,
            check_every_games=every_games,
            auto_buy_compass=mine["自动兑换黄金罗盘"],
            daily_buy_quantity=buys,
            gem_floor=floor,
            feed_friends=feed,
            silver_first=silver_first,
        ),
    )


def _is_number(value: object) -> bool:
    """判断值是否为 int/float，且排除 bool（Python 中 bool 是 int 子类）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _load_json_utf8(path: Path, description: str) -> object:
    """以 UTF-8 编码加载 JSON 文件，失败时抛出中文说明的 ConfigError。"""
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError as exc:
        raise ConfigError(f"{description}文件不存在：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{description}文件不是合法的 JSON：{path}，原因：{exc}") from exc


#: 「英雄合成规则 → 英雄 → xxx」里每项设置的取值范围与含义。
#: 取值上界都不是拍脑袋的：星级上界是游戏终态 4；保留数量上界是棋盘总格数
#: （再多就永远凑不出「多出两个」，等于该英雄彻底不合，那是「最高星级」该
#: 表达的意思）；总星级上界是 12 格全放 4 星，再高的上限永远够不着。
_HERO_RULE_FIELDS = {
    "最高星级": (1, DEFAULT_MAX_STAR),
    "最少保留": (0, BOARD_SLOT_COUNT),
    "总星级上限": (0, BOARD_SLOT_COUNT * DEFAULT_MAX_STAR),
}
_HERO_RULE_FLAGS = ("棋盘未满不合成",)
#: **可以不写**的逐英雄设置：名字 → (下界, 上界)，不写取 0（不限）。
#:
#: 「必须写全四项」那条挡的是半吊子配置；这一项是后加的，设成必填会让升级前
#: 写好的方案文件直接起不来——与「坐骑技能波次可以整节缺」同一条纪律。
_HERO_RULE_OPTIONAL = {"出现几星后停合": (0, DEFAULT_MAX_STAR)}
#: 同样可以不写的**开关**，不写取 false。「需要相连」（使用者 2026-10-08）：打开后这个英雄
#: 已经相连的个体合成／变身优先级最低——雷神的电弧只在相连时才有。
_HERO_RULE_OPTIONAL_FLAGS = ("需要相连", "僵局放宽最少保留")


def _parse_hero_rule(hero: str, value: object) -> HeroMergeRule:
    """解析单个英雄的四项设置。**必须写全**，不做逐字段回填。

    半吊子状态（列了英雄但只写一半、剩下的悄悄取默认）比写全麻烦不了多少，
    却会让「这个英雄到底怎么设的」需要同时记住默认值才拼得出来。宁可在这里
    报错，也不要留下看不出来的默认值。
    """
    if not isinstance(value, dict):
        raise ConfigError(f"「英雄合成规则 → 英雄 → {hero}」必须是对象")

    expected = set(_HERO_RULE_FIELDS) | set(_HERO_RULE_FLAGS)
    missing = sorted(expected - set(value))
    unknown = sorted(
        set(value) - expected - set(_HERO_RULE_OPTIONAL) - set(_HERO_RULE_OPTIONAL_FLAGS)
    )
    if missing:
        raise ConfigError(f"「英雄合成规则 → 英雄 → {hero}」缺少设置项：{'、'.join(missing)}")
    if unknown:
        raise ConfigError(f"「英雄合成规则 → 英雄 → {hero}」存在无法识别的设置项：{'、'.join(unknown)}")

    numbers = {}
    for field_name, (low, high) in _HERO_RULE_FIELDS.items():
        raw = value[field_name]
        if not isinstance(raw, int) or isinstance(raw, bool) or not (low <= raw <= high):
            raise ConfigError(
                f"「英雄合成规则 → 英雄 → {hero} → {field_name}」={raw!r} "
                f"必须是 {low}~{high} 的整数"
            )
        numbers[field_name] = raw

    for field_name, (low, high) in _HERO_RULE_OPTIONAL.items():
        raw = value.get(field_name, 0)
        if not isinstance(raw, int) or isinstance(raw, bool) or not (low <= raw <= high):
            raise ConfigError(
                f"「英雄合成规则 → 英雄 → {hero} → {field_name}」={raw!r} "
                f"必须是 {low}~{high} 的整数（0 表示不限）"
            )
        numbers[field_name] = raw

    for flag_name in _HERO_RULE_FLAGS:
        if not isinstance(value[flag_name], bool):
            raise ConfigError(
                f"「英雄合成规则 → 英雄 → {hero} → {flag_name}」必须是 true 或 false"
            )

    for flag_name in _HERO_RULE_OPTIONAL_FLAGS:
        if flag_name in value and not isinstance(value[flag_name], bool):
            raise ConfigError(
                f"「英雄合成规则 → 英雄 → {hero} → {flag_name}」必须是 true 或 false"
            )

    return HeroMergeRule(
        max_star=numbers["最高星级"],
        min_keep=numbers["最少保留"],
        max_total_star=numbers["总星级上限"],
        merge_only_when_full=value["棋盘未满不合成"],
        stop_after_star=numbers["出现几星后停合"],
        need_connected=bool(value.get("需要相连", False)),
        relax_keep_when_stuck=bool(value.get("僵局放宽最少保留", False)),
    )


#: 合成优先级那一项现在的名字，以及它的旧名。
#:
#: 它原先叫「僵局合成顺序」，因为当时只在棋盘僵局里生效。2026-08-09 起常规局面
#: 也按它挑英雄（使用者拍板），旧名就成了误导——**一个叫「僵局…」的配置项其实
#: 管着每一局的每一次合成**，正是这个项目一直在防的那种名字。
#:
#: 旧名仍然读得进来：使用者手上已有若干份方案文件，改名不该让程序升级后起不来
#: （与「坐骑技能波次可以整节缺」同一条）。界面保存时会写成新名。
MERGE_PRIORITY_KEY = "合成优先级"
MERGE_PRIORITY_LEGACY_KEY = "僵局合成顺序"


def _read_merge_priority(value: dict) -> tuple[str, object]:
    """取出合成优先级，返回 `(用的是哪个键名, 值)`。

    **两个都写时以新名为准并告警**：静默取一个的话，改了旧名却不生效这件事
    没有任何提示，而人会以为自己改的那份在跑。
    """
    if MERGE_PRIORITY_KEY in value:
        if MERGE_PRIORITY_LEGACY_KEY in value:
            logging.getLogger(__name__).warning(
                "「英雄合成规则」里「%s」与旧名「%s」同时存在，按新名那份跑——"
                "旧名那份不生效，建议删掉它",
                MERGE_PRIORITY_KEY,
                MERGE_PRIORITY_LEGACY_KEY,
            )
        return MERGE_PRIORITY_KEY, value[MERGE_PRIORITY_KEY]
    if MERGE_PRIORITY_LEGACY_KEY in value:
        return MERGE_PRIORITY_LEGACY_KEY, value[MERGE_PRIORITY_LEGACY_KEY]
    return MERGE_PRIORITY_KEY, []


def _parse_merge_rules(value: object) -> MergeRules:
    """解析配置里的「英雄合成规则」一节。

    `说明` 字段是写给人看的注释（JSON 没有注释语法），解析时跳过；它必须留在
    配置里——这套规则之间有优先级关系，光看字段名看不出来。
    """
    if not isinstance(value, dict):
        raise ConfigError("运行时配置中的「英雄合成规则」必须是对象")

    floor = value.get("场上英雄数下限", DEFAULT_MIN_HEROES_ON_BOARD)
    if not isinstance(floor, int) or isinstance(floor, bool) or not (0 <= floor <= BOARD_SLOT_COUNT):
        raise ConfigError(
            f"「英雄合成规则 → 场上英雄数下限」必须是 0~{BOARD_SLOT_COUNT} 的整数（0 表示不限制）"
        )

    key, order = _read_merge_priority(value)
    if not isinstance(order, list) or not all(
        isinstance(item, str) and item.strip() for item in order
    ):
        raise ConfigError(f"「英雄合成规则 → {key}」必须是英雄名字符串数组")
    if len(set(order)) != len(order):
        raise ConfigError(
            f"「英雄合成规则 → {key}」存在重复的英雄名——重复项永远轮不到，多半是漏删了"
        )

    heroes = value.get("英雄", {})
    if not isinstance(heroes, dict):
        raise ConfigError("「英雄合成规则 → 英雄」必须是「英雄名: 设置」的对象")
    parsed = {}
    for hero, rule in heroes.items():
        if not isinstance(hero, str) or not hero.strip():
            raise ConfigError("「英雄合成规则 → 英雄」存在空的英雄名")
        parsed[hero] = _parse_hero_rule(hero, rule)

    # 主C 可以不写（= 不冲三星）；写了就得是字符串，空串同样表示不用。
    carry = value.get("主C", "")
    if not isinstance(carry, str):
        raise ConfigError("「英雄合成规则 → 主C」必须是英雄名字符串（留空表示不用）")

    # 主C攒够后停合：可以不写（= 不用）。写了就是 {"数量": 0~12, "星级": 1~4}，数量 0 同样表示不用。
    enough = value.get("主C攒够后停合", {"数量": 0, "星级": 1})
    名 = "「英雄合成规则 → 主C攒够后停合」"
    if not isinstance(enough, dict):
        raise ConfigError(f"{名}必须是 {{\"数量\": 个数, \"星级\": 星级}} 的对象")
    enough_count, enough_star = enough.get("数量", 0), enough.get("星级", 1)
    if not isinstance(enough_count, int) or isinstance(enough_count, bool) or not 0 <= enough_count <= 12:
        raise ConfigError(f"{名} → 数量必须是 0~12 的整数（0 表示不用）")
    if not isinstance(enough_star, int) or isinstance(enough_star, bool) or not 1 <= enough_star <= 4:
        raise ConfigError(f"{名} → 星级必须是 1~4 的整数")

    copy_enabled = value.get("幻洛基复制", True)
    if not isinstance(copy_enabled, bool):
        raise ConfigError("「英雄合成规则 → 幻洛基复制」必须是true或false")
    return MergeRules(
        heroes=parsed,
        default_hero=HeroMergeRule(),
        min_heroes_on_board=floor,
        merge_priority=tuple(order),
        main_carry=carry.strip(),
        carry_enough_count=enough_count,
        carry_enough_star=enough_star if enough_count else 0,
        loki_copy_enabled=copy_enabled,
    )


#: 队长这一轮用哪几种方式招人。四个开关**不互斥**，至少开一个。
#:
#: 公开招募在邀请窗的「推荐」页签（发布招募 + 一键邀请），另外三种都在「好友」
#: 页签（公会招募 / 一键邀请 / 逐行的邀请）。所以「要不要切页签」是个派生问题，
#: 由 `needs_friends_tab` 回答，调用方不必自己拼这三个开关。
#:
#: **整节可以缺**（= 只开公开招募，也就是这个功能上线前的行为）：使用者手上已有
#: 若干份配置文件，设成必填会让程序升级后直接起不来——与「坐骑技能波次可以整节
#: 缺」同一条。
@dataclass(frozen=True)
class CaptainRecruitModes:
    public: bool = True
    guild: bool = False
    friends: bool = False
    named_friend: bool = False
    #: 指定好友的游戏名。要在 `好友/{名字}.png` 有一张名字截图才认得出来
    #: ——程序没有中文 OCR。没有图时那一项永远轮不到且**不报错**，由
    #: `--check` 与配置界面点名（与缺卡片模板的技能、缺字模的难度层同一类）。
    friend_name: str = ""

    @property
    def any_enabled(self) -> bool:
        return self.public or self.guild or self.friends or self.named_friend

    @property
    def needs_friends_tab(self) -> bool:
        """要不要切到「好友」页签。公开招募在「推荐」页签，另外三种都在好友页。"""
        return self.guild or self.friends or self.named_friend


_RECRUIT_MODE_KEY = "招募方式"
_RECRUIT_MODE_FIELDS = {
    "公开招募": "public",
    "工会招募": "guild",
    "好友招募": "friends",
    "指定好友招募": "named_friend",
}
_NAMED_FRIEND_KEY = "指定好友"


def _parse_recruit_modes(value: object) -> CaptainRecruitModes:
    """解析「合作模式 → 队长 → 招募方式」。缺席时返回默认（只开公开招募）。"""
    if value is None:
        return CaptainRecruitModes()
    if not isinstance(value, dict):
        raise ConfigError("用户设置的「合作模式 → 队长 → 招募方式」必须是对象")
    flags = {}
    for key, field_name in _RECRUIT_MODE_FIELDS.items():
        raw = value.get(key, False)
        if not isinstance(raw, bool):
            raise ConfigError(
                f"用户设置的「合作模式 → 队长 → 招募方式 → {key}」必须是 true 或 false"
            )
        flags[field_name] = raw
    name = value.get(_NAMED_FRIEND_KEY, "")
    if not isinstance(name, str):
        raise ConfigError(
            "用户设置的「合作模式 → 队长 → 招募方式 → 指定好友」必须是文字"
        )
    modes = CaptainRecruitModes(**flags, friend_name=name.strip())
    if not modes.any_enabled:
        raise ConfigError(
            "用户设置的「合作模式 → 队长 → 招募方式」四个开关至少要开一个，"
            "一个都不开的话这一局永远等不到队友"
        )
    if modes.named_friend and not modes.friend_name:
        raise ConfigError(
            "用户设置的「合作模式 → 队长 → 招募方式」开了「指定好友招募」，"
            "但「指定好友」是空的——这是漏填"
        )
    return modes


@dataclass(frozen=True)
class RoleSettings:
    """一个角色（队长／队员）的全部设置。

    队长偏辅助、队员偏输出，出英雄和技能的优先级本就不同，因此**两套各自独立**，
    不做任何字段级的互相回填——那会让「这个角色到底怎么设的」需要同时记住另一份
    才拼得出来，与 `HeroMergeRule` 整组沿用默认值是同一个理由。

    **这一整套来自该角色的「当前方案」文件**（`config/方案/{角色}/{名字}.json`），
    不在 `用户设置.json` 里——那边只记一个方案名。两个角色的方案互相独立，队长跑
    队长那份、队员跑队员那份，可以各自切换。

    技能表更早以前另存在 TXT 里、配置只记路径。那种存法出过一次很难查的事故：
    `runner.py` 读的是全局那份 `技能/技能选择优先级.txt`，**角色各自的那份从来
    没生效过**，而配置校验照样通过、日志照样安静。
    """

    name: str
    #: 该角色的技能优先级，按配置顺序，越靠前越优先。
    skill_priorities: tuple[SkillPriority, ...]
    merge_rules: MergeRules
    #: 队员要在招募频道里勾选的难度层，按配置顺序。队长恒为空元组。
    difficulty_layers: tuple[str, ...] = ()
    #: 坐骑技能 → 从第几波起可以放。**没列出的技能一律不放**。
    #: 空字典（含整节缺席）等于这个功能不启用。
    mount_plan: dict[str, int] = field(default_factory=dict)
    #: 机关技能（定格时钟、爆燃改装）按城墙血量放的规则；整节缺席 = 不放。
    mechanism_plan: object = None
    #: 队长这一轮用哪几种方式招人。**队员恒为 `None`**——这一项来自
    #: `用户设置.json` 的角色小节，不在方案文件里，因为它不是「怎么打」
    #: 而是「怎么找人」。
    recruit_modes: "CaptainRecruitModes | None" = None


#: 已废弃的键。留一条专门的报错，是因为它的症状会很难认：新解析器只会说
#: 「缺少『技能优先级』」，而使用者盯着文件里明明写着的「技能优先级文件」，
#: 只会以为程序读错了地方。
_OBSOLETE_SKILL_FILE_KEY = "技能优先级文件"


#: 方案名里绝不允许出现的东西。名字直接拼进文件路径，放行分隔符就能读到目录外面去。
#: 完整的取名规则（长度、Windows 保留名等）在 `config_presets.validate_preset_name`；
#: 这里只做**安全底线**，因为本模块不能反过来 import 那个模块（它 import 本模块）。
_UNSAFE_IN_PRESET_NAME = ("/", "\\", "..", "\x00")


def parse_role_preset(
    data: object, role: str, *, source: str = "方案"
) -> RoleSettings:
    """把一份方案内容解析成 :class:`RoleSettings`，不合法时抛 :class:`ConfigError`。

    **公开出来是给配置界面用的**：另存方案前要先确认它真的载得回来，而校验的唯一
    权威必须只有一份。界面自己写一套规则，必然出现「界面放行但程序起不来」的分歧日。

    `source` 只进报错文案，用来说清是哪一份方案出的问题——同名的键在两个角色下
    各有一份，不说清楚会让人对着另一个文件改半天。
    """
    if not isinstance(data, dict):
        raise ConfigError(f"{source} 的根节点必须是 JSON 对象")
    if _OBSOLETE_SKILL_FILE_KEY in data:
        raise ConfigError(
            f"{source} 还在用已废弃的「{_OBSOLETE_SKILL_FILE_KEY}」。技能顺序现在"
            "直接写在「技能优先级」数组里（一条一个「技能名_英雄名」，越靠前越优先），"
            "原来的 TXT 已经删除"
        )
    missing = [key for key in _PRESET_REQUIRED_FIELDS[role] if key not in data]
    if missing:
        raise ConfigError(f"{source} 缺少必填项：{'、'.join(missing)}")

    try:
        # 空数组是合法的——那表示「不主动选任何技能」，强化面板会走兜底选左侧第一张。
        # 这是个有意义的配置（比如还没补齐卡片模板时），不该拦。
        priorities = parse_skill_priorities(data["技能优先级"])
    except ValueError as exc:
        raise ConfigError(f"{source} 的「技能优先级」{exc}") from exc

    return RoleSettings(
        name=role,
        skill_priorities=priorities,
        merge_rules=_parse_merge_rules(data["英雄合成规则"]),
        difficulty_layers=(
            _parse_difficulty_layers(data["难度层数"], role)
            if "难度层数" in _PRESET_REQUIRED_FIELDS[role]
            else ()
        ),
        mount_plan=_parse_mount_plan(data.get(_MOUNT_PLAN_KEY), source),
        mechanism_plan=_parse_mechanism_plan(data.get(_MECHANISM_KEY), source),
    )


def role_preset_path(role: str, name: object, *, preset_root: Path) -> Path:
    """`config/方案/{角色}/{名字}.json`。名字不合法时抛 :class:`ConfigError`。"""
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"用户设置的「合作模式 → {role} → 当前方案」必须是非空的方案名")
    trimmed = name.strip()
    if any(token in trimmed for token in _UNSAFE_IN_PRESET_NAME):
        raise ConfigError(
            f"用户设置的「合作模式 → {role} → 当前方案」里有非法字符：{trimmed!r}"
        )
    return Path(preset_root) / role / f"{trimmed}.json"


def _parse_join_pace(coop: dict) -> "JoinPace":
    """「合作模式 → 队员 → 抢队节奏」。整节可缺省，缺了沿用出厂那两个数。

    默认值直接取 `team_workflow` 的常量而不是在这里再写一遍：两份数迟早不一致，
    而不一致的表现是「缺省时的行为」与「文档里写的」对不上，没有任何提示。
    """
    from wechat_helper.team_workflow import JOIN_RETRY_SECONDS, MAX_JOIN_ATTEMPTS

    member = coop.get("队员")
    section = member.get("抢队节奏") if isinstance(member, dict) else None
    if section is None:
        return JoinPace(attempts=MAX_JOIN_ATTEMPTS, rest_seconds=JOIN_RETRY_SECONDS)

    if not isinstance(section, dict):
        raise ConfigError("用户设置的「合作模式 → 队员 → 抢队节奏」必须是对象")

    # **写了这一节就要写全**：只写一半、剩下的悄悄取默认，会让「这一项到底配成
    # 什么样」需要同时记住默认值才拼得出来（与「英雄合成规则」那条同一个理由）。
    expected = {"连点几下没进队就歇", "歇多少秒再抢"}
    # 「点击速度」是**后加的、可缺省的**第三项：今天写好的配置只有前两项，
    # 升级后必须照样起得来（与「新加的节一律可缺省」同一条）。
    if set(section) - {"点击速度", DIFFICULTY_RECHECK_KEY} != expected:
        raise ConfigError(
            "用户设置的「合作模式 → 队员 → 抢队节奏」必须同时含"
            "「连点几下没进队就歇」与「歇多少秒再抢」两项"
        )

    attempts = section["连点几下没进队就歇"]
    低, 高 = JOIN_ATTEMPTS_RANGE
    if isinstance(attempts, bool) or not isinstance(attempts, int) or not 低 <= attempts <= 高:
        raise ConfigError(
            f"用户设置的「合作模式 → 队员 → 抢队节奏 → 连点几下没进队就歇」"
            f"必须是 {低}~{高} 之间的整数"
        )

    rest = section["歇多少秒再抢"]
    低秒, 高秒 = JOIN_REST_RANGE
    if not _is_number(rest) or not 低秒 <= float(rest) <= 高秒:
        raise ConfigError(
            f"用户设置的「合作模式 → 队员 → 抢队节奏 → 歇多少秒再抢」"
            f"必须是 {低秒:.0f}~{高秒:.0f} 之间的数。"
            f"再短就等于没有这道闸——点满立刻重来与一直点下去没有区别"
        )

    speed = section.get("点击速度", JOIN_SPEED_DEFAULT)
    if speed not in JOIN_SPEED_SCALES:
        # **静默当成中档是不行的**：人配了「极快」却毫无变化，且没有任何提示。
        raise ConfigError(
            "用户设置的「合作模式 → 队员 → 抢队节奏 → 点击速度」只能是"
            f"{'、'.join(JOIN_SPEED_SCALES)} 之一"
        )

    recheck = section.get(DIFFICULTY_RECHECK_KEY, DEFAULT_DIFFICULTY_RECHECK_GAMES)
    低局, 高局 = DIFFICULTY_RECHECK_RANGE
    if isinstance(recheck, bool) or not isinstance(recheck, int) or not 低局 <= recheck <= 高局:
        raise ConfigError(
            f"用户设置的「合作模式 → 队员 → 抢队节奏 → {DIFFICULTY_RECHECK_KEY}」"
            f"必须是 {低局}~{高局} 的整数（0 = 只在启动后确认一次，1 = 每局都确认）"
        )

    return JoinPace(
        attempts=attempts,
        rest_seconds=float(rest),
        click_speed=speed,
        difficulty_recheck_games=recheck,
    )


_ARENA_SECTION = "竞技场"
_ARENA_KEYS = ("启用", "检查间隔分钟", "快速战斗", "每天买票次数", "竞技扫荡")


def _parse_arena(value: object) -> ArenaSettings:
    """「竞技场」。**整节可缺 = 关**（加这一节之前的行为）。写了就得写全。

    与日常任务并列的一条绕道流水线（使用者 2026-10-05），流程见
    `docs/superpowers/specs/2026-10-05-竞技场-design.md`。「竞技扫荡」待实现，开了也不生效。
    """
    if value is None:
        return ArenaSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_ARENA_SECTION}」必须是对象")
    if set(value) != set(_ARENA_KEYS):
        raise ConfigError(
            f"用户设置的「{_ARENA_SECTION}」必须同时含"
            + "、".join(f"「{k}」" for k in _ARENA_KEYS) + "五项"
        )
    for 键 in ("启用", "快速战斗", "竞技扫荡"):
        if not isinstance(value[键], bool):
            raise ConfigError(f"用户设置的「{_ARENA_SECTION} → {键}」必须是 true 或 false")

    def _整数(键: str, 低: int, 高: int) -> int:
        v = value[键]
        if isinstance(v, bool) or not isinstance(v, int) or not 低 <= v <= 高:
            raise ConfigError(f"用户设置的「{_ARENA_SECTION} → {键}」必须是 {低}~{高} 之间的整数")
        return v

    return ArenaSettings(
        enabled=value["启用"],
        interval_minutes=_整数("检查间隔分钟", 1, 1440),
        quick_battle=value["快速战斗"],
        # 游戏里买票框写着「今日剩余 (k/5)」，一天最多 5 次。
        buy_tickets_per_day=_整数("每天买票次数", 0, 5),
        sweep=value["竞技扫荡"],
    )


_CAMPAIGN_SECTION = "历史关卡"
_CAMPAIGN_KEYS = ("启用", "每关最多打几次", "最多打几局")
#: 可缺省 = 历史关卡（加这一项之前的行为）。
_CAMPAIGN_MODE_KEY = "推图方式"
#: 下面这几项都可缺省 = 不领、不放。
_CAMPAIGN_DOUBLE_KEY = "领取双倍奖励"
_CAMPAIGN_PET_KEY = "宠物第几波全放"
_CAMPAIGN_SCHEME_KEY = "使用方案"
_CAMPAIGN_SKILL_KEYS = (("fire", "爆燃改装"), ("clock", "定格时钟"))


def _parse_skill_trigger(value: object, name: str) -> SkillTrigger:
    source = f"用户设置中的「{_CAMPAIGN_SECTION} → {name}」"
    if value is None:
        return SkillTrigger()
    if not isinstance(value, dict):
        raise ConfigError(f"{source}必须是对象")
    when = value.get("时机", TRIGGER_OFF)
    if when not in TRIGGERS:
        raise ConfigError(f"{source}的「时机」只能是 {'／'.join(TRIGGERS)}，实际是 {when!r}")
    wave = value.get("第几波", 3)
    if isinstance(wave, bool) or not isinstance(wave, int) or not 1 <= wave <= 99:
        raise ConfigError(f"{source}的「第几波」必须是 1~99 的整数")
    return SkillTrigger(when, wave)


def _parse_campaign(value: object) -> CampaignSettings:
    """「历史关卡」（自动推主线）。**整节可缺 = 关**。写了就得写全。

    选卡优先级与合成规则用合作模式当前那份方案，所以这里没有对应的项。
    """
    if value is None:
        return CampaignSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_CAMPAIGN_SECTION}」必须是对象")
    mode = value.get(_CAMPAIGN_MODE_KEY, MODE_HISTORY)
    if mode not in MODES:
        raise ConfigError(
            f"用户设置的「{_CAMPAIGN_SECTION} → {_CAMPAIGN_MODE_KEY}」必须是"
            + "或".join(f"「{m}」" for m in MODES)
        )
    scheme = value.get(_CAMPAIGN_SCHEME_KEY, SCHEME_FOLLOW)
    if scheme not in SCHEME_CHOICES:
        raise ConfigError(
            f"用户设置的「{_CAMPAIGN_SECTION} → {_CAMPAIGN_SCHEME_KEY}」只能是 "
            + "／".join(SCHEME_CHOICES)
        )
    optional = {"说明", _CAMPAIGN_MODE_KEY, _CAMPAIGN_DOUBLE_KEY, _CAMPAIGN_PET_KEY,
                _CAMPAIGN_SCHEME_KEY,
                *(name for _, name in _CAMPAIGN_SKILL_KEYS)}
    if set(value) - optional != set(_CAMPAIGN_KEYS):
        raise ConfigError(
            f"用户设置的「{_CAMPAIGN_SECTION}」必须同时含"
            + "、".join(f"「{k}」" for k in _CAMPAIGN_KEYS) + "三项"
        )
    if not isinstance(value["启用"], bool):
        raise ConfigError(f"用户设置的「{_CAMPAIGN_SECTION} → 启用」必须是 true 或 false")
    for 键, 低, 高 in (("每关最多打几次", 1, 20), ("最多打几局", 0, 999)):
        v = value[键]
        if isinstance(v, bool) or not isinstance(v, int) or not 低 <= v <= 高:
            raise ConfigError(
                f"用户设置的「{_CAMPAIGN_SECTION} → {键}」必须是 {低}~{高} 之间的整数")
    double = value.get(_CAMPAIGN_DOUBLE_KEY, False)
    if not isinstance(double, bool):
        raise ConfigError(f"用户设置中的「{_CAMPAIGN_SECTION} → {_CAMPAIGN_DOUBLE_KEY}」必须是 true/false")
    pet = value.get(_CAMPAIGN_PET_KEY, 0)
    if isinstance(pet, bool) or not isinstance(pet, int) or not 0 <= pet <= 99:
        raise ConfigError(f"用户设置中的「{_CAMPAIGN_SECTION} → {_CAMPAIGN_PET_KEY}」必须是 0~99 的整数")
    return CampaignSettings(
        claim_double=double, pet_wave=pet,
        scheme_role="" if scheme == SCHEME_FOLLOW else scheme,
        **{field: _parse_skill_trigger(value.get(name), name) for field, name in _CAMPAIGN_SKILL_KEYS},
        enabled=value["启用"], attempts_per_level=value["每关最多打几次"],
        max_battles=value["最多打几局"], mode=mode,
    )


def _parse_frame_profile(value: object) -> str:
    """「画面规格」。**可缺省 = 小程序窗口**（加这一项之前的行为）。

    9:16 应用窗口（使用者 2026-10-04）：那种软件里的游戏画面就是小程序画面去掉微信
    标题栏，所以不另做模板，只换算画面——见 `frame_profile`。
    """
    from wechat_helper.frame_profile import PROFILE_MINI, PROFILES

    if value is None:
        return PROFILE_MINI
    if value not in PROFILES:
        raise ConfigError(
            "用户设置的「画面规格」只能是" + "、".join(f"「{p}」" for p in PROFILES) + "之一"
        )
    return value


_RELOGIN_SECTION = "顶号重连"


def _parse_relogin(value: object) -> ReloginSettings:
    """「顶号重连」。**整节可缺 = 关**；写了就要写全「启用」与「等待分钟」。"""
    if value is None:
        return ReloginSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_RELOGIN_SECTION}」必须是对象")
    if set(value) != {"启用", "等待分钟"}:
        raise ConfigError(f"用户设置的「{_RELOGIN_SECTION}」必须同时含「启用」「等待分钟」两项")
    if not isinstance(value["启用"], bool):
        raise ConfigError(f"用户设置的「{_RELOGIN_SECTION} → 启用」必须是 true 或 false")
    minutes = value["等待分钟"]
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= MAX_WAIT_MINUTES:
        raise ConfigError(
            f"用户设置的「{_RELOGIN_SECTION} → 等待分钟」必须是 0~{MAX_WAIT_MINUTES} 之间的整数"
        )
    return ReloginSettings(enabled=value["启用"], wait_minutes=minutes)


_TRANSFORM_SECTION = "变身术"
_TRANSFORM_KEYS = ("启用", "每局次数", "最高可变星级", "从几星开始变")


def _parse_transform(value: object) -> TransformSettings:
    """「变身术」。**整节可缺 = 启用、每局 2 次、3 星到 3 星**（加这一节之前的行为）。

    它是**账号能力**，因人而异（使用者 2026-10-04）：有的玩家没有，有的每局只能变
    1 次；能变的星级也不同。所以进用户设置、不进打法方案——与坐骑同类，换方案不该
    改变「这个号能不能变身」。写了就得写全，理由与「抢队节奏」相同。
    """
    if value is None:
        return TransformSettings()
    if not isinstance(value, dict):
        raise ConfigError(f"用户设置中的「{_TRANSFORM_SECTION}」必须是对象")
    if set(value) != set(_TRANSFORM_KEYS):
        raise ConfigError(
            f"用户设置的「{_TRANSFORM_SECTION}」必须同时含"
            + "、".join(f"「{k}」" for k in _TRANSFORM_KEYS)
            + "四项"
        )
    enabled = value["启用"]
    if not isinstance(enabled, bool):
        raise ConfigError(f"用户设置的「{_TRANSFORM_SECTION} → 启用」必须是 true 或 false")

    def _整数(键: str, 低: int, 高: int) -> int:
        v = value[键]
        if isinstance(v, bool) or not isinstance(v, int) or not 低 <= v <= 高:
            raise ConfigError(
                f"用户设置的「{_TRANSFORM_SECTION} → {键}」必须是 {低}~{高} 之间的整数"
            )
        return v

    次数 = _整数("每局次数", 0, MAX_TRANSFORMS_PER_BATTLE)
    最高 = _整数("最高可变星级", 1, 4)
    最低 = _整数("从几星开始变", 1, 4)
    if 最低 > 最高:
        raise ConfigError(
            f"用户设置的「{_TRANSFORM_SECTION} → 从几星开始变」（{最低}）不能高于"
            f"「最高可变星级」（{最高}）——那样一个都挑不出来，变身术等于关着"
        )
    return TransformSettings(enabled=enabled, per_battle=次数, max_star=最高, min_star=最低)


def _parse_roles(value: object, path: Path, preset_root: Path) -> dict[str, RoleSettings]:
    """解析「合作模式」下的两个角色小节。

    小节里只有一个「当前方案」，真正的打法内容去 `config/方案/{角色}/` 下读。
    **两个角色各读各的**，互不影响。
    """
    if not isinstance(value, dict):
        raise ConfigError("用户设置中的「合作模式」必须是对象")
    missing = [name for name in ROLE_NAMES if name not in value]
    if missing:
        raise ConfigError(f"用户设置的「合作模式」缺少角色小节：{'、'.join(missing)}")

    roles: dict[str, RoleSettings] = {}
    for name in ROLE_NAMES:
        section = value[name]
        if not isinstance(section, dict):
            raise ConfigError(f"用户设置的「合作模式 → {name}」必须是对象")
        for field_name in _ROLE_REQUIRED_FIELDS[name]:
            if field_name not in section:
                raise ConfigError(f"用户设置的「合作模式 → {name}」缺少「{field_name}」")

        preset_path = role_preset_path(name, section["当前方案"], preset_root=preset_root)
        if not preset_path.is_file():
            # 报出**完整路径**而不只是方案名：方案是按角色分目录的，只说名字的话，
            # 「队长/冲榜.json 存在而队员/冲榜.json 不存在」这种情况看不出差别。
            raise ConfigError(
                f"用户设置的「合作模式 → {name} → 当前方案」指向的方案不存在："
                f"{preset_path}"
            )
        roles[name] = parse_role_preset(
            _load_json_utf8(preset_path, f"{name} 的方案"),
            name,
            source=f"方案「{section['当前方案']}」（{preset_path}）",
        )
        if name == "队长":
            # 「招募方式」来自**用户设置的角色小节**，不在方案文件里：它不是
            # 「怎么打」而是「怎么找人」，换打法方案不该换掉招募方式。
            roles[name] = replace(
                roles[name],
                recruit_modes=_parse_recruit_modes(section.get(_RECRUIT_MODE_KEY)),
            )
    return roles


def _parse_user_config(path: Path, preset_root: Path) -> dict:
    """加载并校验 `config/用户设置.json`，返回内部字段名到取值的字典。

    报错一律用**使用者在文件里看到的那些中文名**，不拿内部字段名去说话——
    看到「缺少 dry_run」的人得先知道它对应哪一项才找得到地方改。
    """
    data = _load_json_utf8(path, "用户设置")
    if not isinstance(data, dict):
        raise ConfigError(f"用户设置文件根节点必须是 JSON 对象：{path}")

    missing = [key for key in _USER_CONFIG_REQUIRED_KEYS if key not in data]
    if missing:
        raise ConfigError(f"用户设置缺少必填项：{'、'.join(missing)}（文件：{path}）")

    for name in ("演练模式", "领取双倍奖励", "启动时切到前台"):
        if not isinstance(data[name], bool):
            raise ConfigError(f"用户设置中的「{name}」必须是 true 或 false")

    coop = data["合作模式"]
    if not isinstance(coop, dict):
        raise ConfigError("用户设置中的「合作模式」必须是对象")
    for name in ("启用", "当队长", "当队员", "接受战斗邀请"):
        if name not in coop:
            raise ConfigError(f"用户设置的「合作模式」缺少「{name}」")
        if not isinstance(coop[name], bool):
            raise ConfigError(f"用户设置的「合作模式 → {name}」必须是 true 或 false")
    daily_tasks = _parse_daily_tasks(data["日常任务"], guild=data.get("工会任务"))
    广告会员 = data.get(_AD_MEMBER_KEY, False)
    if not isinstance(广告会员, bool):
        raise ConfigError(f"用户设置的「{_AD_MEMBER_KEY}」必须是 true 或 false")
    if 广告会员:
        daily_tasks = replace(daily_tasks, guild=replace(daily_tasks.guild, ad_member=True))
    misc_tasks = _parse_misc_tasks(data.get("杂项任务"))

    campaign = _parse_campaign(data.get(_CAMPAIGN_SECTION))

    if (
        not coop["启用"] and not daily_tasks.enabled and not misc_tasks.active
        and not campaign.enabled and not misc_tasks.drum_active
    ):
        # 原先这里是「合作模式关掉就报错」，理由写的是「目前只实现了合作模式
        # 这一项」。日常任务落地之后那个理由失效了：只跑采矿是个说得通的配置。
        # 杂项任务落地之后再扩一次：只做图腾洗炼同样说得通。现在拦的是
        # **三个都关掉**——那才是真正的什么都不做。
        停用说明 = (
            f"（{TOTEM_REFORGE_RETIRED_NOTICE}）" if misc_tasks.retired_requested else ""
        )
        raise ConfigError(
            "用户设置的「合作模式 → 启用」「日常任务 → 启用」「杂项任务」「历史关卡」全是"
            f"关着的，程序没有任何事情可做。至少开一个{停用说明}"
        )

    if (
        coop["启用"]
        and not coop["当队长"]
        and not coop["当队员"]
        and not coop["接受战斗邀请"]
    ):
        # 只在合作模式开着时才要求选一条路：这几个开关只对副本有意义，
        # 关着合作模式还强求选一个是个无谓的门槛。
        #
        # 原先只看「当队长」「当队员」两个。加进「接受战斗邀请」是因为它是**第三条
        # 进副本的路**——前两条主动（自己开队 / 去招募频道抢队），这一条被动。
        # 不加的话，「不主动找队、有人邀请就打」这个说得通的用法会被拦在门外，
        # 与「只跑采矿是合理用法」是同一个道理。
        raise ConfigError(
            "用户设置的「合作模式」里「当队长」「当队员」「接受战斗邀请」不能都是 false"
            "——那等于合作模式什么都不做。至少打开一个，或者把「合作模式 → 启用」关掉"
        )

    pet_first = coop.get("先打保卫宠物", False)
    if not isinstance(pet_first, bool):
        raise ConfigError("用户设置的「合作模式 → 先打保卫宠物」必须是 true 或 false")
    if pet_first and coop["启用"] and not coop["当队长"] and not coop["当队员"]:
        # 接受战斗邀请在打保卫宠物时不走（认的是合作的难度层）。
        raise ConfigError(
            "「合作模式 → 先打保卫宠物」开着时，「当队长」「当队员」至少开一个")

    captain_limit, member_limit = _parse_battle_limits(data)

    record_results = data["记录战斗结果"]
    if not isinstance(record_results, bool):
        raise ConfigError("用户设置中的「记录战斗结果」必须是 true 或 false")

    # 可缺省、默认关；写了就必须是布尔。缺省是为了让升级前写好的配置照样起得来，
    # 但**写错类型不能放过**——静默当成假的话，人明明配了却不生效，且没有提示。
    verbose_log = data.get("详细日志", False)
    if not isinstance(verbose_log, bool):
        raise ConfigError("用户设置中的「详细日志」必须是 true 或 false")

    timeout = data["等待队友超时秒数"]
    if not _is_number(timeout) or float(timeout) <= 0:
        raise ConfigError("用户设置中的「等待队友超时秒数」必须是正数")

    delay = data["点击后等待毫秒"]
    if not isinstance(delay, dict) or set(delay) != {"最短", "最长"}:
        raise ConfigError("用户设置中的「点击后等待毫秒」必须是含「最短」「最长」两项的对象")
    for name in ("最短", "最长"):
        value = delay[name]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(f"用户设置中的「点击后等待毫秒 → {name}」必须是非负整数")
    if delay["最短"] > delay["最长"]:
        raise ConfigError(
            "用户设置中的「点击后等待毫秒」最短不得大于最长（两者相等表示固定延迟、不做波动）"
        )

    try:
        # 顶层优先；旧配置写在「合作模式」下面。
        battle_pace = parse_battle_pace(data.get("战斗节奏", coop.get("战斗节奏")))
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    return {
        "battle_pace": battle_pace,
        "pet_first": pet_first,
        "dry_run": data["演练模式"],
        "daily_battle_limit": captain_limit,
        "captain_battle_limit": captain_limit,
        "member_battle_limit": member_limit,
        "record_battle_results": record_results,
        "verbose_log": verbose_log,
        "claim_double_reward": data["领取双倍奖励"],
        "invite_timeout_seconds": float(timeout),
        "post_action_delay_min_ms": delay["最短"],
        "post_action_delay_max_ms": delay["最长"],
        "focus_game_window": data["启动时切到前台"],
        "coop_enabled": coop["启用"],
        "play_as_captain": coop["当队长"],
        "play_as_member": coop["当队员"],
        "accept_battle_invite": coop["接受战斗邀请"],
        "join_pace": _parse_join_pace(coop),
        "roles": _parse_roles(coop, path, preset_root),
        "daily_tasks": daily_tasks,
        "ad_member": 广告会员,
        "misc_tasks": misc_tasks,
        "transform": _parse_transform(data.get(_TRANSFORM_SECTION)),
        "relogin": _parse_relogin(data.get(_RELOGIN_SECTION)),
        "frame_profile": _parse_frame_profile(data.get("画面规格")),
        "arena": _parse_arena(data.get(_ARENA_SECTION)),
        "campaign": campaign,
    }


def load_runtime_config(
    path: str | Path = DEFAULT_RUNTIME_CONFIG_PATH,
    *,
    user_path: str | Path = DEFAULT_USER_CONFIG_PATH,
    preset_root: str | Path = DEFAULT_PRESET_ROOT,
) -> RuntimeConfig:
    """加载并校验**两份**配置，合成一个 :class:`RuntimeConfig`。

    - `path`（`config/runtime.json`）——系统参数，英文键，一般不用碰；
    - `user_path`（`config/用户设置.json`）——日常要改的设置，中文键、自带说明；
    - `preset_root`（`config/方案/`）——每个角色的打法方案。用户设置里只记方案名，
      两个角色各读各的。

    分开是因为混在一起时，为了调一个游戏偏好就得打开那份「改错就跑不起来」的
    文件。调用方拿到的仍然是同一个数据类，感觉不到分了两份。

    校验失败（缺字段、类型错误、取值越界等）时抛出 :class:`ConfigError`。
    """
    config_path = Path(path)
    data = _load_json_utf8(config_path, "运行时配置")

    if not isinstance(data, dict):
        raise ConfigError(f"运行时配置文件根节点必须是 JSON 对象：{config_path}")

    missing_keys = [key for key in _RUNTIME_CONFIG_REQUIRED_KEYS if key not in data]
    if missing_keys:
        raise ConfigError(f"运行时配置缺少必填字段：{', '.join(missing_keys)}")

    user = _parse_user_config(Path(user_path), Path(preset_root))

    window_titles = _parse_window_titles(data["window_title"])
    client_insets = _parse_client_insets(data.get("client_inset"))

    client_size = data["client_size"]
    if (
        not isinstance(client_size, list)
        or len(client_size) != 2
        or not all(_is_positive_int(value) for value in client_size)
    ):
        raise ConfigError("运行时配置中的 client_size 必须是两个正整数 [宽, 高]")

    start_hotkey = data["start_hotkey"]
    stop_hotkey = data["stop_hotkey"]
    for field_name, hotkey_value in (("start_hotkey", start_hotkey), ("stop_hotkey", stop_hotkey)):
        if not isinstance(hotkey_value, str) or not _HOTKEY_PATTERN.match(hotkey_value):
            raise ConfigError(
                f"运行时配置中的 {field_name} 必须是形如 F8 的功能键名称（F1～F24），当前值：{hotkey_value!r}"
            )
    if start_hotkey == stop_hotkey:
        raise ConfigError("运行时配置中的 start_hotkey 与 stop_hotkey 不能相同")

    capture_interval_ms = data["capture_interval_ms"]
    if not _is_positive_int(capture_interval_ms):
        raise ConfigError("运行时配置中的 capture_interval_ms 必须是正整数（毫秒）")

    min_state_confidence = data["min_state_confidence"]
    if not _is_number(min_state_confidence) or not (0.0 <= float(min_state_confidence) <= 1.0):
        raise ConfigError("运行时配置中的 min_state_confidence 必须在 0.0～1.0 之间")

    cache_dir = data["cache_dir"]
    if not isinstance(cache_dir, str) or not cache_dir.strip():
        raise ConfigError("运行时配置中的 cache_dir 必须是非空字符串路径（可为相对或绝对路径）")

    save_error_screenshots = data["save_error_screenshots"]
    if not isinstance(save_error_screenshots, bool):
        raise ConfigError("运行时配置中的 save_error_screenshots 必须是布尔值")

    max_error_screenshots = data["max_error_screenshots"]
    if not _is_positive_int(max_error_screenshots):
        raise ConfigError("运行时配置中的 max_error_screenshots 必须是正整数")

    normalize_window_size = data["normalize_window_size"]
    if not isinstance(normalize_window_size, bool):
        raise ConfigError("运行时配置中的 normalize_window_size 必须是布尔值")

    unknown_grace_seconds = data["unknown_grace_seconds"]
    if not _is_number(unknown_grace_seconds) or float(unknown_grace_seconds) < 0:
        raise ConfigError("运行时配置中的 unknown_grace_seconds 必须是非负数（秒）")

    daily_compass_file = data["每日罗盘文件"]
    if not isinstance(daily_compass_file, str) or not daily_compass_file.strip():
        raise ConfigError("runtime.json 中的「每日罗盘文件」必须是非空字符串")
    daily_progress_file = data["每日局数文件"]
    if not isinstance(daily_progress_file, str) or not daily_progress_file.strip():
        raise ConfigError("运行时配置中的「每日局数文件」必须是非空路径字符串")

    seconds_fields = {"invite_timeout_seconds": user["invite_timeout_seconds"]}
    for field_name in ("chest_retry_seconds", "action_cooldown_seconds"):
        value = data[field_name]
        if not _is_number(value) or float(value) <= 0:
            raise ConfigError(f"运行时配置中的 {field_name} 必须是正数（秒）")
        seconds_fields[field_name] = float(value)

    # 路线由「当队长/当队员」两个开关决定，而不是系统参数里再配一份：路线属于
    # 「日常要改的」那一类，两处都能配就一定会有说不清以哪边为准的那天。
    # 整块关掉时这个值不参与任何决策（分派层根本不会去问合作模式引擎），
    # 但它仍要有个值——`RuntimeConfig` 是冻结数据类，没有「不适用」这一档。
    team_mode = _resolve_team_mode(
        play_as_captain=user["play_as_captain"], play_as_member=user["play_as_member"]
    )

    return RuntimeConfig(
        window_titles=window_titles,
        client_insets=client_insets,
        client_size=(int(client_size[0]), int(client_size[1])),
        start_hotkey=start_hotkey,
        stop_hotkey=stop_hotkey,
        capture_interval_ms=capture_interval_ms,
        min_state_confidence=float(min_state_confidence),
        # 四条**要写入**的路径统一在这里落实（`writable_path`）：源码模式原样
        # 不动，冻结后挂到 exe 旁边。放在解析这一处而不是各消费点，理由与本项目
        # 反复吃亏的那几次一样——同一个判据散成几处，迟早漏掉一处而且不报错。
        cache_dir=writable_path(cache_dir),
        save_error_screenshots=save_error_screenshots,
        max_error_screenshots=max_error_screenshots,
        dry_run=user["dry_run"],
        team_mode=team_mode,
        claim_double_reward=user["claim_double_reward"],
        normalize_window_size=normalize_window_size,
        auto_fix_window_aspect=_optional_bool(data, "auto_fix_window_aspect", True),
        focus_game_window=user["focus_game_window"],
        unknown_grace_seconds=float(unknown_grace_seconds),
        # **跟着当前角色走。** 这里一度写死成队长，注释挂着「队员路线尚未接入」
        # ——可队员路线早就上线了，于是当队员时整局用的是队长的合成规则，队员
        # 方案里逐个英雄的设置统统不生效，而日志还照着队长那份印，改了没反应
        # 也看不出原因（实测 2026-08-06 09:29 的日志里剑仙印着默认的「最少保留=1」，
        # 队员方案当时配的是 2）。
        merge_rules=user["roles"][_active_role(team_mode)].merge_rules,
        coop_enabled=user["coop_enabled"],
        pet_first=user["pet_first"],
        play_as_captain=user["play_as_captain"],
        play_as_member=user["play_as_member"],
        accept_battle_invite=user["accept_battle_invite"],
        join_pace=user["join_pace"],
        roles=user["roles"],
        daily_battle_limit=user["daily_battle_limit"],
        captain_battle_limit=user["captain_battle_limit"],
        member_battle_limit=user["member_battle_limit"],
        record_battle_results=user["record_battle_results"],
        verbose_log=user["verbose_log"],
        battle_result_dir=writable_path(data["battle_result_dir"]),
        daily_progress_file=writable_path(daily_progress_file),
        daily_compass_file=writable_path(daily_compass_file),
        daily_tasks=user["daily_tasks"],
        ad_member=user["ad_member"],
        misc_tasks=user["misc_tasks"],
        transform=user["transform"],
        relogin=user["relogin"],
        frame_profile=user["frame_profile"],
        arena=user["arena"],
        campaign=user["campaign"],
        post_action_delay_min_ms=user["post_action_delay_min_ms"],
        post_action_delay_max_ms=user["post_action_delay_max_ms"],
        battle_pace=user["battle_pace"],
        **seconds_fields,
    )


#: 每天最多局数的三个键。新版按角色拆成两个；旧的单个「每天最多局数」仍读得进来
#: （两个角色都用它），免得升级前写好的用户设置起不来。
_BATTLE_LIMIT_KEYS = ("队长每天最多局数", "队员每天最多局数")
_LEGACY_BATTLE_LIMIT_KEY = "每天最多局数"


def _parse_battle_limits(data: Mapping) -> tuple[int, int]:
    """(队长局数, 队员局数)，0 表示不限制。新键优先，缺了就退回旧键；都没有就报错。

    **报错用文件里的中文名**，并且要三个键都点到——只说「缺少每天最多局数」
    会让写了新键的人找不到该补哪个。
    """
    def check(name: str, value) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(f"用户设置中的「{name}」必须是非负整数（0 表示不限制）")
        return value

    legacy = data.get(_LEGACY_BATTLE_LIMIT_KEY)
    if legacy is not None:
        legacy = check(_LEGACY_BATTLE_LIMIT_KEY, legacy)
    limits = []
    for key in _BATTLE_LIMIT_KEYS:
        if key in data:
            limits.append(check(key, data[key]))
        elif legacy is not None:
            limits.append(legacy)
        else:
            raise ConfigError(
                f"用户设置缺少「{key}」（或旧的「{_LEGACY_BATTLE_LIMIT_KEY}」）：0 表示不限制"
            )
    return limits[0], limits[1]


def _resolve_team_mode(*, play_as_captain: bool, play_as_member: bool) -> TeamMode:
    """把「当队长/当队员」两个开关翻译成本次运行实际要跑的路线。

    **两个开关不是互斥的**——两条路线消耗的资源不同（队长花自己的挑战票，
    队员花的是队长的），同时打开是合理配置。同时打开时的既定设计是按票券驱动
    轮换：有挑战票就当队长发起，票用完转当队员去蹭别人的队。

    **轮换目前还没实现**，因此同时打开时暂按队长跑，并由调用方在启动时明确
    提示一句。这里刻意不报错：报错等于否掉一个使用者明确要的配置；但也不能
    一声不吭地只跑一条——那样票打完就停住，而日志上看不出任何异常。
    """
    return TeamMode.MEMBER_JOIN if (play_as_member and not play_as_captain) else TeamMode.CAPTAIN_RECRUIT


def load_regions_config(path: str | Path = DEFAULT_REGIONS_CONFIG_PATH) -> dict[str, Region]:
    """加载并校验 `config/regions.json`，返回 ``{区域名: Region}``。

    每个区域必须是 ``[x, y, width, height]`` 四元数组，取值范围
    ``0.0～1.0``，且 ``x + width``、``y + height`` 不能超过 1.0。
    """
    config_path = Path(path)
    data = _load_json_utf8(config_path, "区域配置")

    if not isinstance(data, dict) or not data:
        raise ConfigError(f"区域配置文件必须是非空的键值对象：{config_path}")

    regions: dict[str, Region] = {}
    for name, value in data.items():
        if not isinstance(value, list) or len(value) != 4:
            raise ConfigError(f"区域「{name}」必须是包含 4 个数值的数组 [x, y, width, height]")

        x, y, width, height = value
        for field_name, field_value in (("x", x), ("y", y), ("width", width), ("height", height)):
            if not _is_number(field_value):
                raise ConfigError(f"区域「{name}」的 {field_name} 必须是数字")
            if not (0.0 <= float(field_value) <= 1.0):
                raise ConfigError(f"区域「{name}」的 {field_name}={field_value} 超出 0.0～1.0 范围")

        if x + width > 1.0 + 1e-6:
            raise ConfigError(f"区域「{name}」的 x + width = {x + width} 超出画面右边界")
        if y + height > 1.0 + 1e-6:
            raise ConfigError(f"区域「{name}」的 y + height = {y + height} 超出画面下边界")

        regions[name] = Region(float(x), float(y), float(width), float(height))

    return regions


def build_capture_config(runtime_config: RuntimeConfig, *, save_frames: bool = False) -> CaptureConfig:
    """由 :class:`RuntimeConfig` 派生出 :class:`CaptureConfig`。

    `save_frames`（是否保存每一帧截图）在 `runtime.json` 中未提供对应字段，
    默认关闭，调用方可按需通过关键字参数开启。
    """
    return CaptureConfig(
        interval_ms=runtime_config.capture_interval_ms,
        save_frames=save_frames,
        save_error_frames=runtime_config.save_error_screenshots,
        cache_dir=runtime_config.cache_dir,
        max_error_frames=runtime_config.max_error_screenshots,
    )
