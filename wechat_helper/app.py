from pathlib import Path
import argparse
import ctypes
import logging
import threading
import time

from wechat_helper.assets.catalog import AssetCatalog
from wechat_helper.config import load_runtime_config
from wechat_helper.policy.skill_policy import load_skill_priorities
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController, RuntimeState, START_HOTKEY, STOP_HOTKEY
from wechat_helper.window import capture_client, find_window_by_title


def build_asset_summary(hero_root: Path, skill_priority_path: Path) -> dict[str, int]:
    catalog = AssetCatalog(hero_root)
    priorities = load_skill_priorities(skill_priority_path)
    return {
        "skill_priority_count": len(priorities),
        "hero_template_count": len(catalog.hero_templates),
        "board_reference_count": len(catalog.board_references),
    }


def run_resident() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )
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

    logging.info(
        "组队路线：%s；dry_run=%s（为真时只记录日志，不发送真实点击）",
        runtime_config.team_mode.value,
        runtime_config.dry_run,
    )
    size_checked = False

    def worker() -> None:
        nonlocal size_checked
        while not stop_event.is_set():
            if controller.state is RuntimeState.RUNNING:
                hwnd = find_window_by_title(runtime_config.window_title)
                if hwnd is None:
                    controller.pause("pause_game_window_not_found")
                else:
                    with capture_client(hwnd) as frame:
                        if not size_checked:
                            # 只在首帧自检一次：尺寸不符会让所有相对坐标整体偏移。
                            runner.check_client_size(
                                frame.size, expected=runtime_config.client_size
                            )
                            size_checked = True
                        try:
                            runner.tick(frame, time.monotonic() * 1000.0)
                        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
                            controller.pause("pause_tick_error")
                            logging.exception("处理画面时发生异常：%s", exc)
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
    print("窗口截图已接入，流程识别与实际点击尚未启动。")
    return 0
