# -*- coding: utf-8 -*-
"""自动推图（使用者 2026-12-24 历史关卡，2026-12-25 加推主线）。

推主线：首页点「开始挑战」→ 打 → 点「返回」→ 回首页 → 循环，不追求满血。
点之前先读首页体力，不足 10 就停——点下去可能弹花钻石买体力的框。下面是历史关卡那一路。

首页关卡名旁的三条横线 → 「选择关卡」→ 点「查看」（列表滚到上一个未完美通关的关）→
有红点的宝箱先领 → 点第一行 → 「挑战」→ 打完点「返回」→ 自动落回选关列表 → 循环。

几处按实机定的：

- **每次进列表都要重新点「查看」**：打完自动返回时列表停在最新那几关，直接点第一行会
  打错关。「查看」点两下，隔开列表滚动的时间。
- 满血通关后那一关仍排在第一行、宝箱带红点，领掉才消失。所以领奖排在点关卡之前。
- 选卡、精英宝箱、单卡浮窗、结算页与合作模式是同一批页面，靠「现在是谁的局」区分：
  见过合作的战斗页就算合作的局（`foreign_battle`），路由交回合作引擎打完。

开着时独占窗口，直到打完／到上限；之后其余功能照常。体力在这几页上读不出，靠「点了几下
挑战都没进去」收手。
"""
from __future__ import annotations

from collections import Counter
import logging
import time

from dataclasses import replace
from wechat_helper.actions import (
    ACTION_UNKNOWN_EDGE_BLANK, ActionIntent, ActionKind, ActionOutcome,
)
from wechat_helper.campaign_board import CampaignBattle, CampaignPage, SLOT_CENTERS, same_level
from wechat_helper.log_detail import detail as log_detail
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.battle_policy import MergeRules, decide_merge, pending_merge_keys
from wechat_helper.policy.campaign_policy import (
    ACT_MERGE, ACT_SUMMON, ACT_UPGRADE, ACT_WAIT, MAX_FRUITLESS_SUMMONS, MODE_MAIN,
    CampaignSettings, SlotMemory, campaign_merge_rules, choose_campaign_action, skill_due,
)
from wechat_helper.policy.merge_feedback import MergeFeedback
from wechat_helper.policy.skill_policy import choose_skill
from wechat_helper.policy import spend_policy
from wechat_helper.policy.spend_policy import SpendPacer, carry_star
from wechat_helper.policy.transform_policy import (
    HeroDetailSnapshot, TransformSettings, maybe_pair_keys, panel_disagrees, pick_transform_slot,
)
from wechat_helper.team_workflow import (
    ACTION_CLOSE_CHEST, ACTION_CLOSE_HERO_DETAIL, ACTION_DISMISS_SINGLE_CARD,
    ACTION_PICK_HERO, ACTION_TRANSFORM, TRANSFORM_UNKNOWN_FRAMES, TRANSFORM_WAIT_FRAMES,
    ACTION_REFRESH_UPGRADE, ACTION_RETURN_TO_LOBBY, ACTION_RETURN_TO_TERRITORY,
    ACTION_UPGRADE_CARDS, UPGRADE_STATES,
)

logger = logging.getLogger(__name__)

STATE_LIST = "CAMPAIGN_LIST"
STATE_INFO = "CAMPAIGN_INFO"
STATE_REWARD = "CAMPAIGN_REWARD"
STATE_BATTLE = "CAMPAIGN_BATTLE"
STATE_MAIN_WIN = "MAIN_VICTORY"
STATE_MAIN_LOSS = "MAIN_DEFEAT"
MAIN_RESULT_STATES = frozenset({STATE_MAIN_WIN, STATE_MAIN_LOSS})
#: 只有本引擎认得的页面。没开这个功能时也归它：关掉弹窗、把打到一半的局打完。
CAMPAIGN_STATES = frozenset({STATE_LIST, STATE_INFO, STATE_REWARD, STATE_BATTLE}) | MAIN_RESULT_STATES

