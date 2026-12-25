# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包脚本（文件夹版 onedir）。

    python -m PyInstaller 打包/助手.spec --noconfirm

## 为什么是文件夹版而不是单文件

单文件每次启动都要把几十兆素材解到临时目录，慢几秒；而且 `config/` 无论如何都
得放在外面（界面要就地改写它），所以「单文件」这个卖点本来就不成立——发出去的
仍然是一个文件夹。文件夹版还有个实际好处：朋友要放「指定好友的名字截图」时，
`好友/` 就在眼前。

## 两个根，别混

- **素材**（`英雄/`、`技能/` 等）打进 `_internal/`。各识别器写的是
  `Path(__file__).resolve().parents[1] / "英雄"`，冻结后正好指向 `_internal`，
  **代码一个字都不用改**。
- **配置**（`config/`）不打进包，而是以 `config出厂/` 的名字放进 `_internal`，
  首次启动时由 `first_run.ensure_user_config()` 复制到 exe 旁边。
  详见 `wechat_helper/paths.py` 的模块说明。

## 素材清单是算出来的

`datas` 从 `打包/素材清单.txt` 读，那份清单由
`python -m tools.asset_manifest --写清单` 生成，记录的是「跑一遍
`AutomationRunner.build()` 实际读过哪些文件」。**别手改清单**，也别在这里手写
素材列表——有一条测试（`tests/test_packaging_assets.py`）盯着清单的完整性，
手写的东西它管不着。
"""
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
PROJECT_ROOT = SPEC_DIR.parent

import os
import sys

sys.path.insert(0, str(PROJECT_ROOT))

from tools.asset_manifest import (
    MANIFEST_PATH,
    files_under_directory_rules,
    load_manifest,
)
from tools.trial_build import (
    auto_dist_name,
    auto_hook_source,
    auto_trial_days_from_env,
    dist_name,
    hook_source,
    trial_days_from_env,
)
from tools.frame_build import build_factory_config, dist_suffix, profile_from_env
from wechat_helper.version import APP_NAME, AUTHOR, EXE_BASENAME, __version__


def _version_file() -> str:
    """Windows「属性 → 详细信息」里那几行，由 `wechat_helper.version` 现算。

    **不放一个手写的静态文件**：那样版本号就有了第二份，而它漂移时的表现最坏
    ——文件属性上写着一个版本，程序里跑的是另一个，偏偏排查时先看的是文件属性。

    `filevers`/`prodvers` 只收四元组整数，而我们的号是三段，所以末尾补一个 0。
    """
    数字 = tuple(int(part) for part in __version__.split(".")) + (0,)
    数字 = (数字 + (0, 0, 0, 0))[:4]
    资源 = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={数字}, prodvers={数字}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('080404b0', [
        StringStruct('CompanyName', '{AUTHOR}'),
        StringStruct('LegalCopyright', '作者：{AUTHOR}'),
        StringStruct('FileDescription', '永远的蔚蓝星球 合作副本辅助'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('InternalName', '{APP_NAME}'),
        StringStruct('OriginalFilename', '{EXE_BASENAME}.exe'),
        StringStruct('ProductName', '{APP_NAME}'),
        StringStruct('ProductVersion', '{__version__}'),
    ])]),
    VarFileInfo([VarStruct('Translation', [0x0804, 1200])]),
  ]
)
"""
    路径 = PROJECT_ROOT / "build" / "版本信息.txt"
    路径.parent.mkdir(parents=True, exist_ok=True)
    路径.write_text(资源, encoding="utf-8")
    return str(路径)


def _datas():
    """(源路径, 包内目标目录) 列表。"""
    items = []

    # 逐个列出的素材：保持原有的相对目录结构，否则 `parents[1] / "用户游戏截图"`
    # 那套路径会找不到东西。
    for relative in sorted(load_manifest()):
        source = PROJECT_ROOT / relative
        if source.is_file():
            items.append((str(source), str(Path(relative).parent)))

    # 整份带走的目录——**逐个文件加，不能整目录扔给 PyInstaller**。
    #
    # 原先是 `items.append((str(PROJECT_ROOT / rule), rule))`，那样 PyInstaller 会把
    # 整个目录原样复制，`DIRECTORY_RULE_EXCEPTIONS` 一个字都不起作用。2026-08-17
    # 加例外时就踩了：清单那边算得好好的、测试全绿，**包里却一张没少**——因为那
    # 几条测试验的是清单逻辑，验不到这个文件。是量打包产物才发现的。
    for relative in sorted(files_under_directory_rules(skip_lazy=False)):
        source = PROJECT_ROOT / relative
        if source.is_file():
            items.append((str(source), str(Path(relative).parent)))

    # config/ 要打**两份**，因为那个目录里混着两类东西：
    #
    #   config出厂/  首次启动时整份复制到 exe 旁边，之后使用者改的是那一份
    #                （用户设置、方案、runtime.json、难度层清单）
    #   config/      留在包内给**程序数据**用：星级模板取材.json 与
    #                page_signatures.json。这两份由 `__file__` 定位，而且它们的
    #                父目录还被用来找 `用户游戏截图/`——挪到 exe 旁边的话，
    #                star_detector 会去 `<exe>/用户游戏截图/` 找取材图，找不到。
    #
    # 打两份看着重复，但它表达的是两件不同的事。合成一份必然有一半是错的。
    items.append((str(出厂配置目录), "config出厂"))
    items.append((str(PROJECT_ROOT / "config"), "config"))
    return items


