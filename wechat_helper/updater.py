# -*- coding: utf-8 -*-
"""版本检查与一键更新（只管打包版；源码模式只告诉你有新版，不动文件）。

流程（使用者 2026-10-10 定的）：

    1. 启动后台问授权服务「最新版本是多少」（`/api/latest`，整份带服务器签名）；
    2. 有新版 → 界面出现「一键下载」；点了把 zip 下到 exe 旁边的 `更新/`，核对 sha256 与大小，
       写一份「待安装」记录，然后提示**重启生效**；
    3. **下次启动**（或点「立即重启」）发现有待安装的包 → 备份配置到带日期的文件夹 →
       解压到暂存目录 → 交给一个独立的 .bat 等本进程退出后替换文件、重新打开软件。

为什么要 .bat：运行中的 exe 与它加载的 DLL 在 Windows 上**不能被覆盖**，替换只能发生在
本进程退出之后。

**替换什么、不替换什么**：换 `_internal`（程序与素材）与 exe；`config/` 里只换四份程序
数据（`regions.json` 等，坐标与签名随版本变，旧的会让新动作点不中），其余——用户设置、
方案、授权、每日进度——一个字不动。升级前的整个 `config/` 另存一份到
`配置备份/<日期>_自<旧版本>/`，万一要退回去。

**安全**：版本记录是服务器签名的，里面有下载链接与 sha256，下载后不对就删掉不装。
所以文件服务器被换内容也装不进去。下载链接必须是 https。

绝不抛到界面外：联不上、验签不过都当作「没有新版」，只记日志。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

UPDATE_DIR = "更新"
PENDING_FILE = "待安装.json"
STAGING_DIR = "暂存"
BACKUP_DIR = "配置备份"
APPLY_SCRIPT = "应用更新.bat"
#: 更新包下载到本地后的文件名（纯 ASCII，免得中文路径在脚本里出岔子）。
ZIP_PREFIX = "update-"
#: 这四份是**程序数据**（坐标、签名、取材、层清单），随版本变，必须跟着新版换；
#: config 里其余一切都是使用者的，不动。
PROGRAM_DATA_FILES = ("regions.json", "page_signatures.json", "星级模板取材.json", "难度层清单.json")

_CHUNK = 1 << 20
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
#: 等本进程退出最多等多少秒再动手。
_WAIT_EXIT_SECONDS = 60


class UpdateError(Exception):
    """给使用者看的中文原因。"""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    url: str
    sha256: str
    size: int
    notes: str = ""


def parse_version(text: str) -> tuple[int, int, int] | None:
    if not isinstance(text, str) or not _VERSION.match(text):
        return None
    a, b, c = text.split(".")
    return int(a), int(b), int(c)


def is_newer(latest: str, current: str) -> bool:
    new, old = parse_version(latest), parse_version(current)
    return new is not None and old is not None and new > old


# ------------------------------------------------------------------ 检查

def fetch_latest(client, current_version: str, *, public_key=None) -> ReleaseInfo | None:
    """问服务器最新版本。**有更新且签名对得上才返回，其余一律 None**（绝不抛）。"""
    from wechat_helper.license import verify

    try:
        reply = client.latest()
        if not isinstance(reply, dict) or not reply.get("ok"):
            return None
        payload, sig = reply.get("payload"), reply.get("sig")
        if not isinstance(payload, dict) or not isinstance(sig, str):
            return None
        if not verify.verify_payload(payload, sig, public_key=public_key):
            logger.warning("版本信息的签名对不上，忽略（不会下载）")
            return None
        info = ReleaseInfo(
            version=str(payload.get("version", "")),
            url=str(payload.get("url", "")),
            sha256=str(payload.get("sha256", "")).lower(),
            size=int(payload.get("size", 0)),
            notes=str(payload.get("notes", "")),
        )
    except Exception:  # noqa: BLE001 - 见模块说明
        logger.debug("检查更新失败", exc_info=True)
        return None
    if not (_SHA256.match(info.sha256) and info.size > 0 and info.url.startswith("https://")):
        return None
    return info if is_newer(info.version, current_version) else None


# ------------------------------------------------------------------ 下载

def _update_dir(root: Path) -> Path:
    return Path(root) / UPDATE_DIR


def _sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def download(info: ReleaseInfo, root: Path, *, progress=None, opener=None, cancelled=None) -> Path:
    """把 zip 下到 `<root>/更新/`，核对大小与 sha256，写「待安装」记录。

    `progress(已下字节, 总字节)` 给界面画进度；`cancelled()` 返回 True 就中止。
    不对就删掉并抛 `UpdateError`——**绝不留下一个没验过的包**。
    """
    from wechat_helper.license.download import open_url as default_open

    if not info.url.startswith("https://"):
        raise UpdateError("下载链接不是 https，拒绝下载")
    target_dir = _update_dir(root)
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_path = target_dir / f"{ZIP_PREFIX}{info.version}.zip"
    part = zip_path.with_suffix(".zip.part")
    open_url = opener or default_open
    try:
        with open_url(info.url, timeout=30) as resp, open(part, "wb") as out:
            done = 0
            while True:
                if cancelled is not None and cancelled():
                    raise UpdateError("已取消下载")
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if done > info.size:
                    raise UpdateError("下载的文件比登记的大，拒绝")
                if progress is not None:
                    progress(done, info.size)
        if done != info.size:
            raise UpdateError(f"下载不完整（{done}/{info.size} 字节），请重试")
        if _sha256_of(part) != info.sha256:
            raise UpdateError("下载的文件校验不对（可能被替换或传输出错），已删除")
        part.replace(zip_path)
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001 - 网络层什么都可能抛
        part.unlink(missing_ok=True)
        raise UpdateError(f"下载失败：{exc}") from exc
    (target_dir / PENDING_FILE).write_text(
        json.dumps({"version": info.version, "zip": zip_path.name, "sha256": info.sha256,
                    "size": info.size, "notes": info.notes}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return zip_path


# ------------------------------------------------------------------ 待安装

def pending_update(root: Path, current_version: str) -> dict | None:
    """有没有一个已下载、校验过、而且比当前新的包。不满足就把残留清掉。"""
    folder = _update_dir(root)
    record = folder / PENDING_FILE
    if not record.exists():
        return None
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        zip_path = folder / data["zip"]
        ok = (
            is_newer(data["version"], current_version)
            and zip_path.is_file()
            and zip_path.stat().st_size == int(data["size"])
            and _sha256_of(zip_path) == data["sha256"]
        )
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        clear_update_files(root)
        return None
    data["zip_path"] = str(zip_path)
    return data


def clear_update_files(root: Path) -> None:
    folder = _update_dir(root)
    for name in (PENDING_FILE, APPLY_SCRIPT):
        (folder / name).unlink(missing_ok=True)
    for zip_file in list(folder.glob(f"{ZIP_PREFIX}*.zip*")) + list(folder.glob("蔚蓝助手-*.zip*")):
        zip_file.unlink(missing_ok=True)
    shutil.rmtree(folder / STAGING_DIR, ignore_errors=True)


# ------------------------------------------------------------------ 应用

def _safe_extract(zip_path: Path, dest: Path) -> None:
    """解压并去掉最外层那个 `<程序名>-版本/` 文件夹；拒绝跳出目标目录的路径。"""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    root_resolved = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n and not n.endswith("/")]
        tops = {n.split("/", 1)[0] for n in names}
        strip = len(tops) == 1 and all("/" in n for n in names)
        for info in zf.infolist():
            name = info.filename
            if strip:
                name = name.split("/", 1)[1] if "/" in name else ""
            if not name or name.endswith("/"):
                continue
            out = (dest / name).resolve()
            if root_resolved not in out.parents:
                raise UpdateError(f"更新包里有越界路径，拒绝安装：{info.filename}")
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
    if not _new_exe_name(dest) or not (dest / "_internal").is_dir():
        raise UpdateError("更新包里没有找到程序文件，拒绝安装")


def _new_exe_name(staging: Path) -> str | None:
    """暂存目录最外层那个 exe 的文件名（只认**恰好一个**，不猜）。"""
    exes = [p.name for p in Path(staging).glob("*.exe") if p.is_file()]
    return exes[0] if len(exes) == 1 else None


def current_exe_name() -> str:
    """正在运行的 exe 的文件名；源码模式给个默认值（只用于生成脚本）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).name
    from wechat_helper.version import EXE_BASENAME

    return f"{EXE_BASENAME}.exe"