RESULT_STATES = frozenset({"DOUBLE_REWARD_CLAIMED", "VICTORY_RESULT", "FAILURE_RESULT"}) | MAIN_RESULT_STATES
#: 输了的那两页。
_LOSS_STATES = frozenset({"FAILURE_RESULT", STATE_MAIN_LOSS})
#: 点了双倍之后弹的「恭喜获得」。
STATE_POPUP = "MINE_PURCHASE_REWARD"
#: 与合作模式共用的局内页面。
_SHARED_BATTLE_STATES = (
    frozenset({"BOSS_CHEST", "SINGLE_CARD_POPUP", "HERO_DETAIL"})
    | frozenset(UPGRADE_STATES) | RESULT_STATES
)
#: 功能开着时归本引擎的全部页面。
ACTIVE_STATES = CAMPAIGN_STATES | _SHARED_BATTLE_STATES | {"HOME", "MAIN_CITY", STATE_POPUP}

ACTION_OPEN_LIST = "历史关卡入口"
ACTION_VIEW = "历史关卡查看"
ACTION_OPEN_LEVEL = "历史关卡第一行"
ACTION_CLOSE_LIST = "历史关卡列表红叉"
ACTION_CHALLENGE = "历史关卡挑战"
ACTION_CLOSE_INFO = "历史关卡详情红叉"
ACTION_REWARD_BLANK = "历史关卡恭喜获得空白处"
ACTION_SUMMON = "历史关卡召唤"
ACTION_UPGRADE = "历史关卡强化"
ACTION_START_MAIN = "主线开始挑战"
#: 坐标由识别现给。
ACTION_MAIN_BACK = "主线结算返回"
ACTION_MAIN_DOUBLE = "主线结算双倍奖励"
ACTION_MAIN_SKILL = "主线机关技能"
ACTION_PET = "主线宠物技能"
#: 同一个技能两下之间至少隔多久；时钟与同一只宠物一局最多点几下。
SKILL_RETRY_SECONDS = 3.0
MAX_SKILL_CLICKS = 3
_CLOCK_NAME, _FIRE_NAME = "定格时钟", "爆燃改装"
#: 保底：开打这么久还一次没读到波次，就按时间估（每 `WAVE_SECONDS` 秒一波，宁可估晚）。
WAVE_FALLBACK_SECONDS = 60.0
WAVE_SECONDS = 25.0
#: 结算页的奖励是滚出来的，进页等一下再点。
RESULT_SETTLE_SECONDS = 1.5
RESULT_FALLBACK_SECONDS = 10.0
#: 打一局要的体力（首页那颗按钮上印着）。
MAIN_STAMINA_COST = 10
#: 固定坐标、要在 `runner.build` 登记的动作。
CAMPAIGN_ACTIONS = (
    ACTION_OPEN_LIST, ACTION_VIEW, ACTION_OPEN_LEVEL, ACTION_CLOSE_LIST, ACTION_CHALLENGE,
    ACTION_CLOSE_INFO, ACTION_REWARD_BLANK, ACTION_SUMMON, ACTION_UPGRADE, ACTION_START_MAIN,
)
#: 坐标由识别现给，不登记。
ACTION_CLAIM_CHEST = "历史关卡领宝箱"
ACTION_MERGE = "历史关卡合成拖动"

#: 路由判「同一页连点」时退一步点哪里。
ESCAPE_ACTIONS = {
    STATE_LIST: ACTION_CLOSE_LIST, STATE_INFO: ACTION_CLOSE_INFO, STATE_REWARD: ACTION_REWARD_BLANK,
}

VIEW_CLICKS = 2
#: 点完「查看」列表要滚一下，滚完再读第一行。
VIEW_SETTLE_SECONDS = 1.2
#: 点开关卡、点「挑战」之后，给页面切换留的时间。
OPEN_SETTLE_SECONDS = 2.0
MAX_CHEST_CLICKS = 4
MAX_CHALLENGE_CLICKS = 4
#: 首页、列表、详情每一页上同一个动作最多点几下没反应就收手。
MAX_SAME_CLICKS = 8
#: 停召唤后隔多久再试一次（满格时每召唤 5 次会加开一格，得试着招）。
SUMMON_RETRY_SECONDS = 15.0
SUMMON_LAND_SECONDS = 1.5
UNKNOWN_BLANK_SECONDS = 8.0
MAX_UNKNOWN_BLANKS = 2


_SPEND_ACTS = {spend_policy.SUMMON: ACT_SUMMON, spend_policy.UPGRADE: ACT_UPGRADE,
               spend_policy.WAIT: ACT_WAIT}


