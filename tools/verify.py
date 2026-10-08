"""按模块验证，限制 OpenCV 线程并把详细输出留在日志；全套需显式 --full。"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
import sys
import time
import unittest
from collections import defaultdict


#: 「整库扫描」类测试：对 `用户游戏截图/` 里几百张图逐张识别，每个 4~6 分钟，五个加起来占
#: 全套约一半时间（实测 2154 秒里的 1700 秒）。**只有改了识别算法、页面签名、共用素材**才需要
#: 跑；改配置、调度、界面、文案时用 `--skip-corpus` 跳过它们。打包前那一次全套照常全跑。
CORPUS_CLASSES = (
    "test_stamina_detector.扫一遍全部截图Tests",
    "test_ticket_detector.别处不许读出数来Tests",
    "test_single_card_popup.页面签名Tests",
    "test_mode_select.模式选择页面签名Tests",
    "test_double_reward_confirm_signature.新锚点没有把别的页面罩进来Tests",
)


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


def without_corpus(suite: unittest.TestSuite) -> unittest.TestSuite:
    """去掉整库扫描类测试，其余原样。"""
    kept = unittest.TestSuite()
    for test in _flatten(suite):
        if not test.id().removeprefix("tests.").startswith(CORPUS_CLASSES):
            kept.addTest(test)
    return kept


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", help="例如 tests.test_guild_claim_interval")
    parser.add_argument("--full", action="store_true", help="显式运行全部客户端测试")
    parser.add_argument(
        "--skip-corpus", action="store_true",
        help="全套里跳过五个整库扫描类测试（省约一半时间；改识别／页面签名时不要用）",
    )
    parser.add_argument("--slow", type=int, default=0, metavar="N", help="结束后列出最慢的 N 个测试模块")
    args = parser.parse_args(argv)
    if bool(args.modules) == args.full:
        parser.error("指定测试模块，或单独使用 --full；不会默认启动全套回归")

    import cv2

    cv2.setNumThreads(1)
    root = Path(__file__).resolve().parents[1]
    # tests/ 没有 __init__.py：不能传 top_level_dir（会报「Start directory is not importable」），
    # 靠仓库根在 sys.path 里让 `tests.xxx` 可导入。
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    log = root / "build" / f"验证-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as stream, redirect_stdout(stream), redirect_stderr(stream):
        loader = unittest.defaultTestLoader
        suite = (loader.discover(str(root / "tests"))
                 if args.full else loader.loadTestsFromNames(args.modules))
        if args.skip_corpus:
            suite = without_corpus(suite)
        durations: dict[str, float] = defaultdict(float)

        class _Result(unittest.TextTestResult):
            def startTest(self, test):
                self._began = time.monotonic()
                super().startTest(test)

            def stopTest(self, test):
                super().stopTest(test)
                durations[".".join(test.id().split(".")[:2])] += time.monotonic() - self._began

        result = unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=_Result).run(suite)
    print(f"{'通过' if result.wasSuccessful() else '失败'}：{result.testsRun} 项，"
          f"失败 {len(result.failures)}，错误 {len(result.errors)}，跳过 {len(result.skipped)}，"
          f"{time.monotonic() - started:.1f} 秒。日志：{log}")
    for name, seconds in sorted(durations.items(), key=lambda item: -item[1])[:args.slow]:
        print(f"  {seconds:7.1f} 秒  {name}")
    for test, _ in result.failures + result.errors:
        print(f"  未通过：{test.id()}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
