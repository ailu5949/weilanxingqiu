# -*- coding: utf-8 -*-
"""主循环装配：把识别、决策、执行三层串成一次 tick，并负责全链路日志。

在本模块出现之前，各部件（`workflow.WorkflowStateTracker`、
`lobby_detector.TeamLobbyDetector`、`team_workflow.TeamWorkflowEngine`、
`actions.ActionExecutor`）都已完整实现且各有测试，但没有任何地方把它们
连起来——常驻程序截完图就暂停。本模块补上这一环。

一次 tick 的顺序（与 `tests/test_captain_recruit_flow.py` 的整合链路一致）::

    截图 → 页面状态 + 置信度 → （组队页才做）大厅快照
         → 引擎产生动作意图 → 执行器安全门控 → 回填执行结果

两条刻意的保守规则：

1. **未确认的状态不动作**：连续帧确认后的状态与本帧单帧识别结果不一致时，
   说明正处于页面切换过程中，本帧什么也不做（既不点击也不暂停）——此时
   「已确认状态」是上一页的，拿它去配本帧的置信度没有意义；
2. **暂停时不再识别**：运行状态不是 RUNNING 就直接跳过整个 tick，避免
   暂停期间仍在后台不断做模板匹配。

日志是本模块的一等职责。整套设计的核心是「宁可暂停不盲点」，若暂停而不
说明原因，使用者只能看到程序不动，无法区分「正常保护」（没票、队友没来）
与「识别坏了」（模板没匹配上）。因此这里把页面状态、动作意图、执行结果与
拒绝原因全部打到日志，`RuntimeController` 的每次暂停也会记录原因。
"""
from __future__ import annotations

from dataclasses import dataclass
import logging

from PIL import Image

from wechat_helper.actions import ActionExecutor, ActionIntent, ActionOutcome
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.battle_policy import BattleSnapshot, find_merge_pair
from wechat_helper.policy.team_policy import TeamLobbySnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine

logger = logging.getLogger(__name__)

#: 需要组队大厅画面快照的页面状态；其余状态不必做这次模板匹配。
LOBBY_STATES = frozenset({"TEAM_LOBBY_EMPTY", "INVITE_DIALOG", "TEAM_READY"})

#: 需要识别三张强化卡片的页面状态。
UPGRADE_STATE = "UPGRADE_SELECTION"

#: 需要识别棋盘格位与银币/费用的页面状态。
BATTLE_STATE = "BATTLE"

#: 表示「本次执行确实发送了输入或通过了全部门控」的结果。
_SUCCESS_OUTCOMES = frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN})


@dataclass(frozen=True)
class TickReport:
    """一次 tick 的结果，供调用方记录与测试断言。"""

    state: str
    confidence: float
    intent: ActionIntent | None = None
    outcome: ActionOutcome | None = None
    lobby: TeamLobbySnapshot | None = None
    #: 本帧未产生动作时的说明（例如状态尚未确认、页面超出当前实现范围）。
    note: str = ""