class CampaignEngine:
    def __init__(
        self, *, controller=None, settings: CampaignSettings | None = None,
        skill_priorities=(), merge_rules: MergeRules | None = None,
        unknown_grace_seconds: float = 20.0, clock=time.monotonic,
        spend_pacer: SpendPacer | None = None, ad_member: bool = False,
        transform: TransformSettings | None = None, daily_progress=None,
    ) -> None:
        #: 用户设置「变身术」，与合作模式同一份。
        self._transform = transform if transform is not None else TransformSettings()
        self._ad_member = ad_member
        #: 今天打了几局（`daily_progress.DailyProgress`），只给底栏看；不接就不记。
        self._daily_progress = daily_progress
        self._doubled = False
        self._result_at = float("-inf")
        #: 召唤与强化的分段节奏；None = 有空格就召唤。
        self._spend = spend_pacer
        self._controller = controller
        self._settings = settings or CampaignSettings()
        self._priorities = tuple(skill_priorities)
        self._rules = campaign_merge_rules(merge_rules or MergeRules())
        self._grace = unknown_grace_seconds
        self._clock = clock
        self.current_state = UNKNOWN_STATE
        self.state_version = 0
        #: 眼下这一局是合作模式的（见过合作战斗页），不是主线的。
        self.foreign_battle = False
        self._memory = SlotMemory(len(SLOT_CENTERS))
        self._feedback = MergeFeedback()
        self._unknown_since: float | None = None
        self._unknown_blanks = 0
        self._confidence = 0.0
        self._slots: tuple = ()
        self._hero_count = 0
        self._merge_pair: tuple[int, int] | None = None
        self.reset_run()

    def reset_run(self) -> None:
        """从头开始推（含已打局数）。"""
        self.done = False
        self._battles = 0
        self._attempts = 0
        self._level_mark: bytes | None = None
        self._pending_mark: bytes | None = None
        self._level_ready = False
        self._challenged = False
        #: 推主线时连着输了几局。
        self._losses = 0
        self._views = 0
        self._last_click_at = float("-inf")
        self._clicks: Counter = Counter()
        self._claimed_here = False
        self._reset_battle()

    def _reset_battle(self) -> None:
        if self._spend is not None:
            self._spend.reset()
        self._memory.reset()
        self._feedback.reset()
        self._refresh_used = False
        #: 场上英雄数到过的最高值（只有合成会把它降下来），以及到那之后又白招了几下。
        self._best_count = 0
        self._fruitless = 0
        self._last_summon_at = float("-inf")
        self._summon_paused_at: float | None = None
        #: 机关与宠物：上一帧的读数（条件要连着两帧成立）、各自点过几下、什么时候点的。
        self._previous_battle: CampaignBattle | None = None
        self._battle_since: float | None = None
        self._wave_seen = False
        self._skill_clicks: Counter = Counter()
        self._skill_at: dict[str, float] = {}
        self._pending_skill = ""
        #: 变身术：本局用了几次、点了英雄之后在等面板、等了几帧、认不出几帧、是否放弃。
        self.transforms_used = 0
        self._transform_slot: int | None = None
        self._transform_pending = False
        self._transform_waited = 0
        self._transform_unknown = 0
        self._transform_gave_up = False
        self._transform_failures = 0
        self._transform_hero = ""
        self._transform_mismatch = 0
        #: 面板核对对不上的（格, 英雄），本局不再点。
        self._transform_refused: set[tuple[int, str]] = set()

    # ------------------------------------------------------------- 对外

    @property
    def enabled(self) -> bool:
        return self._settings.enabled

    @property
    def pushing_main(self) -> bool:
        return self._settings.mode == MODE_MAIN

    @property
    def active(self) -> bool:
        return self._settings.enabled and not self.done

    @property
    def merge_rules(self) -> MergeRules:
        return self._rules

    @property
    def skill_priorities(self) -> tuple:
        return self._priorities

    def observe(self, state: str) -> None:
        """每帧先看一眼页面，记住现在是谁的局。"""
        if state == "BATTLE":
            self.foreign_battle = True
        elif state != UNKNOWN_STATE and state not in _SHARED_BATTLE_STATES:
            self.foreign_battle = False

    def step(self, state: str, confidence: float, *, battle: CampaignBattle | None = None,
             page: CampaignPage | None = None, cards=None, result=None,
             detail=None) -> ActionIntent | None:
        if state == UNKNOWN_STATE:
            return self._on_unknown()
        self._unknown_since = None
        self._unknown_blanks = 0
        self._transform_unknown = 0
        if state != self.current_state:
            self._enter(state)
        self._confidence = confidence

        if state == STATE_BATTLE:
            return self._on_battle(battle)
        if state in UPGRADE_STATES:
            if self._spend is not None:
                self._spend.card_shown()
            return self._on_cards(cards)
        if state == "BOSS_CHEST":
            return self._click(ACTION_CLOSE_CHEST)
        if state == "SINGLE_CARD_POPUP":
            return self._click(ACTION_DISMISS_SINGLE_CARD)
        if state == "HERO_DETAIL":
            return self._on_hero_detail(detail)
        if state in MAIN_RESULT_STATES:
            return self._on_main_result(page or CampaignPage())
        if state == STATE_POPUP:
            return self._click(ACTION_REWARD_BLANK)
        if state in RESULT_STATES:
            point = getattr(result, "back_point", None)
            return self._click(ACTION_RETURN_TO_LOBBY, point=point)
        if state == STATE_REWARD:
            return self._click(ACTION_REWARD_BLANK)
        if not self.active:
            return self._leave(state)
        if state == "MAIN_CITY":
            return self._limited(ACTION_RETURN_TO_TERRITORY, "从领地页回不到首页")
        if state == "HOME" and self.pushing_main:
            return self._on_home_main(page or CampaignPage())
        if state in (STATE_LIST, STATE_INFO) and self.pushing_main:
            return self._leave(state)
        if state == "HOME":
            return self._limited(ACTION_OPEN_LIST, "首页那三条横线点不开",
                                 point=page.entry_point if page is not None else None)
        if state == STATE_LIST:
            return self._on_list(page or CampaignPage())
        if state == STATE_INFO:
            return self._on_info(page or CampaignPage())
        return None

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """次数跟随执行结果：门控拒绝的那一下没发出去，不计。"""
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        action = intent.action
        if intent.state == UNKNOWN_STATE:
            self._unknown_blanks += 1
            return
        self._last_click_at = self._clock()
        self._clicks[action] += 1
        if action == ACTION_PICK_HERO:
            self._transform_pending = True
            self._transform_waited = 0
        elif action == ACTION_TRANSFORM:
            self._transform_pending = False
            self.transforms_used += 1
            logger.info("主线：用了变身术（本局第 %d/%d 次）",
                        self.transforms_used, self._transform.per_battle)
            if self._transform_slot is not None:
                # 那一格换了个英雄，旧记忆作废。
                self._memory.forget((self._transform_slot,))
        if action == ACTION_VIEW:
            self._views += 1
        elif action == ACTION_OPEN_LEVEL:
            self._level_ready = True
            self._claimed_here = False
        elif action == ACTION_CLAIM_CHEST:
            self._claimed_here = True
        elif action in (ACTION_CHALLENGE, ACTION_START_MAIN):
            self._challenged = True
        elif action == ACTION_MAIN_DOUBLE:
            self._doubled = True
        elif action in (ACTION_MAIN_SKILL, ACTION_PET):
            self._skill_clicks[self._pending_skill] += 1
            self._skill_at[self._pending_skill] = self._clock()
        elif action == ACTION_REFRESH_UPGRADE:
            self._refresh_used = True
        elif action == ACTION_UPGRADE:
            if self._spend is not None:
                self._spend.note(spend_policy.UPGRADE)
        elif action == ACTION_SUMMON:
            if self._spend is not None:
                self._spend.note(spend_policy.SUMMON)
            self._fruitless += 1
            self._last_summon_at = self._clock()
        elif action == ACTION_MERGE and self._merge_pair is not None:
            self._feedback.attempt(self._merge_pair, self._slots)
            self._merge_pair = None

    # ------------------------------------------------------------- 页面

    def _enter(self, state: str) -> None:
        previous, self.current_state = self.current_state, state
        self.state_version += 1
        self._clicks.clear()
        if previous in UPGRADE_STATES and state not in UPGRADE_STATES:
            self._refresh_used = False
        if state == STATE_BATTLE or state in UPGRADE_STATES:
            if self._challenged:
                self._challenged = False
                self._count_attempt()
                self._reset_battle()
        elif state == STATE_LIST:
            self._views = 0
            self._level_ready = False
            self._reset_battle()
        elif state in RESULT_STATES:
            self._result_at = self._clock()
            # 点双倍、关弹框之后会再进一次结算页，不能重复记账。
            if previous == STATE_POPUP:
                return
            self._doubled = False
            if state in _LOSS_STATES:
                self._losses += 1
            else:
                self._losses = 0
            logger.info("主线：这一局结束（%s）", "没打过" if state in _LOSS_STATES else "通关")

    def _count_attempt(self) -> None:
        self._battles += 1
        if self._daily_progress is not None:
            self._daily_progress.record_completed()
        if self.pushing_main:
            logger.info("主线：开打第 %d 局", self._battles)
            return
        if self._level_mark is not None and same_level(self._level_mark, self._pending_mark):
            self._attempts += 1
        else:
            self._attempts = 1
        self._level_mark = self._pending_mark
        logger.info("主线：开打第 %d 局（这一关第 %d 次）", self._battles, self._attempts)

    def _settled(self, seconds: float) -> bool:
        return self._clock() - self._last_click_at >= seconds

    def _on_main_result(self, page: CampaignPage) -> ActionIntent | None:
        """开了领双倍就先领（胜负都能领，每天 5 次），然后点返回。"""
        waited = self._clock() - self._result_at
        if waited < RESULT_SETTLE_SECONDS:
            return None
        if page.back_point is None:
            # 「返回」一直没找着：点登记的位置，别停在结算页上不动。
            return self._click(ACTION_RETURN_TO_LOBBY) if waited >= RESULT_FALLBACK_SECONDS else None
        if (self._settings.claim_double and self._ad_member and not self._doubled
                and page.double_point is not None):
            return self._click(ACTION_MAIN_DOUBLE, point=page.double_point)
        return self._click(ACTION_MAIN_BACK, point=page.back_point)

    def _on_home_main(self, page: CampaignPage) -> ActionIntent | None:
        limit = self._settings.max_battles
        if limit and self._battles >= limit:
            return self._finish(f"已经打了 {self._battles} 局，到了设置的上限")
        if self._losses >= self._settings.attempts_per_level:
            return self._finish(f"连着输了 {self._losses} 局，打不过了，先停下来")
        if not self._settled(OPEN_SETTLE_SECONDS):
            return None
        if page.stamina is not None and page.stamina < MAIN_STAMINA_COST:
            return self._finish(f"体力只剩 {page.stamina}，不够打一局")
        if self._clicks[ACTION_START_MAIN] >= MAX_CHALLENGE_CLICKS:
            return self._finish("点了「开始挑战」进不去，多半是体力不够")
        return self._click(ACTION_START_MAIN)

    def _on_list(self, page: CampaignPage) -> ActionIntent | None:
        if self._views < VIEW_CLICKS:
            return self._click(ACTION_VIEW) if self._settled(VIEW_SETTLE_SECONDS) else None
        if not self._settled(VIEW_SETTLE_SECONDS):
            return None
        if page.chest_points and self._clicks[ACTION_CLAIM_CHEST] < MAX_CHEST_CLICKS:
            return self._click(ACTION_CLAIM_CHEST, point=page.chest_points[0])
        limit = self._settings.max_battles
        if limit and self._battles >= limit:
            return self._finish(f"已经打了 {self._battles} 局，到了设置的上限")
        same = self._level_mark is not None and same_level(self._level_mark, page.level_mark)
        if same and self._attempts >= self._settings.attempts_per_level:
            return self._finish(f"同一关打了 {self._attempts} 次还没满血通关，先停下来，别一直烧体力")
        self._pending_mark = page.level_mark
        return self._limited(ACTION_OPEN_LEVEL, "点第一行打不开关卡详情", wait=OPEN_SETTLE_SECONDS)

    def _on_info(self, page: CampaignPage) -> ActionIntent | None:
        if page.chest_points and self._clicks[ACTION_CLAIM_CHEST] < MAX_CHEST_CLICKS:
            return self._click(ACTION_CLAIM_CHEST, point=page.chest_points[0])
        if not self._level_ready or self._claimed_here:
            # 不是从「查看」那条路点进来的，或者刚在这里领过奖：回列表重新找该打哪一关。
            return self._click(ACTION_CLOSE_INFO)
        if self._clicks[ACTION_CHALLENGE] >= MAX_CHALLENGE_CLICKS:
            if not self._settled(OPEN_SETTLE_SECONDS):
                return None
            return self._finish("点了「挑战」进不去，多半是体力不够")
        if not self._settled(OPEN_SETTLE_SECONDS):
            return None
        return self._click(ACTION_CHALLENGE, point=page.challenge_point)

    def _leave(self, state: str) -> ActionIntent | None:
        if state == STATE_LIST:
            return self._click(ACTION_CLOSE_LIST)
        if state == STATE_INFO:
            return self._click(ACTION_CLOSE_INFO)
        return None

    def _limited(self, action: str, why: str, *, wait: float = 0.0, point=None) -> ActionIntent | None:
        if not self._settled(wait):
            return None
        if self._clicks[action] >= MAX_SAME_CLICKS:
            return self._finish(f"{why}（点了 {MAX_SAME_CLICKS} 下）")
        return self._click(action, point=point)

    def _finish(self, reason: str) -> ActionIntent | None:
        self.done = True
        logger.warning("%s停下了：%s。这次共打了 %d 局",
                       "推主线" if self.pushing_main else "主线历史关卡", reason, self._battles)
        return self._leave(self.current_state)

    def _on_unknown(self) -> ActionIntent | None:
        if self._transform_pending:
            self._transform_unknown += 1
            if self._transform_unknown >= TRANSFORM_UNKNOWN_FRAMES:
                self._give_up_transform("点了英雄之后页面认不出")
                return ActionIntent(
                    action=ACTION_CLOSE_HERO_DETAIL, kind=ActionKind.CLICK, state=UNKNOWN_STATE,
                    state_version=self.state_version, confidence=0.0, reason="关掉英雄详情面板",
                )
            return None
        now = self._clock()
        if self._unknown_since is None:
            self._unknown_since = now
        waited = now - self._unknown_since
        if waited >= max(self._grace, UNKNOWN_BLANK_SECONDS):
            self._unknown_since = None
            self._unknown_blanks = 0
            if self._controller is not None:
                self._controller.pause("pause_unknown_state")
            return None
        if waited >= UNKNOWN_BLANK_SECONDS and self._unknown_blanks < MAX_UNKNOWN_BLANKS:
            return ActionIntent(
                action=ACTION_UNKNOWN_EDGE_BLANK, kind=ActionKind.CLICK, state=UNKNOWN_STATE,
                state_version=self.state_version, confidence=0.0, reason="主线途中页面认不出",
            )
        return None

    # ------------------------------------------------------------- 战斗

    def _on_cards(self, cards) -> ActionIntent | None:
        if cards is None:
            return None
        decision = choose_skill(cards, self._priorities, self._refresh_used,
                                can_refresh=UPGRADE_STATES[self.current_state])
        认出 = "、".join(f"{c.skill_name}_{c.hero_name}" for c in cards) or "一张都没认出"
        logger.info("主线选卡：认出 %s → %s", 认出,
                    f"刷新（{decision.reason}）" if decision.action == "refresh"
                    else f"选第 {(decision.card_index or 0) + 1} 张")
        if decision.action == "refresh":
            return self._click(ACTION_REFRESH_UPGRADE, reason=decision.reason)
        return self._click(ACTION_UPGRADE_CARDS[decision.card_index or 0])

    def _on_battle(self, battle: CampaignBattle | None) -> ActionIntent | None:
        if battle is None:
            return None
        slots = self._memory.update(battle.slots, battle.states)
        self._slots = slots
        self._hero_count = sum(s is not None for s in slots)
        previous = self._previous_battle
        if self._transform_pending:
            return self._await_transform(
                battle.transform_panel or HeroDetailSnapshot(battle.transform_point))
        skill = self._skill_intent(battle)
        if skill is not None:
            return skill
        pending = self._feedback.pending_pair
        if pending is not None:
            seen = self._feedback.observe(slots, battle.states)
            if seen == "merged":
                self._memory.forget(pending)
                self._best_count = max(0, self._hero_count - 1)
                self._resume_summon()
            return None

        self._judge_summon(battle)
        full = not battle.has_empty and self._summon_paused_at is not None
        merge = decide_merge(
            slots, self._rules, heroes_on_board=self._hero_count, board_full=full,
            board_stuck=False, excluded_pairs=self._feedback.excluded_pairs(slots),
        )
        log_detail("主线合成判断：%s", merge.reason)
        # 能合成就先合成，合不动了才变身（与合作模式同一条）。
        if merge.pair is None:
            transform = self._pick_transform(battle, previous, slots)
            if transform is not None:
                return transform
        action = choose_campaign_action(
            merge_pair=merge.pair, hero_count=self._hero_count,
            min_heroes=self._rules.min_heroes_on_board,
            can_summon=battle.can_afford_summon and self._summon_landed(), can_upgrade=battle.can_afford_upgrade,
            board_full=full,
        )
        if self._spend is not None and action != ACT_MERGE:
            self._spend.observe(board_full=full,
                                star=carry_star(slots, self._rules.main_carry))
            action = _SPEND_ACTS[self._spend.decide(
                can_summon=not full and battle.can_afford_summon and self._summon_landed(),
                can_upgrade=battle.can_afford_upgrade, has_empty=not full,
                below_min=self._hero_count < self._rules.min_heroes_on_board,
                carry_present=any(s is not None and s[0] == self._rules.main_carry for s in slots),
            )]
        if action == ACT_MERGE:
            source, target = merge.pair
            self._merge_pair = merge.pair
            logger.info("主线合成：第 %d 格 → 第 %d 格（%s）", source + 1, target + 1, merge.reason)
            return self._intent(ACTION_MERGE, ActionKind.DRAG, reason=merge.reason,
                                drag_from=battle.slot_points[source],
                                drag_to=battle.slot_points[target])
        if action == ACT_SUMMON:
            return self._click(ACTION_SUMMON)
        if action == ACT_UPGRADE:
            return self._click(ACTION_UPGRADE)
        return None

    def _skill_intent(self, battle: CampaignBattle) -> ActionIntent | None:
        """机关技能与宠物。条件要连着两帧成立：波次偶尔读错、特效偶尔像怪，都只闪一帧。"""
        battle = self._estimate_wave(battle)
        previous, self._previous_battle = self._previous_battle, battle
        if previous is None:
            return None

        def due(trigger) -> bool:
            return all(
                skill_due(trigger, wave=b.wave, monsters4=b.monsters4, monsters8=b.monsters8)
                for b in (previous, battle)
            )

        def ready(name: str, limit: int | None = MAX_SKILL_CLICKS) -> bool:
            if limit is not None and self._skill_clicks[name] >= limit:
                return False
            return self._clock() - self._skill_at.get(name, float("-inf")) >= SKILL_RETRY_SECONDS

        def release(action: str, name: str, point, why: str) -> ActionIntent:
            self._pending_skill = name
            logger.info("主线：放「%s」（%s）", name, why)
            return self._click(action, point=point, reason=f"{name}：{why}")

        clock, fire = self._settings.clock, self._settings.fire
        if battle.clock_point is not None and ready(_CLOCK_NAME) and due(clock):
            return release(ACTION_MAIN_SKILL, _CLOCK_NAME, battle.clock_point, clock.when)
        # 爆燃冷却完能反复放，冷却中识别层不给坐标，所以不设次数上限。
        if battle.fire_point is not None and ready(_FIRE_NAME, None) and due(fire):
            return release(ACTION_MAIN_SKILL, _FIRE_NAME, battle.fire_point, fire.when)
        wave = self._settings.pet_wave
        if (
            wave and battle.pet_point is not None and ready(battle.pet_name)
            and all(b.wave is not None and b.wave >= wave for b in (previous, battle))
        ):
            return release(ACTION_PET, battle.pet_name, battle.pet_point, f"第 {wave} 波起全放")
        return None

    def _estimate_wave(self, battle: CampaignBattle) -> CampaignBattle:
        """读到过波次就只认读数（读不出的帧多半是被面板压暗了）。"""
        now = self._clock()
        if self._battle_since is None:
            self._battle_since = now
        self._wave_seen = self._wave_seen or battle.wave is not None
        elapsed = now - self._battle_since
        if self._wave_seen or elapsed < WAVE_FALLBACK_SECONDS:
            return battle
        if self._previous_battle is None or self._previous_battle.wave is None:
            logger.warning("主线：开打 %d 秒还读不出波次，机关与宠物改按时间估", int(elapsed))
        return replace(battle, wave=1 + int(elapsed // WAVE_SECONDS))

    def _pick_transform(self, battle, previous, slots) -> ActionIntent | None:
        """挑一格符合星级设置的非主C点开。只认连着两帧读到一样的，不靠记忆花次数。"""
        t = self._transform
        if (not t.active or self._transform_gave_up or previous is None
                or self.transforms_used >= t.per_battle):
            return None
        slot = pick_transform_slot(
            slots, self._rules.main_carry, min_star=t.min_star, max_star=t.max_star,
            eligible_indexes={i for i, s in enumerate(battle.slots)
                              if s is not None and previous.slots[i] == s
                              and slots[i] is not None
                              and (i, slots[i][0]) not in self._transform_refused},
            reserved=pending_merge_keys(slots, self._rules) | maybe_pair_keys(slots),
            priority=self._rules.merge_priority,
            need_connected=[h for h in {s[0] for s in slots if s is not None}
                            if self._rules.for_hero(h).need_connected],
        )
        if slot is None:
            return None
        self._transform_slot = slot
        hero, star = slots[slot]
        self._transform_hero = hero
        self._transform_mismatch = 0
        logger.info("主线变身目标：格%d %s%d星", slot + 1, hero, star)
        return self._click(ACTION_PICK_HERO, point=battle.slot_points[slot],
                           reason=f"变身术：打算变格{slot + 1} {hero}{star}星；场上 " + "、".join(
                               f"{i + 1}:{s[0]}{s[1] or '?'}" for i, s in enumerate(slots) if s))

    def _await_transform(self, panel) -> ActionIntent | None:
        point = getattr(panel, "button_point", None)
        if point is not None:
            if not panel_disagrees(panel, self._transform_hero):
                return self._click(ACTION_TRANSFORM, point=point, reason=(
                    f"打算变{self._transform_hero}，面板立绘认出 {getattr(panel, 'hero', None) or '认不出'}"))
            # 面板刚弹出时立绘可能还没画全，连着两帧对不上才算数。
            self._transform_mismatch += 1
            if self._transform_mismatch < 2:
                return None
            self._transform_pending = False
            self._transform_refused.add((self._transform_slot, self._transform_hero))
            self._memory.forget((self._transform_slot,))
            logger.warning("主线：点开的不是打算变的%s（面板是%s），关掉面板，不花变身次数",
                           self._transform_hero, panel.hero or "认不出的英雄")
            return self._click(ACTION_CLOSE_HERO_DETAIL)
        self._transform_waited += 1
        if self._transform_waited >= TRANSFORM_WAIT_FRAMES:
            self._give_up_transform("点了英雄却没找到「变身术」按钮")
        return None

    def _on_hero_detail(self, panel) -> ActionIntent | None:
        if self._transform_pending:
            intent = self._await_transform(panel)
            if intent is not None or self._transform_pending:
                return intent
        return self._click(ACTION_CLOSE_HERO_DETAIL)

    def _give_up_transform(self, why: str) -> None:
        """没变成。两次变身机会影响很大，出一次岔子还再试一次，两次才放弃这一局。"""
        self._transform_pending = False
        self._transform_failures += 1
        self._transform_gave_up = self._transform_failures >= 2
        logger.warning("主线：这次变身没成（%s）%s", why,
                       "，本局不再用变身术" if self._transform_gave_up else "，稍后再试一次")

    def _judge_summon(self, battle: CampaignBattle) -> None:
        """招了几下英雄都没多出来就当满了；看见空格、合成过、或隔一阵再试一下。

        等 `SUMMON_LAND_SECONDS` 才下结论：英雄落地那一两帧有光效，认不出来。
        """
        now = self._clock()
        if self._hero_count > self._best_count:
            self._best_count = self._hero_count
            self._fruitless = 0
            self._summon_paused_at = None
        if self._summon_paused_at is None:
            if (
                self._fruitless >= MAX_FRUITLESS_SUMMONS
                and now - self._last_summon_at >= SUMMON_LAND_SECONDS
            ):
                self._summon_paused_at = now
        elif battle.has_empty:
            self._resume_summon()
        elif now - self._summon_paused_at >= SUMMON_RETRY_SECONDS:
            # 只放一下出去试：还是没多出来就立刻再停。
            self._summon_paused_at = None
            self._fruitless = MAX_FRUITLESS_SUMMONS - 1

    def _summon_landed(self) -> bool:
        """白招到上限之后先等它落地，别在下结论之前又点一下。"""
        return (self._fruitless < MAX_FRUITLESS_SUMMONS
                or self._clock() - self._last_summon_at >= SUMMON_LAND_SECONDS)

    def _resume_summon(self) -> None:
        self._summon_paused_at = None
        self._fruitless = 0

    # ------------------------------------------------------------- 意图

    def _click(self, action: str, *, point=None, reason: str = "") -> ActionIntent:
        if point is not None:
            return self._intent(action, ActionKind.CLICK_AT, reason=reason, point=point)
        return self._intent(action, ActionKind.CLICK, reason=reason)

    def _intent(self, action: str, kind: ActionKind, *, reason: str = "", **extra) -> ActionIntent:
        return ActionIntent(action=action, kind=kind, state=self.current_state,
                            state_version=self.state_version, confidence=self._confidence,
                            reason=reason, **extra)
