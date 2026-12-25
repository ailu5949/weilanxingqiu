"""战斗节奏（全部战斗共用）的等待参数；未覆盖的项目继续跟随原有全局设置。

原先只管合作战斗，2026-12-25 起主线／历史关卡与竞技场也按这一份走（用户设置顶层「战斗节奏」，
旧位置「合作模式 → 战斗节奏」仍然读得进来）。
"""
from dataclasses import dataclass, field
from typing import Mapping

DELAY_KEYS = ("召唤等待毫秒", "准备阶段召唤等待毫秒", "合成等待毫秒", "复制等待毫秒", "强化等待毫秒", "选卡等待毫秒", "其他战斗动作等待毫秒")
SCALAR_RANGES = {"截图间隔毫秒": (20, 2000), "召唤冷却毫秒": (0, 10000), "宝箱关闭等待毫秒": (0, 10000), "准备阶段最长毫秒": (0, 60000)}


#: 分段花钱（`policy/spend_policy`）：键 -> (字段, 缺省, 下限, 上限, 单位)。
SPEND_KEYS = {
    "主C成型星级": ("spend_star", 3, 1, 4, "星"),
    "成型前召唤几次强化一次": ("spend_before", 4, 0, 20, "次"),
    "成型后强化几次召唤一次": ("spend_after", 3, 0, 20, "次"),
}


def is_battle_state(state: str | None) -> bool:
    from wechat_helper.team_workflow import UPGRADE_STATES
    return state in {"BATTLE", "CAMPAIGN_BATTLE", "ARENA_BATTLE", "HERO_DETAIL", "BOSS_CHEST"} or state in UPGRADE_STATES


def summon_actions() -> frozenset[str]:
    from wechat_helper import arena_workflow, campaign_workflow, team_workflow
    return frozenset({
        team_workflow.ACTION_SUMMON, team_workflow.ACTION_SUMMON_FAST,
        campaign_workflow.ACTION_SUMMON, arena_workflow.ACTION_SUMMON,
    })


def delay_key(action: str | None, state: str | None) -> str | None:
    if not is_battle_state(state):
        return None
    from wechat_helper import arena_workflow, campaign_workflow
    from wechat_helper.team_workflow import (
        ACTION_SUMMON, ACTION_SUMMON_FAST, ACTION_MERGE, ACTION_COPY_LOKI,
        ACTION_OPEN_UPGRADE, ACTION_UPGRADE_CARDS, ACTION_REFRESH_UPGRADE,
    )
    groups = {
        ACTION_SUMMON: DELAY_KEYS[0], ACTION_SUMMON_FAST: DELAY_KEYS[1],
        ACTION_MERGE: DELAY_KEYS[2], ACTION_COPY_LOKI: DELAY_KEYS[3],
        ACTION_OPEN_UPGRADE: DELAY_KEYS[4],
        campaign_workflow.ACTION_SUMMON: DELAY_KEYS[0], campaign_workflow.ACTION_MERGE: DELAY_KEYS[2],
        campaign_workflow.ACTION_UPGRADE: DELAY_KEYS[4],
        arena_workflow.ACTION_SUMMON: DELAY_KEYS[0], arena_workflow.ACTION_UPGRADE: DELAY_KEYS[4],
        **{name: DELAY_KEYS[5] for name in (*ACTION_UPGRADE_CARDS, ACTION_REFRESH_UPGRADE)},
    }
    return groups.get(action, DELAY_KEYS[-1]) if action is not None else None


@dataclass(frozen=True)
class BattlePace:
    delays: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    capture_interval_ms: int | None = None
    summon_cooldown_ms: int | None = None
    chest_wait_ms: int | None = None
    ready_max_ms: int | None = None
    ready_fill_only: bool = False
    spend_star: int = 3
    spend_before: int = 4
    spend_after: int = 3


def parse_battle_pace(value: object) -> BattlePace:
    if value is None:
        return BattlePace()
    prefix = "战斗节奏"
    if not isinstance(value, dict):
        raise ValueError(f"「{prefix}」必须是对象")
    unknown = set(value) - set(DELAY_KEYS) - set(SCALAR_RANGES) - set(SPEND_KEYS) - {"说明", "准备阶段招满即开战"}
    if unknown:
        raise ValueError(f"「{prefix}」存在未知参数：{'、'.join(sorted(unknown))}")
    def integer(name, number, low, high):
        if isinstance(number, bool) or not isinstance(number, int) or not low <= number <= high:
            raise ValueError(f"「{prefix} → {name}」必须是{low}~{high}的整数")
        return number
    fill_only = value.get("准备阶段招满即开战", False)
    if not isinstance(fill_only, bool):
        raise ValueError(f"「{prefix} → 准备阶段招满即开战」必须为布尔值")
    delays = {}
    for key in DELAY_KEYS:
        if key not in value:
            continue
        pair = value[key]
        if not isinstance(pair, dict) or set(pair) != {"最短", "最长"}:
            raise ValueError(f"「{prefix} → {key}」必须包含最短、最长")
        low, high = (integer(f"{key} → {n}", pair[n], 0, 10000) for n in ("最短", "最长"))
        if low > high:
            raise ValueError(f"「{prefix} → {key}」最短不得大于最长")
        delays[key] = (low, high)
    scalars = {key: integer(key, value[key], *bounds) for key, bounds in SCALAR_RANGES.items() if key in value}
    return BattlePace(delays, scalars.get("截图间隔毫秒"), scalars.get("召唤冷却毫秒"),
                      scalars.get("宝箱关闭等待毫秒"), scalars.get("准备阶段最长毫秒"), fill_only,
                      **{name: integer(key, value.get(key, default), low, high)
                         for key, (name, default, low, high, _unit) in SPEND_KEYS.items()})
