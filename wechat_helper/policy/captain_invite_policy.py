# -*- coding: utf-8 -*-
"""队长这一帧发哪一种邀请。纯逻辑，不含任何图像识别代码。

## 四种方式在游戏里的位置

    推荐页签  [发布招募]  [一键邀请]          ← 公开招募
    好友页签  [公会招募]  [一键邀请]          ← 工会招募 / 好友招募
              列表里每行还各有一颗「邀请」    ← 指定好友招募

## 一轮的顺序（使用者拍板）

**先推荐页签后好友页签，一轮全做完**：一次把勾上的都发出去，覆盖面最大，而
页签只切一次。逐条判定、命中即止：

1. 页签认不出 → `None`，等下一帧。在一个看不懂的弹框上，点「公会招募」和点
   「发布招募」是两件完全不同的事；
2. 在推荐页：公开招募没发完就发（先发布招募、后一键邀请）；发完了、且还要用
   好友页的方式 → 切页签；否则 → 关窗；
3. 在好友页：工会 → 好友一键 → 指定好友；
4. 指定好友：看得见且能点 → 邀请；**看得见但在冷却 → 当作做完**（跳过）；
   看不见且列表还没到底 → 拖动；到底了 → 当作做完；
5. 全做完 → 关窗。

## 两处「当作做完」

冷却与拖到底都不是失败，是**这一轮就到此为止**：

- 冷却说明刚邀过、对方已经收到了，再等也发不出去（60 秒 CD）；
- 拖到底说明他离线或不在列表里，下一轮再试。

两者都只跳过**这一项**，同一轮里别的方式照做——所以判定要写成「这一项算完了」
而不是「整轮结束」。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from wechat_helper.config import CaptainRecruitModes
from wechat_helper.invite_dialog_detector import FriendRow, InviteTab


class CaptainInviteAction(Enum):
    """邀请窗这一帧的动作。"""

    PUBLISH_RECRUIT = "发布招募"
    BULK_INVITE = "一键邀请"
    OPEN_FRIENDS_TAB = "切到好友页签"
    GUILD_RECRUIT = "公会招募"
    INVITE_FRIENDS = "好友一键邀请"
    INVITE_NAMED_FRIEND = "邀请指定好友"
    SCROLL_FRIEND_LIST = "拖动好友列表"
    CLOSE = "关掉邀请窗"


@dataclass(frozen=True)
class InviteProgress:
    """这一轮已经做完了哪几项。

    每一项都要等 `notify_result` 回填**执行成功**才置位——与既有的
    `recruit_published`/`bulk_invited` 一致，动作被门控拒绝时下一帧重试。
    """

    published: bool = False
    bulk_invited: bool = False
    guild_recruited: bool = False
    friends_invited: bool = False
    #: 指定好友这一项算完了（邀请成功、在冷却里跳过、或者拖到底没找到）。
    named_invited: bool = False
    #: 好友列表已经拖到底。到底还没找到人 = 他不在列表里，这一轮不邀他。
    friend_list_exhausted: bool = False


#: 没有「招募方式」这一节时的默认：只开公开招募，也就是这个功能上线前的行为。
_DEFAULT_MODES = CaptainRecruitModes()


def next_captain_invite_action(
    *,
    modes: CaptainRecruitModes | None,
    tab: InviteTab | None,
    progress: InviteProgress,
    named_friend: FriendRow | None,
) -> CaptainInviteAction | None:
    """邀请窗这一帧点什么。返回 ``None`` 表示这一帧什么都不做。

    `modes` 为 ``None``（直接构造引擎、没接配置）时按「只开公开招募」处理，
    与这个功能上线之前的行为完全一致。
    """
    modes = modes if modes is not None else _DEFAULT_MODES

    if tab is None:
        return None

    if tab is InviteTab.RECOMMEND:
        if modes.public:
            if not progress.published:
                return CaptainInviteAction.PUBLISH_RECRUIT
            if not progress.bulk_invited:
                return CaptainInviteAction.BULK_INVITE
        if modes.needs_friends_tab:
            return CaptainInviteAction.OPEN_FRIENDS_TAB
        return CaptainInviteAction.CLOSE

    if modes.guild and not progress.guild_recruited:
        return CaptainInviteAction.GUILD_RECRUIT
    if modes.friends and not progress.friends_invited:
        return CaptainInviteAction.INVITE_FRIENDS
    if modes.named_friend and not progress.named_invited:
        action = _named_friend_action(progress, named_friend)
        if action is not None:
            return action
    return CaptainInviteAction.CLOSE


def _named_friend_action(
    progress: InviteProgress, named_friend: FriendRow | None
) -> CaptainInviteAction | None:
    """指定好友这一项。返回 ``None`` 表示「这一项到此为止」，交给调用方去关窗。"""
    if named_friend is not None:
        if named_friend.on_cooldown:
            # 刚邀过，对方已经收到了——再等也发不出去，这一轮跳过他。
            return None
        return CaptainInviteAction.INVITE_NAMED_FRIEND
    if progress.friend_list_exhausted:
        # 拖到底也没找到：他离线或不在列表里，下一轮再试。
        return None
    return CaptainInviteAction.SCROLL_FRIEND_LIST
