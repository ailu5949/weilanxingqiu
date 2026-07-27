from pathlib import Path
import argparse
import ctypes
import logging
import threading
import time

from wechat_helper.assets.catalog import AssetCatalog
from wechat_helper.policy.skill_policy import load_skill_priorities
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

    def worker() -> None:
        while not stop_event.is_set():
            if controller.state is RuntimeState.RUNNING:
                hwnd = find_window_by_title("永远的蔚蓝星球")
                if hwnd is None:
                    controller.pause("pause_game_window_not_found")
                    logging.warning("找不到永远的蔚蓝星球窗口，已暂停")
                else:
                    capture_client(hwnd).close()
                    controller.pause("pause_vision_not_configured")
                    logging.warning("截图已完成，但流程识别器尚未配置，已暂停")
            time.sleep(0.2)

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
