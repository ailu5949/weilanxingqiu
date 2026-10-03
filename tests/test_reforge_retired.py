# -*- coding: utf-8 -*-
"""图腾洗炼已停用（使用者 2026-10-03 拍板：官方已改版，那一套不再需要）。

**配置里写开还是关，一律按关处理。** 只在界面上置灰是不够的：朋友手上的旧配置
可能开着它，而杂项任务一开，本次运行就整块跳过合作模式——整晚一局副本都不打。
界面置灰之后人还关不掉它，于是只能由加载这一处兜住。

**停用不是删掉**：洗炼流水线的代码与测试原样留着（那些测试临时把
`TOTEM_REFORGE_RETIRED` 拨回 False），哪天官方那一页又能用了，翻一个常量就回来。
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tests._live_config import live_user_payload
from wechat_helper import config as config_module
from wechat_helper.config import ConfigError, load_runtime_config

try:  # pragma: no cover - 装没装 Qt 是环境差异，不是分支
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

_开着的洗炼 = {
    "启用": True,
    "图腾洗炼": {
        "启用": True,
        "洗炼位置": ["项链"],
        "洗炼目标": ["银币装"],
        "目标判定": "任一满足",
    },
}


def _写配置(tmp: Path, *, 合作=True, 日常=True, 杂项=None) -> Path:
    base = live_user_payload()
    base["合作模式"]["启用"] = 合作
    base["日常任务"]["启用"] = 日常
    base.pop("杂项任务", None)
    if 杂项 is not None:
        base["杂项任务"] = 杂项
    path = tmp / "用户设置.json"
    path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    return path


def _载入(**kw):
    with tempfile.TemporaryDirectory() as tmp:
        path = _写配置(Path(tmp), **kw)
        return load_runtime_config(user_path=path, preset_root=Path("config/方案"))


class 配置一律按关Tests(unittest.TestCase):
    def test_停用开关是开着的(self):
        self.assertTrue(config_module.TOTEM_REFORGE_RETIRED)

    def test_配置里开着也不生效(self):
        config = _载入(杂项=_开着的洗炼)

        self.assertFalse(config.misc_tasks.active)
        self.assertFalse(config.misc_tasks.enabled)

    def test_记下配置里原本开着(self):
        """启动提示要靠它判断「这份配置原本想洗炼」。"""
        self.assertTrue(_载入(杂项=_开着的洗炼).misc_tasks.retired_requested)

    def test_配置里关着就不算原本开着(self):
        self.assertFalse(_载入(杂项={"启用": False}).misc_tasks.retired_requested)
        self.assertFalse(_载入().misc_tasks.retired_requested)

    def test_里面写得不全也不报错(self):
        """旧配置不能因为一节已经停用的内容而起不来。"""
        config = _载入(杂项={"启用": True, "图腾洗炼": {"启用": True}})

        self.assertFalse(config.misc_tasks.active)

    def test_只开了图腾洗炼时报错要说明是停用了(self):
        with self.assertRaises(ConfigError) as 捕获:
            _载入(合作=False, 日常=False, 杂项=_开着的洗炼)

        self.assertIn("图腾洗炼已停用", str(捕获.exception))


class 启动提示Tests(unittest.TestCase):
    def test_原本开着时启动要说一句(self):
        from wechat_helper.app import describe_misc_startup_notice

        提示 = describe_misc_startup_notice(False, retired_requested=True)

        self.assertIsNotNone(提示)
        self.assertIn("图腾洗炼已停用", 提示)

    def test_原本就关着时不说(self):
        from wechat_helper.app import describe_misc_startup_notice

        self.assertIsNone(describe_misc_startup_notice(False, retired_requested=False))

    def test_两个入口都把原本开着这件事传进去(self):
        """控制台与配置界面各调一次，漏一处就是一个入口一声不响。"""
        根 = Path(__file__).resolve().parents[1] / "wechat_helper"
        for 文件 in (根 / "app.py", 根 / "ui" / "worker.py"):
            with self.subTest(文件=文件.name):
                self.assertIn("retired_requested=", 文件.read_text(encoding="utf-8"))


class 自检报告Tests(unittest.TestCase):
    def test_check_里说清已停用(self):
        from wechat_helper.app import report_misc_tasks
        from wechat_helper.config import MiscTaskSettings

        输出 = io.StringIO()
        with redirect_stdout(输出):
            report_misc_tasks(MiscTaskSettings())

        self.assertIn("图腾洗炼已停用", 输出.getvalue())


@unittest.skipUnless(HAS_QT, "需要 PySide6")
class 界面整页置灰Tests(unittest.TestCase):
    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_misc import MiscPage

        self._app = QApplication.instance() or QApplication([])
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._page = MiscPage(load_document(_写配置(Path(self._tmp.name), 杂项=_开着的洗炼)))
        self.addCleanup(self._page.deleteLater)

    def test_顶部写明已停用(self):
        self.assertIn("图腾洗炼已停用", self._page.retired_notice_text())

    def test_两个开关都选不了(self):
        self.assertFalse(self._page.enabled_switch().isEnabled())
        self.assertFalse(self._page.reforge_switch().isEnabled())

    def test_下面的内容也选不了(self):
        self.assertFalse(self._page.body_widget().isEnabled())
        self.assertFalse(self._page.reforge_body_widget().isEnabled())


if __name__ == "__main__":
    unittest.main()
