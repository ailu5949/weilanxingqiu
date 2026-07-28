from pathlib import Path
import argparse
import ctypes
import logging
import threading
import time

from wechat_helper.actions import ActionOutcome
from wechat_helper.assets.catalog import AssetCatalog
from wechat_helper.config import load_runtime_config
from wechat_helper.policy.skill_policy import load_skill_priorities
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController, RuntimeState, START_HOTKEY, STOP_HOTKEY
from wechat_helper.window import (
    capture_client,
    describe_foreground_window,
    enable_dpi_awareness,
    find_window_by_title,
    focus_window,
)


#: 表示「确实发出了输入或通过了全部门控」的结果——只有这类才需要等界面稳定。
_EXECUTED_OUTCOMES = frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN})


def build_asset_summary(hero_root: Path, skill_priority_path: Path) -> dict[str, int]:
    catalog = AssetCatalog(hero_root)
    priorities = load_skill_priorities(skill_priority_path)
    return {
        "skill_priority_count": len(priorities),
        "hero_template_count": len(catalog.hero_templates),
        "board_reference_count": len(catalog.board_references),
    }


def _normalize_window(hwnd: int, target: tuple[int, int]) -> None:
    """把游戏窗口调整到配置的客户区尺寸，并**回读实际结果**记入日志。

    微信小程序窗口每次启动大小都不同（实测 598×1116 ~ 603×1125），但宽高比
    恒定。相对坐标本就不受尺寸影响，归一化只是让模板匹配工作在与取材相同的
    尺度上，顺便把「尺寸」这个变量从排查里消掉。

    **绝不假设设置成功**：窗口可能有最小尺寸、可能强制保持宽高比、也可能被
    DPI 缩放改写。因此调整后立刻回读，实际值与目标不符时如实告警——否则
    「已调整」这条日志会掩盖真正的问题。调整失败也只告警不中断：尺寸不是
    运行的必要条件，相对坐标本来就能应付。
    """
    from wechat_helper.window import resize_client

    try:
        actual = resize_client(hwnd, target[0], target[1])
    except OSError as exc:
        logging.warning("调整窗口尺寸失败（不影响继续运行）：%s", exc)
        return

    if tuple(actual) == tuple(target):
        logging.info("已把游戏窗口调整到 %sx%s", actual[0], actual[1])
        return
    logging.warning(
        "窗口尺寸调整未完全生效：目标 %sx%s，实际 %sx%s。"
        "该窗口可能有最小尺寸限制或强制保持宽高比——相对坐标不受影响，"
        "但若比例也变了，模板匹配可能变差",
        target[0], target[1], actual[0], actual[1],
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
    report["client_size"] = tuple(config.client_size)
    report["dry_run"] = config.dry_run
    report["window_title"] = config.window_title
    report["team_mode"] = config.team_mode.value
    report["hero_max_star"] = dict(config.hero_max_star)
    report["hero_min_keep"] = dict(config.hero_min_keep)
    report["min_heroes_before_merge"] = config.min_heroes_before_merge
    report["hero_max_total_star"] = dict(config.hero_max_total_star)
    report["hero_merge_priority"] = tuple(config.hero_merge_priority)
    report["post_action_delay_range_ms"] = (
        config.post_action_delay_min_ms,
        config.post_action_delay_max_ms,
    )

    entries = json.loads(Path(DEFAULT_MANIFEST).read_text(encoding="utf-8"))
    covered = Counter((e["英雄"], e["星级"]) for e in entries)
    report["star_template_count"] = len(entries)
    report["star_class_total"] = 16  # 4 英雄 x 4 星；朝向不计入类别
    report["star_class_missing"] = sorted(
        f"{hero}{star}星"
        for hero in ("安妮", "暴风", "河豚", "雪姬")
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
        AutomationRunner.build(RuntimeController())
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
    hotkey_registered = user32.RegisterHotKey(None, 1, 0x4000, START_HOTKEY)
    stop_registered = user32.RegisterHotKey(None, 2, 0x4000, STOP_HOTKEY)
    if not hotkey_registered or not stop_registered:
        if hotkey_registered:
            user32.UnregisterHotKey(None, 1)
        if stop_registered:
            user32.UnregisterHotKey(None, 2)
        raise OSError("无法注册 F8/F9 全局热键，可能已被其他程序占用")

    try:
        runner = AutomationRunner.build(controller)
        runtime_config = load_runtime_config()
    except Exception as exc:  # noqa: BLE001 - 配置/素材问题必须说清楚再退出
        user32.UnregisterHotKey(None, 1)
        user32.UnregisterHotKey(None, 2)
        logging.error("主循环装配失败，无法启动：%s", exc)
        raise

    logging.info("组队路线：%s", runtime_config.team_mode.value)
    if runtime_config.dry_run:
        logging.info("dry_run=true：只记录日志，不会发送任何真实点击")
    else:
        # 这一条必须显眼。原先写成「dry_run=False（为真时只记录日志…）」，
        # 把最要紧的事说反了——读的人得先在脑子里取一次反才知道会不会真点。
        logging.warning(
            "dry_run=false：将发送**真实鼠标点击**并消耗挑战票。"
            "F8 暂停，F9 停止退出"
        )
    size_checked = False
    focused_once = False
    focus_warned = False

    def worker() -> None:
        nonlocal size_checked, focused_once, focus_warned
        while not stop_event.is_set():
            if controller.state is RuntimeState.RUNNING:
                hwnd = find_window_by_title(runtime_config.window_title)
                if hwnd is None:
                    controller.pause("pause_game_window_not_found")
                else:
                    if not focused_once and runtime_config.focus_game_window:
                        # 启动热键通常是在终端里按的，此时焦点还在终端上，
                        # 第一个动作会被前台门控挡下。主动切一次，省去人工。
                        #
                        # **只有确实切成功才不再尝试**：失败就标记完成等于放弃
                        # 重试，而失败往往只是时机问题——按下热键那一刻系统正在
                        # 切换焦点，`GetForegroundWindow` 可能瞬时返回 0。
                        # 告警只发一次，避免每帧刷屏。
                        if focus_window(hwnd):
                            focused_once = True
                            logging.info("已把游戏窗口切到前台")
                        elif not focus_warned:
                            focus_warned = True
                            logging.warning(
                                "暂时无法把游戏窗口切到前台（系统会阻止后台进程抢焦点），"
                                "会继续重试。若动作一直被 rejected_window_lost_focus 拒绝，"
                                "手动点一下游戏窗口即可——当前前台窗口是 %s",
                                describe_foreground_window(),
                            )
                    if not size_checked and runtime_config.normalize_window_size:
                        _normalize_window(hwnd, runtime_config.client_size)
                    with capture_client(hwnd) as frame:
                        if not size_checked:
                            # 只在首帧自检一次：尺寸不符会让所有相对坐标整体偏移。
                            runner.check_client_size(frame.size)
                            size_checked = True
                        try:
                            report = runner.tick(frame, time.monotonic() * 1000.0)
                        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
                            controller.pause("pause_tick_error")
                            logging.exception("处理画面时发生异常：%s", exc)
                        else:
                            if report.outcome in _EXECUTED_OUTCOMES:
                                # 点击会让画面进入切换过程，立刻抓下一帧只会拍到
                                # 中间态——既浪费一次识别，又容易把过场误判成未知
                                # 页面。实测点完「开始挑战」0.49 秒后截图，拍到的
                                # 还是加载中的画面。等界面稳定再看，与人的节奏一致。
                                # 等待时长在配置区间内随机：固定间隔本身就是
                                # 「非人操作」的特征。随机化不影响任何判定——
                                # 等待只是让界面稳定，等多等少都不改变决策。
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
    args = parser.parse_args(argv)
    if not args.check:
        return run_resident()
    project_root = Path(__file__).resolve().parents[1]
    summary = build_asset_summary(
        project_root / "英雄",
        project_root / "技能" / "技能选择优先级.txt",
    )
    print("素材检查完成")
    print(f"技能优先级：{summary['skill_priority_count']} 条")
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
    print(
        f"客户区尺寸（配置值）：{report['client_size'][0]}x{report['client_size'][1]}"
        "　← 实机首帧会自检，不符会告警"
    )
    print(
        f"dry_run：{report['dry_run']}"
        + ("（只记日志，不发送真实点击）" if report["dry_run"] else "　⚠ 会发送真实鼠标点击")
    )
    caps = report["hero_max_star"]
    print(
        "英雄星级上限："
        + ("、".join(f"{hero}={star}星" for hero, star in sorted(caps.items())) if caps else "全部默认 4 星")
        + "　← 合成结果随机，不想要 4 星的英雄可在此设上限"
    )
    keeps = report["hero_min_keep"]
    print(
        "在场最少保留："
        + ("、".join(f"{hero}={n}个" for hero, n in sorted(keeps.items())) if keeps else "全部默认 1 个")
        + "　← 合成消耗 2 个产出 1 个且可能变成别的英雄，故需 保留数+2 个才会合"
    )
    floor = report["min_heroes_before_merge"]
    print(
        "合成前场上英雄数下限："
        + (f"{floor} 个　← 少于这个数一律不合成，先把场面铺开" if floor else "不限制")
    )
    budgets = {h: v for h, v in report["hero_max_total_star"].items() if v}
    print(
        "英雄总星级上限："
        + ("、".join(f"{h}={v}星" for h, v in sorted(budgets.items())) if budgets else "全部不限制")
        + "　← 该英雄各个体星级之和，到顶就不再合它"
    )
    order = report["hero_merge_priority"]
    print(
        "棋盘锁死时的合成顺序："
        + (" > ".join(order) if order else "未指定（按先合低星）")
        + "　← 仅在坐满且格子未开满 12 时生效，此时上面各项限制全部让路"
    )
    low, high = report["post_action_delay_range_ms"]
    print(
        f"点击后等待：{low}~{high} 毫秒随机"
        + ("（两端相等 = 固定节奏）" if low == high else "　← 避免固定间隔的机械节奏")
    )
    if report["runner_ok"]:
        print("主循环装配：通过（识别、决策、执行三层均可加载）")
    else:
        print(f"主循环装配：失败 —— {report['runner_error']}")
        return 1
    return 0