def backup_config(root: Path, current_version: str, now: dt.datetime | None = None) -> Path | None:
    """把整个 `config/` 另存到 `配置备份/<日期>_自<旧版本>/config`。没有 config 就返回 None。"""
    source = Path(root) / "config"
    if not source.is_dir():
        return None
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    target = Path(root) / BACKUP_DIR / f"{stamp}_自{current_version}" / "config"
    shutil.copytree(source, target)
    return target


def _script(root: Path, pid: int, old_exe: str, new_exe: str) -> str:
    folder = UPDATE_DIR
    return "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        f'cd /d "{root}"',
        f'echo [%date% %time%] 开始更新 >> "{folder}\\更新日志.txt"',
        "set n=0",
        ":wait",
        # 用 findstr 不用 find：装了 Git 的电脑上 PATH 里的 `find` 可能是 unix 那个。
        f'tasklist /FI "PID eq {pid}" /FO CSV /NH 2>nul | findstr /C:"\\"{pid}\\"" >nul',
        "if errorlevel 1 goto go",
        "set /a n+=1",
        f"if %n% GTR {_WAIT_EXIT_SECONDS} goto go",
        "ping -n 2 127.0.0.1 >nul",
        "goto wait",
        ":go",
        'rmdir /s /q "_internal"',
        f'robocopy "{folder}\\{STAGING_DIR}\\_internal" "_internal" /E /NFL /NDL /NJH /NJS /NP >nul',
        f'copy /y "{folder}\\{STAGING_DIR}\\{new_exe}" "{new_exe}" >nul',
        # 程序改名的那一版：新 exe 与旧 exe 文件名不同，旧的删掉，免得留两个
        *([f'del /q "{old_exe}" 2>nul'] if old_exe != new_exe else []),
        # 暂存里的 config 已经是「新版为底 + 旧值填回」合并过的（见 `config_merge`），整份盖上去；
        # 授权.json、每日进度这些暂存里没有的文件不会被碰。
        f'robocopy "{folder}\\{STAGING_DIR}\\config" "config" /E /NFL /NDL /NJH /NJS /NP >nul',
        f'rmdir /s /q "{folder}\\{STAGING_DIR}"',
        f'del /q "{folder}\\{ZIP_PREFIX}*.zip" "{folder}\\蔚蓝助手-*.zip" "{folder}\\{PENDING_FILE}" 2>nul',
        f'echo [%date% %time%] 更新完成 >> "{folder}\\更新日志.txt"',
        f'start "" "{new_exe}"',
        '(goto) 2>nul & del "%~f0"',
        "",
    ])


