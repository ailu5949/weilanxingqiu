# -*- coding: utf-8 -*-
"""组队大厅纯逻辑决策：队友是否已加入、能否发起挑战。

与 `policy` 包下其他模块一致，本模块**不含任何图像识别代码**——它只接收
视觉层已经产出的 :class:`TeamLobbySnapshot`（右侧"＋邀请"占位/玩家卡片/
"请离"按钮是否可见、挑战按钮是否可用、剩余挑战票券数量），输出决策，
因此可以完全无图测试。视觉层如何从 `config/regions.json` 的"队友区域"/
"请离按钮"区域得到这些布尔量，是识别层的职责，不在这里。

两条核心业务规则（对应计划正文"组队规则"）：

- "＋邀请"占位消失、右侧出现玩家卡片、且"请离"按钮出现时，认定队友加入；
  三个条件缺一不可（只有"请离"按钮出现才能排除卡片区域仍在加载动画的情况）。
- 只有确认队友加入、挑战按钮可用、且挑战票券数量大于零时才允许挑战；
  票券不足或票券数字未能识别时一律暂停，绝不消耗下一张挑战票。

**不按昵称筛选队友**：`TeamLobbySnapshot.teammate_nickname` 仅供日志与调试
使用，任何昵称（含空昵称）都接受，本模块的任何判断都不会读取该字段。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class TeamLobbySnapshot:
    """组队大厅右侧队友区域 + 挑战条件的一帧快照（由视觉层产出）。

    `challenge_tickets` 为 ``None`` 表示"票券数字未能识别"（OCR 失败或区域
    被遮挡），与"确认为 0"区分开——两者都禁止挑战，但暂停原因不同，便于
    人工从日志判断是真的没票了还是识别出了问题。
    """

    invite_placeholder_visible: bool
    teammate_card_visible: bool
    kick_button_visible: bool
    challenge_button_enabled: bool
    challenge_tickets: int | None
    teammate_nickname: str = ""


class ChallengeDecision(Enum):
    """`decide_challenge` 的决策结果。"""

    #: 队友已加入、挑战按钮可用、票券充足——允许产生点击"挑战"的意图。
    CHALLENGE = "challenge"
    #: 队友尚未到齐或挑战按钮尚不可用——继续等待，不暂停也不点击。
    WAIT = "wait"
    #: 已确认票券数量不大于零——暂停，绝不消耗下一张挑战票。
    PAUSE_NO_TICKET = "pause_no_ticket"
    #: 票券数量未能识别——无法确认"大于零"，暂停而不是盲点。
    PAUSE_TICKET_UNKNOWN = "pause_ticket_unknown"


def is_teammate_joined(snapshot: TeamLobbySnapshot) -> bool:
    """判断队友是否已加入：**＋邀请占位消失 且 请离按钮出现**。

    这两个信号语义上最直接——位置被填满，占位就消失；有人可踢，才会出现
    「请离」——实测的可分性也印证了这一点（同一台机器上有队友/无队友各一张
    真实截图）：

    - 邀请占位：有队友 0.000~0.138，无队友 0.826~1.000；
    - 请离按钮：有队友 0.849~1.000，无队友 0.000~0.354，间隔 +0.495。

    **`teammate_card_visible` 被有意排除在判据之外。** 它取的是队友槽的左边缘，
    而空着的「＋邀请」卡在那一条上长得几乎一样：实测有队友 0.730、无队友
    **0.744**——没队友时反而更高。这不是阈值调得不好，是这个信号本身没有
    区分力，留在判据里只会让「队友明明进来了却一直判定未加入」。字段本身
    保留（日志与排查仍有参考价值），但不参与决策。
    """
    return not snapshot.invite_placeholder_visible and snapshot.kick_button_visible


def decide_challenge(snapshot: TeamLobbySnapshot) -> ChallengeDecision:
    """判断当前是否可以点击"挑战"。

    票券检查排在队友检查之前：没有票券时继续等待队友没有意义，与其空等到
    邀请超时，不如立刻暂停交由人工处理。
    """
    if snapshot.challenge_tickets is None:
        return ChallengeDecision.PAUSE_TICKET_UNKNOWN
    if snapshot.challenge_tickets <= 0:
        return ChallengeDecision.PAUSE_NO_TICKET

    if not is_teammate_joined(snapshot):
        return ChallengeDecision.WAIT

    # **`challenge_button_enabled` 又变回放行条件了。**
    #
    # 它曾经被摘掉，理由是「实测在有队友与无队友时分数完全相同」——那是它还
    # 走模板匹配的时候：匹配在灰度上做、而 TM_CCOEFF_NORMED 对亮度线性变化
    # 免疫，金按钮与灰按钮在它眼里几乎一样，那个信号确实只测得出「按钮在不在」。
    #
    # 现在它改判**颜色**（实测可点金 0.903~0.917 / 灰 0.000，不可点反过来，
    # 两者互斥），测的就是「能不能点」了。而彩虹层非要这道闸不可：队员没点
    # 「准备」之前那颗按钮是灰的，点了没有任何反应——而这个动作没有点击预算，
    # 会一直点下去（招募频道那个「加入」连点 11 下的翻版）。
    if not snapshot.challenge_button_enabled:
        return ChallengeDecision.WAIT

    return ChallengeDecision.CHALLENGE