if not MANIFEST_PATH.exists():
    raise SystemExit(
        f"素材清单不存在：{MANIFEST_PATH}\n"
        "先跑一次：python -m tools.asset_manifest --写清单"
    )


# 试用期天数按**包**注入：`set TRIAL_DAYS=7` / `=30`，不设就是出厂那个包
# （行为与从前一字不差）。手改 `expiry.TRIAL_DAYS` 再打包是已经踩过的坑——
# PyInstaller 缓存分析结果，不 `--clean` 会打出一个内容是旧值的包，详见
# `tools/trial_build.py`。**两次构建之间仍然要带 `--clean`。**
TRIAL_DAYS = trial_days_from_env(os.environ)

# 免卡试用包：`set AUTO_TRIAL_DAYS=3`，打开即在本机试用 3 天、到期才要激活码。
# 不设就是正式包，那条代码路径一步都不走。同样靠运行时钩子注入、同样要 `--clean`。
AUTO_TRIAL_DAYS = auto_trial_days_from_env(os.environ)

# 画面规格按**包**注入：`set FRAME_PROFILE=916` 打「9:16 版」，不设就是标准版。
# 改的是出厂配置的**副本**（`build/config出厂_9比16`），仓库里那份不动；两个包代码一样，
# 差别只在「画面规格」的默认值与文件夹名。详见 `tools/frame_build.py`。
FRAME_PROFILE = profile_from_env(os.environ)
出厂配置目录 = PROJECT_ROOT / "config"
if FRAME_PROFILE is not None:
    出厂配置目录 = build_factory_config(
        PROJECT_ROOT / "config", PROJECT_ROOT / "build" / "config出厂_9比16", FRAME_PROFILE
    )

RUNTIME_HOOKS = []
if TRIAL_DAYS is not None:
    钩子 = PROJECT_ROOT / "build" / "试用期钩子.py"
    钩子.parent.mkdir(parents=True, exist_ok=True)
    钩子.write_text(hook_source(TRIAL_DAYS), encoding="utf-8")
    RUNTIME_HOOKS.append(str(钩子))
if AUTO_TRIAL_DAYS is not None:
    自动钩子 = PROJECT_ROOT / "build" / "免卡试用钩子.py"
    自动钩子.parent.mkdir(parents=True, exist_ok=True)
    自动钩子.write_text(auto_hook_source(AUTO_TRIAL_DAYS), encoding="utf-8")
    RUNTIME_HOOKS.append(str(自动钩子))


a = Analysis(
    [str(PROJECT_ROOT / "打包" / "启动.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=_datas(),
    hiddenimports=[
        # cryptography 的后端是运行时才 import 的，PyInstaller 的静态分析看不见它，
        # 漏掉的表现是**打包版一激活就崩**，而源码模式一切正常。
        "cryptography.hazmat.bindings._rust",
    ],
    hookspath=[],
    runtime_hooks=RUNTIME_HOOKS,
    # 压体积。**不要排除 PySide6 的任何东西**——界面就是入口。
    excludes=[
        "tkinter",
        "matplotlib",
        "scipy",
        "pandas",
        "pytest",
        "tests",
        "tools",
    ],
    noarchive=False,
)

# ---- 压体积：只去掉**确认用不到**的大块，素材与方案一个都不动 ----
# 界面只用 QtWidgets，没有 QML／Quick／Pdf／虚拟键盘；opencv 只读图不读视频
# （ffmpeg 后端 28 MB）；opengl32sw 是 Qt 无显卡时的软件 GL（20 MB），Widgets 不走 GL。
# 按**文件名**滤，不动 PySide6 的 Python 模块，所以不会出现「界面起不来」的静默失效
# ——打完包要跑一遍 --check 与界面冒烟（见发行流程）。
_DROP_BINARIES = (
    "opencv_videoio_ffmpeg",
    "opengl32sw",
    "qt6quick", "qt6qml", "qt6pdf", "qt6virtualkeyboard",
)
_DROP_PATH_PARTS = (
    "pyside6/translations",
    "pyside6/plugins/platforminputcontexts",
    "pyside6/qml",
)


def _keep(entry):
    dest = entry[0].replace("\\", "/").lower()
    name = dest.rsplit("/", 1)[-1]
    if any(name.startswith(prefix) for prefix in _DROP_BINARIES):
        return False
    return not any(part in dest for part in _DROP_PATH_PARTS)


a.binaries = [entry for entry in a.binaries if _keep(entry)]
a.datas = [entry for entry in a.datas if _keep(entry)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name=EXE_BASENAME,
    debug=False,
    strip=False,
    upx=False,  # UPX 压缩会显著提高杀软误报率，而这个程序本来就已经很像被误报的样子
    version=_version_file(),
    # **先出带控制台的版本。** windowed 模式下 print 与未捕获异常全部消失，
    # 朋友遇到问题只会说「双击没反应」——那是最难查的形态。实机验收干净之后
    # 再改成 False。
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    # **文件夹名带版本号**：`dist/蔚蓝助手-<版本>/`。发出去的是一整个文件夹，
    # 而朋友那边多半会同时存着两三个版本；名字一样的话，谁也说不清正在跑的是哪个，
    # 覆盖解压还会把两版的文件混在一起。exe 本身不带版本号——路径里已经有了，
    # 而快捷方式与「找不到 xx.exe」这类提示照着固定名字说更省事。
    name=dist_suffix(auto_dist_name(dist_name(APP_NAME, __version__, TRIAL_DAYS), AUTO_TRIAL_DAYS), FRAME_PROFILE),
)
