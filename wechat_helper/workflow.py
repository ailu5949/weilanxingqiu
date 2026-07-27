from pathlib import Path

from PIL import Image

from wechat_helper.recognizer import PageSignature


_PAGE_FILES = (
    ("MAIN_CITY", "Windows图1_主城合作模式入口.png"),
    ("COOP_IDLE", "Windows图2_合作模式待机.png"),
    ("TEAM_LOBBY_EMPTY", "Windows图3_组队大厅.png"),
    ("INVITE_DIALOG", "Windows图4_邀请列表.png"),
    ("TEAM_READY", "Windows图5_匹配成功.png"),
    ("BATTLE", "Windows图6_战斗页面.png"),
    ("UPGRADE_SELECTION", "Windows图7_强化选择.png"),
    ("BOSS_CHEST", "Windows图8_宝箱奖励.png"),
    ("VICTORY_RESULT", "Windows图9_胜利结算.png"),
)


def build_default_signatures(screenshot_root: Path) -> list[PageSignature]:
    signatures: list[PageSignature] = []
    for state, filename in _PAGE_FILES:
        path = screenshot_root / filename
        if not path.exists():
            continue
        reference = Image.open(path).convert("RGB")
        signatures.append(
            PageSignature(
                state=state,
                reference=reference,
                region=(0, 0, reference.width, reference.height),
                threshold=0.88,
            )
        )
    return signatures
