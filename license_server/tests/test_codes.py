# -*- coding: utf-8 -*-
"""卡密格式与校验位。

校验位的用处是让**客户端在发请求之前**就挡掉输错的码。没有它，服务器会被
一堆无效请求打，客服也要处理一堆「我输了没反应」——而那些其实是少打了一位。

字符集去掉了 0/O、1/I/L：卡密要靠人从旺旺消息里抄进输入框，这几个字符在
多数字体下分不清。
"""
from __future__ import annotations

import math
import pathlib
import random

from app import codes


def test_格式是四段():
    """格式是给人看的：客服核对卡密、使用者从旺旺消息里抄，靠的都是这个
    一眼能认的四段模样，不是拿去解析的结构化数据。
    """
    code = codes.make_code(random.Random(0))
    assert code.startswith("XLZS-")
    assert len(code.split("-")) == 4


def test_不含易混字符():
    """只查随机生成的那一段——固定前缀「XLZS」本身含 L，它是品牌字面量、
    不是抄错风险（使用者已经知道它写的是「XLZS」，不存在认错这个字的问题）。
    """
    for seed in range(200):
        code = codes.make_code(random.Random(seed))
        body = code.split("-", 1)[1]
        for ch in body:
            assert ch not in "0O1IL"


def test_自己生成的码校验位过得了():
    """`make_code` 与 `check_digit_ok` 必须用同一套算法——这条测不出「校验位
    算对了没有」，测的是两边没有各自实现一遍、写岔了互不认账。
    """
    for seed in range(200):
        assert codes.check_digit_ok(codes.make_code(random.Random(seed)))


def test_改一个字符校验位就过不了():
    """这才是校验位存在的意义——不是「能算出来」，是「错了能发现」。

    只改了倒数第二位（权重 11）不是因为只有这一位要紧：`_校验位` 的权重
    1~11 全部与模数 31 互质（互质是它数学上成立的原因，见
    `test_字符集长度与全部权重互质`），改哪一位都同样能被查出来，这里挑
    倒数第二位只是抽样，不是这条测试的能力边界。
    """
    code = codes.make_code(random.Random(1))
    坏的 = code[:-2] + ("A" if code[-2] != "A" else "B") + code[-1]
    assert not codes.check_digit_ok(坏的)


def test_乱七八糟的输入不抛异常():
    """输入框里什么都可能被粘进来。"""
    for 垃圾 in ("", "XLZS", "中文", "XLZS-----", None):
        assert codes.check_digit_ok(垃圾) is False


def test_一万个码不重复():
    """撞主键会让 `gen_cards` 走进重试分支（`except sqlite3.IntegrityError:
    continue`），而那个分支只吞这一种错误——如果撞车是常态而非罕见路径，
    批量生成就会在「安静重试」与「真的卡死」之间变得难以分辨。一万个不
    重复，说明重试分支平时几乎用不上，撞车是异常而不是常态。
    """
    rng = random.Random(7)
    assert len({codes.make_code(rng) for _ in range(10000)}) == 10000


def test_字符集长度与全部权重互质():
    """校验位「单字符替换 100% 检出、任意两位互换 100% 检出」这两条结论，
    全靠 `len(字符集)` 是质数、因而与权重 1~11 全部互质。日后有人为了
    「多几个字符、卡密短一点」去改字符集时，这条要当场变红——不然校验位
    会在无人察觉的情况下从「零漏检」退化成「漏检 3%+」（凑到 32 个字符，
    也就是 2 的幂，偶数权重那几位立刻开始漏检，最大公约数从 1 变成 2）。
    """
    n = len(codes.字符集)
    for weight in range(1, 12):
        assert math.gcd(n, weight) == 1


class Test发卡时就挡住非法天数:
    """一张 0 天的卡是**数据错误**，不是一种业务状态。

    服务端 `licensing.first_activation` 对非正天数直接抛——那是对的（宁可当场
    报错，也不要静静地算出一个看不出异常的到期日）。但只挡在那一端来不及：
    `--days 0` 的手滑会造出一整批看着正常的卡，等到客户激活时报服务器错误，
    卡已经在别人手里了。所以生成这一端也要挡。
    """

    def _跑(self, tmp_path, *参数):
        import subprocess
        import sys

        return subprocess.run(
            [sys.executable, "-m", "tools.gen_cards",
             "--db", str(tmp_path / "t.db"), "--tier", "月卡",
             "--batch", "b", "--out", str(tmp_path / "o.csv"), *参数],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(pathlib.Path(__file__).resolve().parents[1]),
        )

    def test_零天当场拒绝(self, tmp_path):
        r = self._跑(tmp_path, "--days", "0", "--count", "3")
        assert r.returncode != 0
        assert "--days" in r.stderr

    def test_负数天数当场拒绝(self, tmp_path):
        r = self._跑(tmp_path, "--days", "-5", "--count", "3")
        assert r.returncode != 0

    def test_零张也拒绝(self, tmp_path):
        """0 张不会造出坏卡，但它一定是手滑——安静地生成 0 张、写一个空 CSV，
        人会以为卡已经在那儿了。"""
        r = self._跑(tmp_path, "--days", "30", "--count", "0")
        assert r.returncode != 0

    def test_正常参数照样跑得通(self, tmp_path):
        """挡错的同时不能把对的也挡掉——这条是上面三条的对照组。"""
        r = self._跑(tmp_path, "--days", "30", "--count", "2")
        assert r.returncode == 0, r.stderr
