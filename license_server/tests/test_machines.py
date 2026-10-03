# -*- coding: utf-8 -*-
"""3 选 2 机器匹配。

这是整套系统里**算错了不会报错**的地方之一，而且两个方向都危险：

- **判松了**——两台机器撞成一台，客户 A 的卡被客户 B 的机器当成自己的。
  那是「一码多机」的反面，比认不出严重得多。
- **判紧了**——重装系统就算换机，而换机策略是「每次切换扣 1 天」，
  于是真扣客户的钱。

所以下面的用例写的是**真实场景**（重装系统、换硬盘、装模拟器、真换电脑），
不是抽象的「两项相同」——判据存在的理由就是那几个场景，脱开它们看这段代码
只会得出「为什么不直接哈希三项拼起来」这种问题。
"""
from __future__ import annotations

import pytest

from app import db, machines

甲 = {"board": "B1", "disk": "D1", "guid": "G1"}
现在 = "2026-09-04T00:00:00+00:00"


@pytest.fixture
def conn():
    return db.connect(":memory:")


class Test认机器:
    def test_第一次见就新建(self, conn):
        """新客户激活时这里必然走新建，返回的 machine_id 会被写进绑定关系。"""
        mid, 新建 = machines.resolve(conn, 甲, ("AA",), 现在)

        assert 新建 is True
        assert mid

    def test_三项全同是同一台(self, conn):
        """同一台机器反复激活/校验，不能每次都当成新机器——那会每次扣 1 天。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)
        二, 新建 = machines.resolve(conn, 甲, (), 现在)

        assert 二 == 一
        assert 新建 is False

    def test_重装系统_guid变_仍是同一台(self, conn):
        """MachineGuid 是装系统时生成的，重装就变。重装不该算换机。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)

        二, 新建 = machines.resolve(conn, {**甲, "guid": "G9"}, (), 现在)

        assert 二 == 一
        assert 新建 is False

    def test_换硬盘_disk变_仍是同一台(self, conn):
        """换个系统盘不该算换电脑。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)

        二, 新建 = machines.resolve(conn, {**甲, "disk": "D9"}, (), 现在)

        assert 二 == 一
        assert 新建 is False

    def test_装雷电模拟器三项都不变(self, conn):
        """**这条正是不用 MAC 的原因。**

        这个产品的使用者恰恰是会装雷电模拟器的人，而模拟器会装虚拟网卡、
        MAC 列表当场就变；若用 MAC 参与判定，装个模拟器就要扣客户一天。
        三项硬件标识都不受它影响，所以这条断言的其实是「MAC 没混进判据里」。
        """
        一, _ = machines.resolve(conn, 甲, ("AA",), 现在)

        二, 新建 = machines.resolve(conn, 甲, ("AA", "虚拟网卡-BB"), 现在)

        assert 二 == 一
        assert 新建 is False

    def test_真换电脑_三项全变_算另一台(self, conn):
        """这才是该扣 1 天的那一种。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)

        二, 新建 = machines.resolve(conn, {"board": "X", "disk": "Y", "guid": "Z"}, (), 现在)

        assert 二 != 一
        assert 新建 is True


class Test变化的那一项要被更新:
    def test_命中之后把变了的分量写回去(self, conn):
        """不写回的话，**第二次**重装系统就会被误判成换机。

        第一次重装：board+disk 命中 → 认出是同一台。若库里仍存着旧 guid，
        第二次重装时 guid 又变一次，与库里那个旧值仍然对不上——凑不够两项，
        当场判成新机器、扣客户 1 天。而客户什么都没做错。
        """
        一, _ = machines.resolve(conn, 甲, (), 现在)

        machines.resolve(conn, {**甲, "guid": "G9"}, (), 现在)

        行 = conn.execute("SELECT fp_guid FROM machines WHERE machine_id=?", (一,)).fetchone()
        assert 行["fp_guid"] == "G9"

    def test_本次取不到的分量不许把库里的抹成空(self, conn):
        """某一项这次读不出来（WMI 抽风）不代表它没了。

        抹成 NULL 的话，这台机器的可用分量从 3 掉到 2，下次再有一项变化就
        凑不够两项——一次偶发的读取失败会永久削弱这台机器的辨识度。
        """
        一, _ = machines.resolve(conn, 甲, (), 现在)

        machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G1"}, (), 现在)

        行 = conn.execute("SELECT fp_disk FROM machines WHERE machine_id=?", (一,)).fetchone()
        assert 行["fp_disk"] == "D1"


