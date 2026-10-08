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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", help="例如 tests.test_guild_claim_interval")
    parser.add_argument("--full", action="store_true", help="显式运行全部客户端测试")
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
