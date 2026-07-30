# -*- coding: utf-8 -*-
"""用户设置的就地读写。

**「说明」数组是文档本身，不是可再生数据。** JSON 没有注释语法，`用户设置.json`
里那些「说明」是唯一写着规则优先级的地方——合成规则那节 20 行说明讲清了「僵局
强制合成 → 场上下限 → 逐英雄四项 → 先合低星」这个判定顺序，光看字段名看不出来。
界面保存时若把它们重排、改写或丢掉，等于把文档删了，而且删得无声无息。

因此本模块的第一性质是：**读进来再写出去，所有「说明」逐字节不变**。

第二性质是**保存要么完整成功、要么原文件一点没动**：写坏一半的配置会让程序下次
起不来，而那时使用者手上已经没有正确的版本了。做法是先写 .tmp、用真正的解析器
试解析、只有通过才 os.replace。

本文件里的断言刻意**不写死任何具体配置值**，一律与载入时的原始副本比较——
`用户设置.json` 里的数字是使用者随时会改的（每天局数、等待毫秒、合成规则都是
日常调整项），写死它们等于每次调游戏偏好都要顺带改一遍测试。
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from wechat_helper import config_io
from wechat_helper.config import ConfigError

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SHIPPED_USER_CONFIG = _PROJECT_ROOT / "config" / "用户设置.json"
_SHIPPED_RUNTIME_CONFIG = _PROJECT_ROOT / "config" / "runtime.json"


class ConfigIoTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.user_path = Path(self._dir.name) / "用户设置.json"
        shutil.copy(_SHIPPED_USER_CONFIG, self.user_path)
        self.runtime_path = _SHIPPED_RUNTIME_CONFIG
        #: 载入前的原始内容，所有「没被改动」类断言都跟它比。
        self.original = json.loads(self.user_path.read_text(encoding="utf-8"))

    def tearDown(self):
        self._dir.cleanup()

    def _written(self) -> dict:
        return json.loads(self.user_path.read_text(encoding="utf-8"))

    def _save(self, doc) -> None:
        config_io.save_document(doc, runtime_path=self.runtime_path)

    def test_round_trip_keeps_every_description_block_verbatim(self):
        """读进来原样写出去，所有「说明」逐字节不变。"""
        doc = config_io.load_document(self.user_path)

        self._save(doc)

        written = self._written()
        self.assertEqual(written["说明"], self.original["说明"])
        self.assertEqual(written["合作模式"]["说明"], self.original["合作模式"]["说明"])
        for role in ("队长", "队员"):
            self.assertEqual(
                written["合作模式"][role]["英雄合成规则"]["说明"],
                self.original["合作模式"][role]["英雄合成规则"]["说明"],
                f"{role} 的合成规则说明被改动了",
            )

    def test_round_trip_changes_nothing_at_all(self):
        """不改任何值时写出去的内容与原文完全相等——多写或少写一个键都算破坏。"""
        doc = config_io.load_document(self.user_path)

        self._save(doc)

        self.assertEqual(self._written(), self.original)

    def test_round_trip_keeps_key_order(self):
        """键顺序不变——顺序被打乱时 git diff 会变成整份文件重写，看不出改了什么。"""
        doc = config_io.load_document(self.user_path)

        self._save(doc)

        self.assertEqual(list(self._written()), list(self.original))
        self.assertEqual(
            list(self._written()["合作模式"]), list(self.original["合作模式"])
        )

    def test_changing_one_value_leaves_everything_else_alone(self):
        doc = config_io.load_document(self.user_path)
        doc.data["每天最多局数"] = self.original["每天最多局数"] + 1

        self._save(doc)

        written = self._written()
        self.assertEqual(written["每天最多局数"], self.original["每天最多局数"] + 1)
        # 其余部分逐键相等：把改动的那一项还原后应当与原文完全一致。
        written["每天最多局数"] = self.original["每天最多局数"]
        self.assertEqual(written, self.original)

    def test_save_rejects_invalid_document_and_leaves_file_untouched(self):
        """试解析失败时原文件一点没动，.tmp 也清理掉。"""
        doc = config_io.load_document(self.user_path)
        doc.data["每天最多局数"] = -1  # 解析器要求非负整数

        with self.assertRaises(ConfigError):
            self._save(doc)

        self.assertEqual(self._written(), self.original)
        self.assertEqual(
            sorted(path.name for path in self.user_path.parent.iterdir()),
            ["用户设置.json"],
            "试解析失败后目录里除了原文件不该有别的东西（.tmp 必须清掉）",
        )

    def test_save_error_message_uses_the_chinese_name_from_the_file(self):
        """报错要用使用者在文件里看到的那个中文名，不拿内部字段名说话。"""
        doc = config_io.load_document(self.user_path)
        doc.data["每天最多局数"] = -1

        with self.assertRaises(ConfigError) as caught:
            self._save(doc)

        self.assertIn("每天最多局数", str(caught.exception))

    def test_save_rejects_a_hero_rule_missing_one_of_its_four_fields(self):
        """界面若只写一半设置项，必须在保存时就被拦下而不是留到下次启动才发作。"""
        doc = config_io.load_document(self.user_path)
        rules = doc.data["合作模式"]["队长"]["英雄合成规则"]["英雄"]
        hero = next(iter(rules))
        del rules[hero]["最少保留"]

        with self.assertRaises(ConfigError) as caught:
            self._save(doc)

        self.assertIn("最少保留", str(caught.exception))
        self.assertEqual(self._written(), self.original)

    def test_diff_count_counts_one_changed_number_as_one(self):
        self.assertEqual(config_io.diff_count({"甲": 9, "乙": 2}, {"甲": 1, "乙": 2}), 1)

    def test_diff_count_is_zero_for_identical_documents(self):
        doc = config_io.load_document(self.user_path)

        self.assertEqual(config_io.diff_count(doc.data, copy.deepcopy(doc.data)), 0)

    def test_diff_count_counts_a_whole_scalar_list_as_one(self):
        """基本类型列表整体算 1 项：拖动排序改了 3 个位置也只算 1 处改动，
        因为使用者的心智模型是「我调了一次顺序」。"""
        saved = {"僵局合成顺序": ["甲", "乙", "丙"]}
        current = {"僵局合成顺序": ["丙", "乙", "甲"]}

        self.assertEqual(config_io.diff_count(current, saved), 1)

    def test_diff_count_skips_description_keys(self):
        """「说明」永不变化，计入只会让计数恒偏。"""
        self.assertEqual(
            config_io.diff_count({"说明": ["新"], "甲": 1}, {"说明": ["旧"], "甲": 1}), 0
        )

    def test_diff_count_recurses_into_nested_objects(self):
        saved = {"合作模式": {"队长": {"英雄合成规则": {"场上英雄数下限": 5}}}}
        current = {"合作模式": {"队长": {"英雄合成规则": {"场上英雄数下限": 6}}}}

        self.assertEqual(config_io.diff_count(current, saved), 1)

    def test_diff_count_notices_an_added_key(self):
        """新增英雄一节要算成改动，否则界面会显示「没有未保存的修改」。"""
        self.assertEqual(config_io.diff_count({"甲": 1, "乙": 2}, {"甲": 1}), 1)

    def test_detect_external_change_is_false_right_after_load(self):
        doc = config_io.load_document(self.user_path)

        self.assertFalse(config_io.detect_external_change(doc))

    def test_detect_external_change_is_true_after_someone_else_writes(self):
        """外部改动必须能发现——闷头覆盖会静默吃掉使用者手工改的东西。

        这条测试当初是偶发失败的，抓出了实现的真问题：原先靠 st_mtime_ns 比对，
        而 Windows 的时间戳更新粒度约 15.6 毫秒，载入与写入落在同一个时钟 tick
        里时两次 mtime 完全相同、检测直接失灵。现在比对内容摘要，与时钟无关。
        """
        doc = config_io.load_document(self.user_path)
        data = self._written()
        data["每天最多局数"] = 99
        self.user_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        self.assertTrue(config_io.detect_external_change(doc))

    def test_detect_external_change_survives_a_write_in_the_same_clock_tick(self):
        """紧挨着载入立刻改写也必须认出来——这正是 mtime 方案失灵的那种情形。

        不 sleep 是刻意的：一旦为了让测试稳定而加延时，就等于把「同一 tick 内改动
        认不出来」这个缺陷从测试里藏了起来。
        """
        for attempt in range(50):
            doc = config_io.load_document(self.user_path)
            self.user_path.write_text(
                json.dumps(
                    {**self.original, "每天最多局数": attempt}, ensure_ascii=False, indent=2
                )
                + "\n",
                encoding="utf-8",
            )
            self.assertTrue(
                config_io.detect_external_change(doc),
                f"第 {attempt} 次紧挨着载入改写后没认出改动",
            )

    def test_rewriting_identical_content_is_not_an_external_change(self):
        """原样重写不算改动。

        编辑器保存未修改的文件、或有人只是 touch 了一下，都会更新时间戳而内容
        没变。这种情况下弹「已被改动」是误报，而误报会训练人无脑点确认，等真有
        冲突时也照点。
        """
        doc = config_io.load_document(self.user_path)
        raw = self.user_path.read_text(encoding="utf-8")
        self.user_path.write_text(raw, encoding="utf-8")

        self.assertFalse(config_io.detect_external_change(doc))

    def test_detect_external_change_is_true_when_the_file_disappears(self):
        """文件被删掉也算改过：直接覆盖会凭空造出一个文件，掩盖掉「有人把它移走了」。"""
        doc = config_io.load_document(self.user_path)
        self.user_path.unlink()

        self.assertTrue(config_io.detect_external_change(doc))

    def test_save_updates_the_recorded_mtime(self):
        """保存后自己写的那次不能算成外部改动。"""
        doc = config_io.load_document(self.user_path)
        doc.data["每天最多局数"] = self.original["每天最多局数"] + 1

        self._save(doc)

        self.assertFalse(config_io.detect_external_change(doc))

    def test_load_reports_broken_json_as_config_error(self):
        self.user_path.write_text("{ 这不是 JSON", encoding="utf-8")

        with self.assertRaises(ConfigError):
            config_io.load_document(self.user_path)

    def test_load_reports_missing_file_as_config_error(self):
        self.user_path.unlink()

        with self.assertRaises(ConfigError):
            config_io.load_document(self.user_path)

    def test_load_rejects_a_json_document_that_is_not_an_object(self):
        self.user_path.write_text("[1, 2, 3]", encoding="utf-8")

        with self.assertRaises(ConfigError):
            config_io.load_document(self.user_path)


if __name__ == "__main__":
    unittest.main()
