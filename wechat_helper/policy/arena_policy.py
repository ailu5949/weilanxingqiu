# -*- coding: utf-8 -*-
"""竞技场：挑对手、战斗中召唤/强化。纯逻辑，不含识别。

规则由使用者 2026-10-05 拍板，见 `docs/superpowers/specs/2026-10-05-竞技场-design.md`。
"""
from __future__ import annotations

from dataclasses import dataclass

#: 每次匹配最多换几批。游戏右下角写着「换一批 (5/5)」，这是游戏规则。
MAX_REFRESHES = 5

PICK_QUICK_LEFT = "快速战斗左"
PICK_QUICK_RIGHT = "快速战斗右"
PICK_QUICK_MIDDLE = "快速战斗中"
PICK_REFRESH = "换一批"
PICK_INSPECT_MIDDLE = "点开中间"
PICK_INSPECT_LEFT = "点开左侧"
PICK_INSPECT_RIGHT = "点开右侧"

CONFIRM_FIGHT = "战斗"
CONFIRM_CANCEL = "取消"


@dataclass(frozen=True)
class ArenaSettings:
    """用户设置「竞技场」一节。整节可缺 = 关。"""

    enabled: bool = False
    #: 多久绕过去一次（分钟）：看有没有能领的票、有没有能用的票。
    interval_minutes: int = 60
    #: 优先快速战斗；没有就换一批。
    quick_battle: bool = True
    #: 每天最多用钻石买几次票（0 = 不买）。价格以弹框为准（40→60→100…）。
    buy_tickets_per_day: int = 0
    #: 竞技扫荡——**待实现**，开了也不生效（界面置灰）。
    sweep: bool = False


class OpponentPicker:
    """一次匹配（从进「选择对手」到点「战斗」或「快速战斗」）的挑人状态。

    换一批的 5 次是**整次匹配共用**的：找快速战斗时用掉了，比战力时就不能再换。
    """

    def __init__(self, *, quick_battle: bool) -> None:
        self._quick = quick_battle
        self.refreshes = 0
        #: 这一批已经点开看过、对手比我高的位置。
        self._rejected: set[str] = set()
        #: 眼下点开的是哪个位置（确认页要知道是不是最后兜底的右侧）。
        self.inspecting: str | None = None
        #: 找快速战斗那一段结束了没有（换满 5 次）。
        self._quick_exhausted = not quick_battle

    def on_pick_page(self, *, quick_left: bool, quick_right: bool,
                     quick_middle: bool = False) -> str:
        if not self._quick_exhausted:
            if quick_left:
                return PICK_QUICK_LEFT
            if quick_middle:
                return PICK_QUICK_MIDDLE
            # 最右侧那位加分太低（使用者 2026-10-07）：没换满 5 次之前，不管他有没有快速战斗
            # 一律不打，宁可换一批；换满之后才允许打右侧（含快速战斗）。
            if quick_right and self.refreshes >= MAX_REFRESHES:
                return PICK_QUICK_RIGHT
            if self.refreshes < MAX_REFRESHES:
                return PICK_REFRESH
            self._quick_exhausted = True
        if "中" not in self._rejected:
            self.inspecting = "中"
            return PICK_INSPECT_MIDDLE
        if "左" not in self._rejected:
            self.inspecting = "左"
            return PICK_INSPECT_LEFT
        if self.refreshes < MAX_REFRESHES:
            return PICK_REFRESH
        # 换满 5 次仍都比我高：打这一批右侧那个。
        self.inspecting = "右"
        return PICK_INSPECT_RIGHT

    def on_refreshed(self) -> None:
        """「换一批」真的点出去了（跟随执行结果）。"""
        self.refreshes += 1
        self._rejected.clear()
        self.inspecting = None

    def on_confirm_page(self, *, enemy_power: int | None, my_power: int | None) -> str:
        """「确认挑战」：对手不比我高就打；比我高或读不出就取消。兜底的右侧一律打。"""
        if self.inspecting == "右":
            return CONFIRM_FIGHT
        if enemy_power is not None and my_power is not None and enemy_power <= my_power:
            return CONFIRM_FIGHT
        if self.inspecting:
            self._rejected.add(self.inspecting)
        self.inspecting = None
        return CONFIRM_CANCEL


BATTLE_SUMMON = "召唤"
BATTLE_UPGRADE = "强化"
#: 连着召唤这么多次之后，买得起强化就穿插一次：竞技场棋盘满了游戏只会提示
#: 「暂无格子可上阵英雄」，一直点召唤是白点（第一期不识别棋盘）。
SUMMONS_BEFORE_UPGRADE = 3


class BattlePacer:
    """竞技场战斗里召唤与强化的节奏（第一期不合成）。读不出就当买不起。"""

    def __init__(self) -> None:
        self._summons_in_row = 0

    def decide(self, *, summon_ok: bool | None, upgrade_ok: bool | None) -> str | None:
        if summon_ok and not (upgrade_ok and self._summons_in_row >= SUMMONS_BEFORE_UPGRADE):
            return BATTLE_SUMMON
        if upgrade_ok:
            return BATTLE_UPGRADE
        return None

    def note(self, action: str | None) -> None:
        """动作真的执行了（跟随执行结果）。"""
        if action == BATTLE_SUMMON:
            self._summons_in_row += 1
        elif action == BATTLE_UPGRADE:
            self._summons_in_row = 0