class AutomationRunner:
    """把识别 → 决策 → 执行串起来的主循环单步执行器。"""

    def __init__(
        self,
        *,
        controller: RuntimeController,
        tracker,
        detector,
        engine: TeamWorkflowEngine,
        executor: ActionExecutor,
        card_detector=None,
        board_detector=None,
        resource_detector=None,
        hero_detector=None,
        star_detector=None,
        lobby_states: frozenset[str] = LOBBY_STATES,
    ) -> None:
        self._controller = controller
        self._tracker = tracker
        self._detector = detector
        self._card_detector = card_detector
        self._board_detector = board_detector
        self._resource_detector = resource_detector
        self._hero_detector = hero_detector
        self._star_detector = star_detector
        self._engine = engine
        self._executor = executor
        self._lobby_states = lobby_states
        self._last_logged_state: str | None = None

    @classmethod
    def build(cls, controller: RuntimeController, *, regions=None, runtime_config=None):
        """按默认配置组装生产环境用的主循环。

        点击点由 `config/regions.json` 的区域中心换算得到——动作名与区域名
        一一对应（见 `tests/test_captain_recruit_flow.py` 的一致性校验）。
        禁止点击的动作不会进入点击点表，由 `ActionExecutor` 在构造时把关。
        """
        from wechat_helper.config import (
            DEFAULT_SKILL_PRIORITY_PATH,
            load_regions_config,
            load_runtime_config,
        )
        from wechat_helper.lobby_detector import TeamLobbyDetector
        from wechat_helper.policy.skill_policy import load_skill_priorities
        from wechat_helper.upgrade_detector import UpgradeCardDetector
        from wechat_helper.workflow import WorkflowStateTracker
        from wechat_helper.actions import resolve_forbidden_actions
        from wechat_helper.team_workflow import (
            ACTION_BULK_INVITE,
            ACTION_ENTER_COOP_MODE,
            ACTION_OPEN_INVITE_LIST,
            ACTION_CLAIM_DOUBLE_REWARD,
            ACTION_CLOSE_CHEST,
            ACTION_PUBLISH_RECRUIT,
            ACTION_OPEN_UPGRADE,
            ACTION_REFRESH_UPGRADE,
            ACTION_SUMMON,
            ACTION_UPGRADE_CARDS,
            ACTION_RETURN_TO_LOBBY,
            ACTION_RETURN_TO_TERRITORY,
            ACTION_START_BATTLE,
            ACTION_START_CHALLENGE,
        )
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.resource_detector import ResourceDetector
        from wechat_helper.star_detector import StarDetector
        from wechat_helper.window import drag_client_point

        config = runtime_config if runtime_config is not None else load_runtime_config()
        regions = regions if regions is not None else load_regions_config()
        width, height = config.client_size

        clickable = (
            ACTION_RETURN_TO_TERRITORY,
            ACTION_ENTER_COOP_MODE,
            ACTION_START_CHALLENGE,
            ACTION_OPEN_INVITE_LIST,
            ACTION_PUBLISH_RECRUIT,
            ACTION_BULK_INVITE,
            ACTION_START_BATTLE,
            ACTION_CLOSE_CHEST,
            ACTION_RETURN_TO_LOBBY,
            ACTION_CLAIM_DOUBLE_REWARD,
            ACTION_REFRESH_UPGRADE,
            ACTION_SUMMON,
            ACTION_OPEN_UPGRADE,
            *ACTION_UPGRADE_CARDS,
        )
        forbidden = resolve_forbidden_actions(claim_double_reward=config.claim_double_reward)
        click_points = {}
        for action in clickable:
            if action in forbidden:  # 双保险，执行器还会再校验一次
                continue
            left, top, right, bottom = regions[action].to_pixels(width, height)
            click_points[action] = ((left + right) // 2, (top + bottom) // 2)

        board_detector = BoardDetector.build()

        def slot_point(index: int) -> tuple[int, int] | None:
            """格位下标 → 客户区坐标（格子中心）。合成拖动的起止点由它换算。

            这件事必须留在装配层：只有这里同时知道棋盘几何与客户区尺寸，
            而引擎按设计不该接触任何像素。
            """
            try:
                left, top, right, bottom = board_detector.slot_region(index).to_pixels(
                    width, height
                )
            except IndexError:
                return None
            return (left + right) // 2, (top + bottom) // 2

        return cls(
            controller=controller,
            tracker=WorkflowStateTracker.build(),
            detector=TeamLobbyDetector.build(regions=regions),
            card_detector=UpgradeCardDetector.build(regions=regions),
            board_detector=board_detector,
            resource_detector=ResourceDetector.build(regions=regions),
            hero_detector=HeroDetector.build(),
            star_detector=StarDetector.build(),
            engine=TeamWorkflowEngine(
                controller=controller,
                min_confidence=config.min_state_confidence,
                team_mode=config.team_mode,
                claim_double_reward=config.claim_double_reward,
                invite_timeout_seconds=config.invite_timeout_seconds,
                chest_retry_seconds=config.chest_retry_seconds,
                skill_priorities=tuple(load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)),
                slot_point=slot_point,
            ),
            executor=ActionExecutor.build(
                controller, click_points, runtime_config=config, drag=drag_client_point
            ),
        )

    def check_client_size(
        self, actual: tuple[int, int], *, expected: tuple[int, int]
    ) -> bool:
        """自检截图尺寸与配置的客户区是否一致，不一致时明确报出两个数值。

        参考截图为 598x1116 而 `config/runtime.json` 写的是 598x1062，相差
        正好一条标题栏的高度；两者若不一致，所有相对坐标的 Y 方向都会整体
        偏移约 5%。这个悬案只能在真机上确认，因此让程序自己在第一次截图时
        把两个数值打出来，而不是留给人去猜。
        """
        if tuple(actual) == tuple(expected):
            logger.info("客户区尺寸自检通过：%sx%s", actual[0], actual[1])
            return True
        logger.warning(
            "客户区尺寸与配置不一致：实际截图 %sx%s，配置 client_size %sx%s。"
            "所有区域坐标以实际截图为基准标定，请核对 config/runtime.json 后再启用真实点击",
            actual[0],
            actual[1],
            expected[0],
            expected[1],
        )
        return False

    def tick(self, frame: Image.Image, timestamp_ms: float) -> TickReport:
        """处理一帧画面：识别 → 决策 → 执行 → 回填。绝不抛出异常。"""
        if self._controller.state is not RuntimeState.RUNNING:
            return TickReport(state=UNKNOWN_STATE, confidence=0.0, note="运行状态非 RUNNING，跳过本帧")

        state = self._tracker.observe(frame, timestamp_ms)
        detection = self._tracker.last_detection

        if state != detection.state:
            # 页面正在切换：已确认状态属于上一页，本帧的置信度不能张冠李戴。
            note = f"状态待确认（已确认 {state}，本帧识别 {detection.state}）"
            logger.debug("%s", note)
            return TickReport(state=state, confidence=detection.confidence, note=note)

        self._log_state_change(state, detection.confidence)

        lobby = self._detector.detect(frame) if state in self._lobby_states else None
        if lobby is not None:
            logger.debug("组队大厅快照：%s", lobby)

        cards = None
        if state == UPGRADE_STATE and self._card_detector is not None:
            cards = self._card_detector.detect(frame)
            logger.debug("强化卡片：%s", [(c.skill_name, c.hero_name) for c in cards])

        battle = self._detect_battle(frame) if state == BATTLE_STATE else None

        intent = self._engine.step(state, detection.confidence, lobby, cards, battle)
        if intent is None:
            return TickReport(
                state=state,
                confidence=detection.confidence,
                lobby=lobby,
                note="本帧无动作",
            )

        logger.info("产生动作意图：%s（页面 %s，置信度 %.3f）", intent.action, state, intent.confidence)
        self._executor.confirm_state(self._engine.current_state, self._engine.state_version)
        outcome = self._executor.execute(intent)
        self._engine.notify_result(intent, outcome)
        self._log_outcome(intent, outcome)

        return TickReport(
            state=state,
            confidence=detection.confidence,
            intent=intent,
            outcome=outcome,
            lobby=lobby,
        )

    def _detect_battle(self, frame: Image.Image) -> BattleSnapshot | None:
        """把棋盘与资源两次识别合成一份战斗快照，供 `battle_policy` 决策。

        返回 ``None`` 表示没接上识别器，引擎会据此暂停（接线 bug 必须暴露）。

        可合成组合需要逐格的「英雄 + 星级」，因此在这里把棋盘、身份、星级三个
        识别串起来。星级识别器缺席时 `merge_pair` 恒为 ``None``——不会合成，
        但召唤与强化照常，是一种安全的降级而不是故障。
        """
        if self._board_detector is None or self._resource_detector is None:
            return None

        board = self._board_detector.detect(frame)
        resources = self._resource_detector.detect(frame)
        merge_pair = self._find_merge_pair(frame, board)
        logger.debug(
            "棋盘：已解锁 %s / 占用 %s；召唤 %s、强化 %s；可合成 %s",
            board.unlocked_count,
            board.occupied_count,
            "可" if resources.can_afford_summon else "不可",
            "可" if resources.can_afford_upgrade else "不可",
            f"格{merge_pair[0]}+格{merge_pair[1]}" if merge_pair else "无",
        )
        return BattleSnapshot(
            # 一格一个英雄，因此「英雄数」与「占用格数」取同一个值。
            hero_count=board.occupied_count,
            unlocked_slots=board.unlocked_count,
            occupied_slots=board.occupied_count,
            merge_pair=merge_pair,
            can_afford_summon=resources.can_afford_summon,
            can_afford_upgrade=resources.can_afford_upgrade,
            summon_cost=resources.summon_cost,
            upgrade_cost=resources.upgrade_cost,
        )

    def _find_merge_pair(self, frame: Image.Image, board) -> tuple[int, int] | None:
        """逐格求出「英雄 + 星级」，再交给纯逻辑找可合成的一对。

        身份优先用 `HeroDetector`（候选范围小、快），认不出时退回
        `StarDetector.identify` 的联合判定——身份认不出不代表格子里没英雄。
        任一环节给不出结果的格子记为 ``None``，不参与合成。
        """
        if self._star_detector is None or self._hero_detector is None:
            return None

        identities = self._hero_detector.identify_board(frame, board)
        stars = self._star_detector.detect_board(frame, board, identities)
        joint = None

        slots: list[tuple[str, int] | None] = []
        for index, star in enumerate(stars):
            if star is None:
                slots.append(None)
                continue
            identity = identities[index] if index < len(identities) else None
            if identity is not None:
                slots.append((identity.hero, star.star))
                continue
            joint = self._star_detector.identify(frame, index)
            slots.append((joint.hero, joint.star) if joint is not None else None)
        return find_merge_pair(slots)

    def _log_state_change(self, state: str, confidence: float) -> None:
        """页面状态发生变化时打一条 INFO；同一状态持续时不刷屏。"""
        if state == self._last_logged_state:
            return
        self._last_logged_state = state
        logger.info("页面状态：%s（置信度 %.3f）", state, confidence)

    def _log_outcome(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        if outcome in _SUCCESS_OUTCOMES:
            logger.info("动作「%s」结果：%s", intent.action, outcome.value)
            return
        detail = self._executor.log[-1].detail if self._executor.log else ""
        logger.warning("动作「%s」被拒绝：%s（%s）", intent.action, outcome.value, detail)