def prepare_apply(root: Path, pending: dict, current_version: str, *, pid: int | None = None,
                  now: dt.datetime | None = None) -> Path:
    """备份配置、解压到暂存、写好替换脚本。返回脚本路径（还没执行）。"""
    root = Path(root)
    backup = backup_config(root, current_version, now)
    if backup is not None:
        logger.info("升级前的配置已备份到 %s", backup)
    staging = _update_dir(root) / STAGING_DIR
    _safe_extract(Path(pending["zip_path"]), staging)
    # 新版配置做底、旧值填回去（新参数自动补齐，使用者调过的值不丢）。合并失败不挡更新：
    # 暂存里除程序数据外的 config 全部丢掉，更新后沿用旧配置，并记一条日志。
    try:
        from wechat_helper.config_merge import merge_config_dir

        for line in merge_config_dir(root / "config", staging / "config"):
            logger.info("配置合并：%s", line)
    except Exception:  # noqa: BLE001
        logger.exception("配置合并失败，更新后沿用旧配置（只更新程序数据）")
        for item in list((staging / "config").iterdir()):
            if item.name in PROGRAM_DATA_FILES:
                continue
            shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
    script = _update_dir(root) / APPLY_SCRIPT
    new_exe = _new_exe_name(_update_dir(root) / STAGING_DIR)
    script.write_text(
        _script(root, pid if pid is not None else os.getpid(), current_exe_name(), new_exe),
        encoding="utf-8",
    )
    return script