class Test分量不够:
    def test_只有两项时必须两项全同(self, conn):
        """拿到 2 项 → 需 2 项全同。松一格就变成「一项相同即同一台」，
        而那意味着两台碰巧共用一个分量的机器会撞在一起。
        """
        少一项 = {"board": "B1", "disk": None, "guid": "G1"}
        一, _ = machines.resolve(conn, 少一项, (), 现在)

        二, 新建 = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G9"}, (), 现在)

        assert 二 != 一
        assert 新建 is True

    def test_少于两项直接拒绝(self, conn):
        """**不退化成「有一项就算」。**

        一项相同就认的话，所有取不到 board/disk 的机器会因为共用某个默认值
        而全部撞成一台——那时一张卡能被无数台机器共用，而日志上看不出任何异常。
        宁可拒绝激活、让客服手工处理。
        """
        with pytest.raises(machines.FingerprintTooWeak):
            machines.resolve(conn, {"board": "B1", "disk": None, "guid": None}, (), 现在)

    def test_一项都没有也拒绝(self, conn):
        with pytest.raises(machines.FingerprintTooWeak):
            machines.resolve(conn, {"board": None, "disk": None, "guid": None}, (), 现在)


class TestNULL不参与比对:
    def test_两台都缺同一项时不算相同(self, conn):
        """SQL 里 `NULL = NULL` 本来就是 NULL（假），但必须显式写清楚。

        这条错了的后果最大：所有「取不到 disk」的机器会因为「都是 NULL」
        而两两相似度 +1，凑够两项就撞成一台。
        """
        一, _ = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G1"}, (), 现在)

        二, 新建 = machines.resolve(conn, {"board": "B2", "disk": None, "guid": "G2"}, (), 现在)

        assert 二 != 一
        assert 新建 is True

    def test_本次某项为_NULL_时不拿它去凑相同(self, conn):
        """库里有值、本次读不到，那一项应当**不计入**相同数，而不是算相同。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)

        # 只有 board 对得上，disk 本次读不到，guid 变了 → 只有 1 项相同
        二, 新建 = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G9"}, (), 现在)

        assert 二 != 一
        assert 新建 is True


class TestMAC只作展示:
    def test_mac_会被更新但不参与判定(self, conn):
        """客服要靠它辨认设备，所以存；但它变了不影响「是不是同一台」。"""
        一, _ = machines.resolve(conn, 甲, ("AA",), 现在)

        二, _ = machines.resolve(conn, 甲, ("BB", "CC"), 现在)

        assert 二 == 一
        行 = conn.execute("SELECT mac_list FROM machines WHERE machine_id=?", (一,)).fetchone()
        assert "BB" in 行["mac_list"]
        assert "CC" in 行["mac_list"]

    def test_mac_存成_json_而不是_str_of_list(self, conn):
        """`str(["AA"])` 会存成 `['AA']`（单引号），JSON 读不回来。
        后台要把它渲染成列表，存错格式的表现是客服页面上一串带引号的乱码。
        """
        import json

        machines.resolve(conn, 甲, ("AA", "BB"), 现在)

        行 = conn.execute("SELECT mac_list FROM machines").fetchone()
        assert json.loads(行["mac_list"]) == ["AA", "BB"]


class Test时间戳:
    def test_新建时两个时间都记(self, conn):
        mid, _ = machines.resolve(conn, 甲, (), 现在)

        行 = conn.execute("SELECT * FROM machines WHERE machine_id=?", (mid,)).fetchone()
        assert 行["first_seen"] == 现在
        assert 行["last_seen"] == 现在

    def test_再次命中只更新_last_seen(self, conn):
        """`first_seen` 是「这台机器第一次出现」，被覆盖就再也查不回来了。"""
        mid, _ = machines.resolve(conn, 甲, (), 现在)
        后来 = "2026-10-01T00:00:00+00:00"

        machines.resolve(conn, 甲, (), 后来)

        行 = conn.execute("SELECT * FROM machines WHERE machine_id=?", (mid,)).fetchone()
        assert 行["first_seen"] == 现在
        assert 行["last_seen"] == 后来


class Test多台机器共存:
    def test_库里有多台时挑对那一台(self, conn):
        """只有一台时「返回第一行」怎么写都对，多台才验得出匹配条件。"""
        一, _ = machines.resolve(conn, 甲, (), 现在)
        二, _ = machines.resolve(conn, {"board": "B2", "disk": "D2", "guid": "G2"}, (), 现在)
        三, _ = machines.resolve(conn, {"board": "B3", "disk": "D3", "guid": "G3"}, (), 现在)
        assert len({一, 二, 三}) == 3

        # 第二台重装系统
        命中, 新建 = machines.resolve(conn, {"board": "B2", "disk": "D2", "guid": "G9"}, (), 现在)

        assert 命中 == 二
        assert 新建 is False


class Test库里存着NULL而这次读到了真值:
    """**这一组是评审 2026-09-04 找出来的 Critical，补测试钉住。**

    首次激活时某一项读取失败（`fingerprint.py` 明确预期这种情况：PowerShell
    起不来、WMI 抽风），那一项存进库里是 `NULL`。下次它读到了真值，而另外
    两项与库里完全相同——**必须认出是同一台**。

    原实现在这里漏判：`(fp_disk = ? AND ? IS NOT NULL)` 在「库里 NULL、参数
    有值」时求值为 SQL `NULL`（`NULL AND TRUE = NULL`），而 `NULL` 会把整个
    `+` 求和污染成 `NULL`，`WHERE NULL >= 2` 为假，整行被排除——**哪怕另外
    两项真的相同**。

    反方向（库里有值、这次读不到）是安全的，因为 `NULL AND FALSE = FALSE`。
    正是这个不对称让原来那组 `TestNULL不参与比对` 没能发现它：那一组只覆盖了
    「两边都 NULL」和安全的那个方向。

    后果不是「认不出」而已——按「每次切换扣 1 天」的规则，客户什么硬件都没换，
    却因为一次偶发的读取失败被扣了一天。
    """

    def test_库里NULL_这次有值_另两项相同_仍是同一台(self, conn):
        一, _ = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G1"}, (), 现在)

        二, 新建 = machines.resolve(conn, 甲, (), 现在)

        assert 二 == 一
        assert 新建 is False

    def test_认出来之后要把那一项补进库里(self, conn):
        """补上才能让这台机器恢复三项齐全，否则下次再变一项又会凑不够。"""
        一, _ = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G1"}, (), 现在)

        machines.resolve(conn, 甲, (), 现在)

        行 = conn.execute("SELECT fp_disk FROM machines WHERE machine_id=?", (一,)).fetchone()
        assert 行["fp_disk"] == "D1"

    def test_库里两项NULL_这次全读到_只剩一项能比_算新机器(self, conn):
        """修完那个 NULL 传染之后，**不能矫枉过正**成「有一项就认」。

        库里只有 board 一项，这次三项都读到——真实相同的只有 board 那一项，
        凑不够两项，仍然该算新机器。
        """
        一, _ = machines.resolve(conn, {"board": "B1", "disk": None, "guid": "G1"}, (), 现在)
        # 换一台：board 相同（碰巧同型号主板），guid 不同，库里 disk 是 NULL
        二, 新建 = machines.resolve(conn, {"board": "B1", "disk": "D9", "guid": "G9"}, (), 现在)

        assert 二 != 一
        assert 新建 is True


class Test多台同时命中:
    """库里已有脏数据、一份指纹同时命中两台时的行为。

    这不是假想：`machines` 表没有唯一约束（也不该有——匹配是模糊的），而
    「一台三项齐全 + 一台只差一项」这种状态，靠先后两次不同的读取失败就能
    自然形成。

    **必须给出确定的那一台**。没有 `ORDER BY` 时 SQLite 返回哪一行是不保证的，
    于是同一台机器可能这次认到 A、下次认到 B，来回横跳——而每次横跳都会被
    上层当成换机、扣客户一天。稳定比「挑得对」更要紧：挑最早出现的那台是
    任意的，但它稳定。
    """

    @staticmethod
    def _造脏数据(conn):
        """直接插两台会同时命中的机器，绕过 `resolve` 的去重。"""
        # **刻意按「晚的先插」**：不这样的话 rowid 顺序恰好与 first_seen 同序，
        # 去掉 `ORDER BY` 也照样返回「早」，这条测试就是假绿的（实测过——
        # 变异掉 ORDER BY 时它纹丝不动）。要验排序，就得让两种顺序不一致。
        for mid, guid, 何时 in (
            ("晚", "G2", "2026-06-01T00:00:00+00:00"),
            ("早", "G1", "2026-01-01T00:00:00+00:00"),
        ):
            conn.execute(
                "INSERT INTO machines(machine_id,fp_board,fp_disk,fp_guid,"
                "mac_list,first_seen,last_seen) VALUES(?,?,?,?,'[]',?,?)",
                (mid, "B1", "D1", guid, 何时, 何时),
            )
        conn.commit()

    def test_取_first_seen_最早的那一台(self, conn):
        """两台都靠 board+disk 命中；结果必须是确定的那一台，不能看运气。"""
        self._造脏数据(conn)

        for _ in range(5):   # 多跑几次，靠运气的实现会露出来
            assert machines._查同一台(conn, 甲) == "早"

    def test_多台命中时要告警_而不是闷声挑一个(self, conn, caplog):
        """不说出来的话，这种脏数据永远没人发现——而这一判定直接决定
        要不要按换机扣客户的钱。不报错是有意的（报错会让客户激活不了），
        但不能连声都不吭。
        """
        import logging

        self._造脏数据(conn)

        with caplog.at_level(logging.WARNING, logger=machines.__name__):
            machines._查同一台(conn, 甲)

        assert any("脏数据" in r.getMessage() for r in caplog.records), (
            f"多台命中却没告警：{[r.getMessage() for r in caplog.records]}"
        )

    def test_只命中一台时不告警(self, conn):
        """告警要留给真异常。每次命中都喊一声，等于没喊。"""
        import logging

        machines.resolve(conn, 甲, (), 现在)
        记录 = []
        h = logging.Handler(); h.emit = 记录.append
        lg = logging.getLogger(machines.__name__); lg.addHandler(h)
        try:
            machines._查同一台(conn, 甲)
        finally:
            lg.removeHandler(h)

        assert 记录 == []
