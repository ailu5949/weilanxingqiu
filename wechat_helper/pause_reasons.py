# -*- coding: utf-8 -*-
"""暂停原因码 → 中文说明。

`RuntimeController.pause(reason)` 收的是英文码，日志里打的也是它。界面底栏和
日志面板要显示人能看懂的一句话：暂停有十几条路径（认不出页面、票不够、窗口不在
前台、算不出拖动坐标……），「为什么停了」恰好是使用者唯一需要知道的东西，只显示
「已暂停」等于把它藏起来。

**放在这里而不是 `ui/` 下**，是因为控制台入口也用得上，而 `ui/` 会拉起 Qt。

认不出的原因码**原样返回**，不返回「未知原因」——原样至少还能拿去 grep 源码，
而「未知原因」把唯一的线索也擦掉了。

下面每一条的措辞都直接面向使用者，说的是「发生了什么」而不是内部机制：看到
「挑战票不够了」的人知道该去买票，看到「pause_no_challenge_ticket」的人得先去
读代码。穷尽性由 `tests/test_pause_reasons.py` 扫源码保证。
"""
from __future__ import annotations

#: 配置界面手动暂停用的原因码。不由 `wechat_helper` 包内的代码触发，因此单列——
#: 「没有代码调它」在这里是正常的，不是漏删。
USER_REQUEST = "pause_user_request"

PAUSE_REASONS: dict[str, str] = {
    USER_REQUEST: "你按了暂停",
    # ——认不出画面——
    "pause_unknown_state": "认不出当前页面，超过宽限时间仍没恢复",
    # 认出来了，但**没有任何正在跑的引擎管这一页**。与上面那条正相反：那条是
    # 「看不懂」，这条是「看懂了却没人接手」。分开说是因为要采取的行动完全不同
    # ——一个补页面签名，一个补引擎接线（或者干脆是「你把某个功能关掉了，而现在
    # 正停在只有它管得着的页面上」）。
    "pause_orphan_state": "认出了当前页面，但没有任何正在跑的功能管它（详见日志）",
    # 同一页上连点、画面不变，router 换了几轮路（点空白处、退一步）仍回到原地。
    "pause_stuck_loop": "同一个页面上一直在点、画面却不变，换了几轮路也没走出去（详见日志）",
    # ——掉线与重新登录——
    "pause_relogin_off": "被别处登录顶下线了，而「顶号重连」没开",
    "pause_relogin_failed": "点了「进入游戏」几下仍停在登录页",
    "pause_drum_done": "擂鼓招募做完了（原因见日志），没有别的功能开着",
    "pause_campaign_done": "主线推完这一轮了（原因见日志），没有别的功能开着",
    "pause_low_confidence": "页面识别的置信度低于阈值，不敢按它下判断",
    # ——窗口——
    "pause_game_window_not_found": "找不到游戏窗口",
    "pause_window_not_foreground": "游戏窗口不在前台，点击会落到别的程序上",
    # ——异常——
    "pause_tick_error": "处理画面时抛了异常（详见日志里的异常栈）",
    "pause_action_exception": "执行点击时抛了异常（详见日志里的异常栈）",
    # ——票券与额度——
    "pause_no_challenge_ticket": "挑战票不够了",
    "pause_ticket_unknown": "读不出挑战票数量，不敢贸然开局",
    # ——认出了页面但认不出页面里的东西——
    "pause_team_snapshot_missing": "组队页面认不出必要信息",
    "pause_battle_snapshot_missing": "战斗页面认不出棋盘信息",
    "pause_upgrade_snapshot_missing": "强化面板认不出卡片信息",
    "pause_merge_points_missing": "认出了要合成的两格，但算不出拖动坐标",
    "pause_difficulty_snapshot_missing": "难度选择弹框认不出层名或勾选状态",
    # 出特效弹框只有「取消」「确认」两颗按钮是出路，点了却离不开这一页说明
    # 落点没踩到按钮。**这一页没有别的退路**——红叉从来没量过坐标，盲点一贯
    # 禁止——所以只能停下来说清楚，不能像杂项任务别处那样「认不出就出去」。
    # 授权那三条。**分成三个码而不是一个**：到期要去续费、被踢要去查是谁在用、
    # 别的（作废/换卡/验签不过）要去「授权」页看那句具体原因——三种行动完全不同，
    # 共用一句话会把排查引偏，与「气泡没认出来 / 点了入口没进去」是同一条。
    "pause_license_expired": "授权已到期，续费后可继续使用",
    "pause_license_kicked": "这张卡已在别的电脑上激活，本机绑定已解除",
    "pause_license_invalid": "授权校验没通过，请到「授权」页看具体原因",
    "pause_leave_team_stuck": "「退队」和返回箭头都没反应，多半游戏卡住了，请重开小程序后再按 F8",
    "pause_reforge_dialog_stuck": "洗炼出特效弹框点不掉，连点几下都还停在这一页",
}


def describe_pause_reason(reason: str | None) -> str:
    """把原因码翻成中文；认不出时原样返回，`None` 或空串返回空串。

    返回空串而不是「未在暂停」之类的字样：调用方（底栏）会把它拼进状态文案，
    多一句废话反而挤掉真正有用的信息。
    """
    if not reason:
        return ""
    return PAUSE_REASONS.get(reason, reason)