def launch(script: Path) -> None:
    """脱离本进程启动脚本（本进程随后必须退出，脚本才等得到）。"""
    # 不能带 DETACHED_PROCESS：没有控制台时 cmd 一启动就退出（实测退出码 1，脚本一行没跑）。
    flags = 0x00000200 | 0x08000000  # NEW_PROCESS_GROUP | NO_WINDOW
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True,
                     cwd=str(script.parent.parent))


def ask_apply_native(pending: dict, current_version: str) -> bool:
    """启动时问一句「现在更新吗」。用 Windows 自带的消息框（`MessageBoxW`），不起 Qt：
    这一刻界面进程还没建，建一个 `QApplication` 再丢掉会让后面真正的界面起不来。

    弹不出来（非 Windows、被禁用）一律当作「否」——**宁可不更新，也不替人做决定**。"""
    try:
        import ctypes

        notes = f"\n\n更新内容：{pending['notes']}" if pending.get("notes") else ""
        flags = 0x4 | 0x20 | 0x10000 | 0x40000  # YESNO | QUESTION | SETFOREGROUND | TOPMOST
        answer = ctypes.windll.user32.MessageBoxW(
            None,
            f"已下载新版本 {pending['version']}（当前 {current_version}）。{notes}"
            "\n\n现在更新吗？\n选「否」本次不更新，之后可以点标题栏的「重启更新」按钮。",
            "更新",
            flags,
        )
        return answer == 6  # IDYES
    except Exception:  # noqa: BLE001
        return False


def _mark_skip(root: Path) -> None:
    """记下「启动时问过、选了否」：之后启动不再问（界面上的按钮还在，想更新随时点）。"""
    record = _update_dir(root) / PENDING_FILE
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        data["skip_prompt"] = True
        record.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        logger.debug("记录跳过更新失败", exc_info=True)


def apply_pending_on_start(root: Path, current_version: str, confirm=None) -> bool:
    """启动时调用：有待安装的包就准备并启动替换脚本，返回 True＝本进程应当立刻退出。

    `confirm(pending) -> bool`：先问一句要不要现在更新（使用者 2026-10-10：下载后启动时
    也确认，选否就跳过）。选否记一笔、之后启动不再问；没传（测试、老调用）就直接更新。

    出任何错都只记日志、清掉残留、返回 False——**更新失败不能让软件起不来**。
    """
    try:
        pending = pending_update(root, current_version)
        if pending is None:
            return False
        if pending.get("skip_prompt"):
            return False
        if confirm is not None and not confirm(pending):
            _mark_skip(root)
            return False
        logger.info("发现已下载的新版本 %s，重启更新", pending["version"])
        launch(prepare_apply(root, pending, current_version))
        return True
    except Exception:  # noqa: BLE001
        logger.exception("应用更新失败，照旧启动当前版本")
        try:
            clear_update_files(root)
        except Exception:  # noqa: BLE001
            pass
        return False


def can_self_update() -> bool:
    """只有打包版能自己更新；源码模式只提示。

    免卡试用包在**没激活**时不自更新（服务器上登记的是正式包，换上去试用就没了）；
    输入有效激活码之后本地有授权缓存，就与正式包一样自更新。
    """
    from wechat_helper.license import trial_auto

    if not getattr(sys, "frozen", False):
        return False
    if not trial_auto.enabled():
        return True
    return _has_license_cache()


def _has_license_cache() -> bool:
    try:
        from wechat_helper.license.store import LicenseStore
        from wechat_helper.paths import runtime_root

        return LicenseStore(runtime_root() / "config" / "授权.json").load() is not None
    except Exception:  # noqa: BLE001
        return False
