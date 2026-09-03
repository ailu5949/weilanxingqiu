# -*- coding: utf-8 -*-
"""打包要带哪些素材——**让程序自己说，不要手抄**。

## 为什么不能手写这份清单

手写必然会漏，而漏掉一张的表现是「打包版某个页面永远认不出」——程序照跑、
日志安静，只有实机才发现。这与本项目反复栽的那几类（缺卡片模板的技能、缺字模
的难度层）是同一种静默失效。

做法是把 `AutomationRunner.build()` 跑一遍并记录它**实际打开了哪些文件**。
`build()` 本来就会把全部模板建起来（`TextRecognizer.build`、`StarDetector.build`、
`UpgradeCardDetector.build`、页面签名锚点……），所以它读过的集合，**定义上**
就是「起动这个程序需要的素材」。

## 两种读文件的方式都要拦

- `PIL.Image.open` / `json.load(open(...))` 走 Python 的 `open()`，
  `sys.addaudithook` 收得到；
- **`np.fromfile` 收不到**——它在 C 层自己开文件，不触发审计事件。而
  `hero_detector`、`mount_detector`、`star_detector` 三处偏偏都用它
  （中文路径下 `cv2.imread` 在 Windows 上读不了，只能 `imdecode(np.fromfile(...))`）。
  漏掉这一路等于漏掉最大的三个素材目录，所以另外包一层。

只拦一种是这份脚本最容易犯的错，写在这里免得日后有人「简化」掉。

## 目录规则：有些素材 `build()` 时不一定读得到

按目录整份带走的那几个，原因各不相同：

- `好友/` —— **运行中才按需打开**：`invite_dialog_detector` 在匹配那一刻才
  `Image.open(friend_template_path(...))`，而且只开配置里那一个名字。审计对它
  天生是瞎的（读 0 次），见 `LAZY_DIRECTORY_RULES`；
- `技能/提取卡片变体/` —— 同一技能的额外样本，读不读取决于配置里有哪些技能；
- `英雄/`、`坐骑技能/`、`技能/提取卡片/` —— 游戏加英雄／加坐骑／加技能时会多
  文件，而那正是**不该**每次重新生成清单的场合：目录规则天然跟得上。

**这份名单曾经保守过头。** 2026-08-17 清了一次：`状态/`（10 张只读 3 张）、
`用户游戏截图/接受组队邀请/难度层`（10 读 6）、`用户游戏截图/难度关卡选择`
（6 读 4）三条整份带走，合计约 8 MB 从来没被打开过却进了安装包。它们已经撤掉，
改由审计逐个列出。判断依据只有一条：**留下的每条都要说得出「为什么审计看不见它，
或者为什么它会长」**，说不出就不该整份带。

## 「没读过就能删」在哪成立、在哪不成立

**成立**：装配时读的那一批。而且它**与配置无关**——实测把指定好友招募、队员路线、
杂项任务、日常任务逐个打开各装配一遍，四个变体读到的都是同一批 268 个文件，一个
不差（`build()` 无条件建全部识别器）。所以不必穷举配置组合；曾经写过一版
「多配置取并集」，量下来并集恒等于单跑，是假的安全感，已删。

**不成立**：运行中按需打开的（目前只有 `好友/`）。对它们「没读过」是常态。

## 用法

    python -m tools.asset_manifest --写清单     # 重新生成 打包/素材清单.txt
    python -m tools.asset_manifest --查         # 只报告，不写文件
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: 清单文件。**要进版本库**——它是「哪些文件动不得」的权威，
#: 也是那条覆盖性测试的比对基准。
MANIFEST_PATH = PROJECT_ROOT / "打包" / "素材清单.txt"

#: 整份带走的目录（相对项目根）。见模块说明「目录规则」。
#:
#: **这份名单要窄，不要保守。** 2026-08-17 清过一次：原先还带着 `状态/`、
#: `用户游戏截图/接受组队邀请/难度层`、`用户游戏截图/难度关卡选择` 三条，而它们
#: 只有一部分文件真的被读——合计约 8 MB 从来没被打开过却进了安装包。那三条已经
#: 撤掉，改由审计逐个列出（读到几张带几张）。**留在这里的每一条都要说得出理由**，
#: 理由只有一个：「内容会增长，而 `build()` 不一定读得到」。
DIRECTORY_RULES: tuple[str, ...] = (
    "英雄",
    "技能/提取卡片",
    "技能/提取卡片变体",
    "坐骑技能",
    "好友",
)

#: 目录规则里**装配时根本不会被打开**的那些——审计对它们天生是瞎的。
#:
#: `好友/` 是唯一一条，而且它的机制值得写清楚：`invite_dialog_detector` 在**匹配
#: 那一刻**才 `Image.open(friend_template_path(...))`，而且**只开配置里那一个名字**。
#: 于是审计跑下来这个目录读 0 次，看着像整个能删——2026-08-17 我就这么判错过两次，
#: 结论是「它是使用者的数据、不该进包」。**那是错的**：删掉它「指定好友招募」当场
#: 失效；而只带配置里那一个也不行，使用者换个好友就得重新打包。
#:
#: 所以这一条必须整份带走，而且「不许夹带没读过的文件」那条测试**必须跳过它**
#: ——对它来说「没读过」是常态，不是浪费。
LAZY_DIRECTORY_RULES: tuple[str, ...] = ("好友",)

#: 从目录规则里**摘出来**的路径（文件或子树）。
#:
#: **摘出来不等于「一律不带」**——它只是失去「整份带走」的待遇，回到按实际读取
#: 逐个列出。`英雄/棋盘+英雄/` 读到的那 7 张照样进清单，没读过的 2 张不进。
#: 所以例外**不会**误删正在用的东西，这一点有测试钉着。
#:
#: 每一条都要写明理由：
DIRECTORY_RULE_EXCEPTIONS: tuple[str, ...] = (
    # 取材图，不是模板。星级模板现在还从这里现裁（66 条里有 21 条），所以**不能
    # 整个不带**——读到的那几张会被逐个列出。等「打包时烤模板」做完，这一条就能
    # 连同整个 `用户游戏截图/` 一起退休。
    "英雄/棋盘+英雄",
    # 开发中的标注参考，与运行无关。
    "英雄/待标注_星级簇代表.png",
    "英雄/待截图命名规则.txt",
)

#: 这些目录下的东西不是素材，另行处理或根本不带：
#:
#: - `config` 是**用户配置**，必须留在 exe 外面（打包时作为「出厂配置」另带一份）；
#: - `cache`、`战斗记录` 是运行时产物；
#: - `tests`、`docs`、`tools` 与运行无关。
NOT_ASSETS: tuple[str, ...] = ("config", "cache", "战斗记录", "tests", "docs", "tools")


def _relative(path: Path) -> str | None:
    """项目根内的路径 → 相对 posix 字符串；根外的返回 ``None``。"""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except (ValueError, OSError):
        return None


class _Recorder:
    """记录一次装配读过的全部文件。

    审计钩子一旦装上就摘不掉，所以用 `recording` 这个开关把它关成一次布尔判断
    ——测试进程里它会一直在，不能让它拖慢别的用例。
    """

    def __init__(self) -> None:
        self.paths: set[str] = set()
        self.recording = False
        self._hooked = False

    def install(self) -> None:
        if self._hooked:
            return
        self._hooked = True

        def hook(event: str, args) -> None:
            if not self.recording or event != "open":
                return
            name = args[0]
            if isinstance(name, (str, bytes, Path)):
                self._add(name)

        sys.addaudithook(hook)

        # `np.fromfile` 在 C 层开文件，审计钩子收不到——必须另外包一层。
        import numpy

        original = numpy.fromfile

        def fromfile(file, *args, **kwargs):
            if self.recording:
                self._add(file)
            return original(file, *args, **kwargs)

        numpy.fromfile = fromfile

    def _add(self, name) -> None:
        try:
            path = Path(name.decode() if isinstance(name, bytes) else name)
        except (ValueError, UnicodeDecodeError):
            return
        relative = _relative(path if path.is_absolute() else PROJECT_ROOT / path)
        if relative is None:
            return
        if relative.split("/", 1)[0] in NOT_ASSETS:
            return
        if path.suffix.lower() in {".py", ".pyc", ".pyd", ".dll", ".txt", ".md"}:
            return
        self.paths.add(relative)


_RECORDER = _Recorder()


def collect_opened_assets() -> set[str]:
    """跑一遍生产装配，返回它实际读过的素材（相对路径）。

    **它只看得见「装配时」读的文件。** 运行中按需打开的（见
    :data:`LAZY_DIRECTORY_RULES`）它一个都收不到，那类只能靠目录规则整份带走。

    读取集**与配置无关**：`AutomationRunner.build()` 无条件把每个识别器都建起来。
    2026-08-17 实测过——把指定好友招募、队员路线、杂项任务、日常任务逐个打开各跑
    一遍，四个变体读到的都是同一批 268 个文件，一个不差。所以这里不必也不该去
    穷举配置组合；曾经写过一版「多配置取并集」，量下来并集恒等于单跑，那是**假的
    安全感**，已经删掉。真正看不见的是懒加载那一类，而那要靠目录规则，不是靠换配置。
    """
    from wechat_helper.runner import AutomationRunner
    from wechat_helper.runtime import RuntimeController

    _RECORDER.install()
    _RECORDER.paths.clear()
    _RECORDER.recording = True
    try:
        AutomationRunner.build(RuntimeController())
    finally:
        _RECORDER.recording = False
    return set(_RECORDER.paths)


def _excepted(relative: str) -> bool:
    """这条路径是否被从目录规则里摘出来了。"""
    return any(
        relative == item or relative.startswith(f"{item}/")
        for item in DIRECTORY_RULE_EXCEPTIONS
    )


def covered_by_directory_rule(relative: str) -> bool:
    """这个文件是否已经被某条目录规则罩住（摘出来的例外不算）。"""
    if _excepted(relative):
        return False
    return any(
        relative == rule or relative.startswith(f"{rule}/") for rule in DIRECTORY_RULES
    )


def files_under_directory_rules(*, skip_lazy: bool = True) -> set[str]:
    """目录规则实际会带走的全部文件（已扣掉例外）。

    打包脚本按目录整份复制，所以这就是「不经审计就进包的那一批」——那条
    「不许夹带没读过的文件」的测试比的正是它。

    `skip_lazy` 默认跳过 :data:`LAZY_DIRECTORY_RULES`：那些目录装配时一个文件都
    不会打开，拿「读没读过」去衡量它们只会得出错误结论。
    """
    found: set[str] = set()
    for rule in DIRECTORY_RULES:
        if skip_lazy and rule in LAZY_DIRECTORY_RULES:
            continue
        for path in (PROJECT_ROOT / rule).rglob("*"):
            if not path.is_file():
                continue
            relative = _relative(path)
            if relative is not None and not _excepted(relative):
                found.add(relative)
    return found


def load_manifest() -> set[str]:
    """读清单里那些**逐个列出**的文件（目录规则不写进去）。"""
    if not MANIFEST_PATH.exists():
        return set()
    return {
        line.strip()
        for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def build_manifest() -> list[str]:
    """算出「要逐个列出的文件」：装配读过的，减去目录规则已经罩住的。"""
    return sorted(
        relative
        for relative in collect_opened_assets()
        if not covered_by_directory_rule(relative)
    )


def write_manifest() -> list[str]:
    listed = build_manifest()
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        "# 打包时要逐个带上的素材文件（相对项目根）。\n"
        "#\n"
        "# **这份文件是生成的，别手改**：\n"
        "#     python -m tools.asset_manifest --写清单\n"
        "# 它记录的是「跑一遍 AutomationRunner.build() 实际读过哪些文件」。\n"
        "#\n"
        "# 按目录整份带走的那几个不在这里，见 tools/asset_manifest.py 的\n"
        "# DIRECTORY_RULES：" + "、".join(DIRECTORY_RULES) + "\n"
        "\n" + "\n".join(listed) + "\n",
        encoding="utf-8",
    )
    return listed


def main(argv: list[str]) -> int:
    listed = build_manifest()
    total = len(listed) + sum(
        1 for rule in DIRECTORY_RULES for _ in (PROJECT_ROOT / rule).rglob("*")
        if _.is_file()
    )
    size = 0
    for relative in listed:
        path = PROJECT_ROOT / relative
        if path.exists():
            size += path.stat().st_size
    for rule in DIRECTORY_RULES:
        for path in (PROJECT_ROOT / rule).rglob("*"):
            if path.is_file():
                size += path.stat().st_size

    print(f"逐个列出的文件：{len(listed)} 个")
    print(f"目录规则：{len(DIRECTORY_RULES)} 条 —— {'、'.join(DIRECTORY_RULES)}")
    print(f"合计约 {total} 个文件、{size / 1e6:.1f} MB")

    if "--写清单" in argv:
        write_manifest()
        print(f"已写入 {MANIFEST_PATH.relative_to(PROJECT_ROOT)}")
    else:
        print("（只是查看；要写文件请加 --写清单）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
