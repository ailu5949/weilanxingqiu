# -*- coding: utf-8 -*-
"""更新时合并配置：新版为底、旧值填回。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper import config_merge as cm


class 合并规则Tests(unittest.TestCase):
    def test_新键补上_旧值保留_旧独有的留着(self):
        新 = {"a": 1, "b": {"x": 1, "y": 2}, "新": 9}
        旧 = {"a": 5, "b": {"x": 7}, "我的": 3}
        self.assertEqual({"a": 5, "b": {"x": 7, "y": 2}, "新": 9, "我的": 3}, cm.merge_dict(新, 旧))

    def test_说明用新版的(self):
        self.assertEqual({"说明": ["新"]}, cm.merge_dict({"说明": ["新"]}, {"说明": ["旧"]}))

    def test_技能优先级保留旧顺序_新条目追加到末尾_必抢标记不算新条目(self):
        新 = {"技能优先级": ["甲_乙", "丙_乙", "丁_乙"]}
        旧 = {"技能优先级": ["★丙_乙", "甲_乙", "戊_乙"]}
        self.assertEqual(["★丙_乙", "甲_乙", "戊_乙", "丁_乙"], cm.merge_dict(新, 旧)["技能优先级"])

    def test_普通列表用旧的整个列表(self):
        self.assertEqual(["第10层"], cm.merge_dict({"难度层数": ["第1层", "第2层"]}, {"难度层数": ["第10层"]})["难度层数"])

    def test_英雄规则只补已列出英雄的缺字段_新版多出来的英雄不补(self):
        新 = {"英雄": {"剑仙": {"最少保留": 1, "需要相连": False}, "雷神": {"最少保留": 3, "需要相连": True}}}
        旧 = {"英雄": {"剑仙": {"最少保留": 2}}}
        结果 = cm.merge_dict(新, 旧)["英雄"]
        self.assertEqual({"剑仙": {"最少保留": 2, "需要相连": False}}, 结果)


class 目录合并Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.live = Path(self.tmp.name) / "live"
        self.new = Path(self.tmp.name) / "new"
        for d in (self.live / "方案" / "队长", self.new / "方案" / "队长"):
            d.mkdir(parents=True)

    def _写(self, path, data, crlf=False):
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    def test_方案按同名或默认方案当模板_只处理使用者已有的(self):
        self._写(self.new / "方案" / "队长" / "默认方案.json", {"技能优先级": ["甲_乙", "新_乙"], "新字段": 1})
        self._写(self.new / "方案" / "队长" / "雷神.json", {"技能优先级": ["雷_神"], "新字段": 2})
        self._写(self.new / "方案" / "队长" / "新方案.json", {"技能优先级": []})
        self._写(self.live / "方案" / "队长" / "我的方案.json", {"技能优先级": ["甲_乙"]}, crlf=True)
        self._写(self.live / "方案" / "队长" / "雷神.json", {"技能优先级": ["雷_神"], "新字段": 99})
        cm.merge_config_dir(self.live, self.new)
        自 = json.loads((self.new / "方案" / "队长" / "我的方案.json").read_text(encoding="utf-8"))
        self.assertEqual({"技能优先级": ["甲_乙", "新_乙"], "新字段": 1}, 自)   # 默认方案当模板
        self.assertIn(b"\r\n", (self.new / "方案" / "队长" / "我的方案.json").read_bytes())  # 换行风格保留
        雷 = json.loads((self.new / "方案" / "队长" / "雷神.json").read_text(encoding="utf-8"))
        self.assertEqual(99, 雷["新字段"])                                       # 同名方案用它自己的新版
        self.assertFalse((self.new / "方案" / "队长" / "新方案.json").exists())  # 使用者没有的新版方案不加
        self.assertFalse((self.new / "方案" / "队长" / "默认方案.json").exists())

    def test_用户设置与runtime合并_旧的不存在就用新版(self):
        self._写(self.new / "用户设置.json", {"a": 1, "b": 2})
        self._写(self.new / "runtime.json", {"x": 1})
        self._写(self.live / "用户设置.json", {"a": 9})
        cm.merge_config_dir(self.live, self.new)
        self.assertEqual({"a": 9, "b": 2}, json.loads((self.new / "用户设置.json").read_text(encoding="utf-8")))
        self.assertEqual({"x": 1}, json.loads((self.new / "runtime.json").read_text(encoding="utf-8")))

    def test_合并结果能被真正的配置校验接受(self):
        """用仓库自己的出厂配置当新版、当旧版，合并结果必须仍然能被 `config.py` 读进来。"""
        from wechat_helper.config import load_runtime_config

        root = Path(__file__).resolve().parents[1] / "config"
        暂存 = Path(self.tmp.name) / "暂存配置"
        import shutil

        shutil.copytree(root, 暂存)
        cm.merge_config_dir(root, 暂存)
        load_runtime_config(user_path=暂存 / "用户设置.json", preset_root=暂存 / "方案")


if __name__ == "__main__":
    unittest.main()
