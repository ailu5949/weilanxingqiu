# -*- coding: utf-8 -*-
"""免卡试用：打开即在本机试用 N 天，到期回到激活流程；正式包里一步都不走。"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from license_protocol import errors
from tools import trial_build
from wechat_helper.license import gate, trial_auto
from wechat_helper.license.state import LicenseStatus

起点 = dt.datetime(2026, 12, 12, 8, 0, tzinfo=dt.timezone.utc)


def _位置(根: Path) -> list[Path]:
    return [根 / "a" / "r.json", 根 / "b" / "r.json", 根 / "c" / "r.json"]


class 评估Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.位置 = _位置(Path(self._tmp.name))

    def _判(self, now, days=3):
        return trial_auto.evaluate(now, days=days, paths=self.位置)

    def test_首次打开开始试用并写三处(self):
        d = self._判(起点)
        self.assertEqual(d.status, LicenseStatus.有效)
        self.assertTrue(d.can_run)
        self.assertEqual(d.payload["tier"], "试用")
        self.assertTrue(all(p.is_file() for p in self.位置))

    def test_三天内一直有效到期后失效且报到期(self):
        self._判(起点)
        self.assertEqual(self._判(起点 + dt.timedelta(days=2, hours=23)).status, LicenseStatus.有效)
        d = self._判(起点 + dt.timedelta(days=3, minutes=1))
        self.assertEqual(d.status, LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.EXPIRED)
        self.assertEqual(d.reason, trial_auto.ENDED_REASON)

    def test_删掉一两处不会重新开始(self):
        self._判(起点)
        self.位置[0].unlink()
        self.位置[1].unlink()
        d = self._判(起点 + dt.timedelta(days=3, hours=1))
        self.assertEqual(d.status, LicenseStatus.失效)
        # 剩下的那份把缺的补回来
        self.assertTrue(all(p.is_file() for p in self.位置))

    def test_手改日期按已结束处理(self):
        self._判(起点)
        for p in self.位置:
            p.write_text(p.read_text(encoding="utf-8").replace("2026-12-12", "2026-12-20"),
                         encoding="utf-8")
        d = self._判(起点 + dt.timedelta(hours=1))
        self.assertEqual(d.status, LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.EXPIRED)

    def test_只被改坏一处其余好的仍按好的算(self):
        self._判(起点)
        self.位置[0].write_text("乱码", encoding="utf-8")
        self.assertEqual(self._判(起点 + dt.timedelta(hours=1)).status, LicenseStatus.有效)
        self.assertEqual(self._判(起点 + dt.timedelta(days=4)).status, LicenseStatus.失效)

    def test_系统时间调回去被拦住(self):
        self._判(起点)
        self._判(起点 + dt.timedelta(days=2))
        d = self._判(起点 + dt.timedelta(hours=2))
        self.assertEqual(d.status, LicenseStatus.失效)
        self.assertIn("系统时间", d.reason)

    def test_几秒的校时回拨不算(self):
        self._判(起点 + dt.timedelta(hours=5))
        self.assertEqual(self._判(起点 + dt.timedelta(hours=5) - dt.timedelta(minutes=1)).status,
                         LicenseStatus.有效)

    def test_一处都写不下时不放行(self):
        坏 = [Path(self._tmp.name) / "占位文件" / "r.json"]
        (Path(self._tmp.name) / "占位文件").write_text("x", encoding="utf-8")
        d = trial_auto.evaluate(起点, days=3, paths=坏)
        self.assertEqual(d.status, LicenseStatus.失效)
        self.assertFalse(d.can_run)

    def test_没有天数就不是试用(self):
        d = trial_auto.evaluate(起点, days=None, paths=self.位置)
        self.assertEqual(d.status, LicenseStatus.未激活)
        self.assertFalse(any(p.exists() for p in self.位置))


class _假客户端:
    def __init__(self):
        self.调用 = 0

    def check(self, *a, **k):
        self.调用 += 1
        return None


class _假仓库:
    def __init__(self, cached=None):
        self.cached = cached

    def load(self):
        return self.cached

    def clock_rolled_back(self, now):
        return False


class 授权门接线Tests(unittest.TestCase):
    def _门(self, cached=None):
        return gate.LicenseGate(
            client=_假客户端(), store=_假仓库(cached), fingerprint=mock.Mock(),
            app_version="t", clock=lambda: 起点,
        )

    def test_正式包默认没有免卡试用(self):
        self.assertIsNone(trial_auto.DAYS)
        self.assertFalse(trial_auto.enabled())
        self.assertEqual(self._门().refresh("open").status, LicenseStatus.未激活)

    def test_试用包没激活过走试用(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(trial_auto, "DAYS", 3), \
                mock.patch.object(trial_auto, "default_paths", return_value=_位置(Path(tmp))):
            self.assertEqual(self._门().refresh("open").status, LicenseStatus.有效)

    def test_激活过的授权到期后不会退回试用(self):
        缓存 = {"payload": {"code": "X", "machine_id": "m", "expires_at": "2026-01-01T00:00:00+00:00",
                            "issued_at": "2025-12-01T00:00:00+00:00"}, "sig": "s"}
        门 = self._门(缓存)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(trial_auto, "DAYS", 3), \
                mock.patch.object(trial_auto, "default_paths", return_value=_位置(Path(tmp))), \
                mock.patch("wechat_helper.license.state.verify_payload", return_value=True):
            d = 门.refresh("heartbeat")
            self.assertEqual(d.status, LicenseStatus.失效)
            self.assertEqual(d.error_code, errors.EXPIRED)
            self.assertFalse(any(Path(tmp).rglob("*.json")))

    def test_试用包激活前不自更新_激活后可以(self):
        from wechat_helper import updater

        with mock.patch.object(updater.sys, "frozen", True, create=True):
            self.assertTrue(updater.can_self_update())
            with mock.patch.object(trial_auto, "DAYS", 3), \
                    mock.patch.object(updater, "_has_license_cache", return_value=False):
                self.assertFalse(updater.can_self_update())
            with mock.patch.object(trial_auto, "DAYS", 3), \
                    mock.patch.object(updater, "_has_license_cache", return_value=True):
                self.assertTrue(updater.can_self_update())


class 打包注入Tests(unittest.TestCase):
    def test_环境变量(self):
        self.assertIsNone(trial_build.auto_trial_days_from_env({}))
        self.assertEqual(trial_build.auto_trial_days_from_env({"AUTO_TRIAL_DAYS": "3"}), 3)
        with self.assertRaises(ValueError):
            trial_build.auto_trial_days_from_env({"AUTO_TRIAL_DAYS": "三"})
        with self.assertRaises(ValueError):
            trial_build.auto_trial_days_from_env({"AUTO_TRIAL_DAYS": "3", "TRIAL_DAYS": "7"})

    def test_名字与钩子(self):
        self.assertEqual(trial_build.auto_dist_name("甲-1.0.0", None), "甲-1.0.0")
        self.assertEqual(trial_build.auto_dist_name("甲-1.0.0", 3), "甲-1.0.0-免卡试用3日")
        self.assertIn("_trial_auto.DAYS = 3", trial_build.auto_hook_source(3))

    def test_spec接线(self):
        spec = (Path(__file__).resolve().parents[1] / "打包" / "助手.spec").read_text(encoding="utf-8")
        for 片段 in ("auto_trial_days_from_env(os.environ)", "auto_hook_source(AUTO_TRIAL_DAYS)",
                     "RUNTIME_HOOKS.append(str(自动钩子))", "auto_dist_name("):
            self.assertIn(片段, spec)


class 到期弹窗Tests(unittest.TestCase):
    def test_试用到期的标题(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from wechat_helper.license.state import Decision
        from wechat_helper.ui import main_window as mw

        d = Decision(LicenseStatus.失效, trial_auto.ENDED_REASON, error_code=errors.EXPIRED)
        fake = mock.Mock()
        fake._renew_box = None
        with mock.patch.object(mw, "QMessageBox") as box_cls:
            mw.MainWindow._prompt_renew(fake, d)
        box = box_cls.return_value
        box.setWindowTitle.assert_called_with("试用已结束")


if __name__ == "__main__":
    unittest.main()
