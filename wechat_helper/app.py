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
from wechat_helper.capture_loop import CaptureLoopStep
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController, RuntimeState, START_HOTKEY, STOP_HOTKEY
from wechat_helper.window import (
    capture_client,
    enable_dpi_awareness,
    find_window_by_title,
    ForegroundKeeper,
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
    report["record_battle_results"] = config.record_battle_results
    if config.play_as_captain and config.play_as_member:
        # 使用者两个开关都开了，既定设计是按票券驱动轮换（有票当队长、票用完
        # 转当队员）。轮换还没实现，**必须在这里说出来**：不说的话表现是票打完
        # 就停住，而日志上看不出任何异常，人会以为是别的地方坏了。
        report["role_rotation_pending"] = (
            "「当队长」「当队员」都开着，但票券驱动的轮换还没实现——"
            "本次按队长跑。只想跑队员的话，把「当队长」改成 false"
        )
    report["merge_rules"] = config.merge_rules
    # 配了没有字模的难度层不会报错，只会永远勾不上：招募频道里那一行被判成
    # 「认不出」并跳过（`recruit_detector._row_layer` 刻意不凑最接近的）。配置
    # 界面能把这类层置灰，但控制台入口的使用者看不到界面，这里是唯一说得出这件
    # 事的地方。**键恒存在**（干净时为空元组）：条件性存在的键会让消费方不得不
    # 写 `.get()` 并自己猜一个默认值。
    from wechat_helper.difficulty_catalog import layers_without_templates

    report["难度层缺字模"] = {
        role: layers_without_templates(settings.difficulty_layers)
        for role, settings in config.roles.items()
    }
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
    report["star_class_total"] = 16  # 4 英雄 x 4 星；朝向不计入类别
    report["star_class_missing"] = sorted(
        f"{hero}{star}星"
        for hero in ("安妮", "暴风", "河掌柜", "雪姬")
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
    foreground_keeper = ForegroundKeeper()

    def _first_frame_check(frame) -> None:
        """首帧自检客户区尺寸——尺寸不符会让所有相对坐标整体偏移。"""
        nonlocal size_checked
        if not size_checked:
            runner.check_client_size(frame.size)
            size_checked = True

    def _capture(hwnd):
        if not size_checked and runtime_config.normalize_window_size:
            _normalize_window(hwnd, runtime_config.client_size)
        # `capture_client` 是上下文管理器；这里取出图像交给 CaptureLoopStep，
        # 由它在用完后关闭（见其 `finally` 分支）。
        with capture_client(hwnd) as frame:
            return frame.copy()

    step = CaptureLoopStep(
        controller=controller,
        find_window=find_window_by_title,
        capture=_capture,
        tick=runner.tick,
        ensure_foreground=foreground_keeper.ensure,
        window_title=runtime_config.window_title,
        focus_game_window=runtime_config.focus_game_window,
        on_frame=_first_frame_check,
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
    if "role_rotation_pending" in report:
        print(f"⚠ {report['role_rotation_pending']}")
    print(
        "记录战斗结果："
        + ("开（每局结算页存一张到 战斗记录/年-月-日/）" if report["record_battle_results"] else "关")
    )
    for role, missing in report["难度层缺字模"].items():
        if missing:
            print(
                f"⚠ {role} 配了没有字模的难度层：{'、'.join(missing)}"
                "　← 招募频道里认不出这些层，配了也永远勾不上（不会报错）。"
                "要用它们得先补 recruit_detector 的字模取材"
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
        f"  ① 棋盘僵局强制合成，顺序 {' > '.join(order) if order else '未指定'}"
        "　（坐满且格子未开满 12 时，下面各项全部让路）"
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
    print("  ④ 其余候选先合低星")
    print(
        f"今日局数：{report['daily_progress']}"
        "　← 打满就暂停（票券还有也不打，暂停后不再截图），跨天自动清零"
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
