# -*- coding: utf-8 -*-
"""部署文件。**这些文件没有任何别的东西会验它们。**

Dockerfile 里写错一个字，症状是「容器起不来」——而那要等到部署那天、在一台
只有 SSH 的机器上才发现。这里几条断言换来的是：改坏了当场红。

真正值得钉的只有那些「写错了不会当场报错、或者报的错指不到原因」的地方：

- **`--factory`**：`app.main` 里没有模块层的 `app` 对象（那是有意的，import 它
  就会连库、读私钥，有一条测试钉着）。写成 `app.main:app` 会
  `AttributeError: module 'app.main' has no attribute 'app'` ——**而计划文档里
  原样写的就是那一版**，照抄必踩（2026-09-04 评审指出）。
- **`license_protocol` 要一起拷进镜像**：漏了的话容器 import 就崩，但更坏的
  情形是有人「顺手」改成从 pip 装一个同名包——那时序列化差一个字节，签名永远
  验不过，而两边打印出来的数据肉眼一模一样。
- **私钥必须来自环境变量且带 `:?`**：写死在 compose 里等于进了版本库；不带 `:?`
  则是「没设也照样起来」，而那时服务照常回 200、每个客户都验不过、日志一切正常。
"""
from __future__ import annotations

import unittest
from pathlib import Path

根 = Path(__file__).resolve().parents[1]


def _读(名: str) -> str:
    return (根 / 名).read_text(encoding="utf-8")


class DockerfileTests(unittest.TestCase):
    def setUp(self):
        self.文本 = _读("Dockerfile")

    def test_用工厂模式起服务(self):
        self.assertIn("--factory", self.文本)
        self.assertIn("app.main:create_app", self.文本)

    def test_不许指向模块层的_app(self):
        """指向模块层的 `app` 会 AttributeError——而计划原文写的就是那一版。

        **只看 CMD 那一行**，不扫整个文件：注释里写出那个错误写法是正当的文档
        （下一个人才知道为什么非要 `--factory`），扫全文会把这条正确的注释判成
        违规。同一个坑刚在 `test_pause_reasons` 上踩过——那条扫描刻意连注释一起
        算，而这条不该。
        """
        命令 = [行 for 行 in self.文本.splitlines() if 行.startswith("CMD")]

        self.assertEqual(len(命令), 1, "CMD 不止一行？")
        self.assertNotIn("app.main:app", 命令[0])

    def test_信任_Caddy_转发来的真实客户端_IP(self):
        """服务前面套着 Caddy，`request.client.host` 永远是 Caddy 容器的内网地址。

        uvicorn 默认只信任 127.0.0.1 发来的 `X-Forwarded-For`，而 Caddy 在另一个
        容器里（172.x），于是库里每一条 `ip`／`last_ip` 都是同一个内网地址——
        统计「多少 IP 在用」时全部算成一个人，排查共享卡时也毫无线索
        （2026-10-03 写统计脚本时发现）。信任全部来源是安全的：8000 端口不对外，
        能连到它的只有 Caddy。
        """
        命令 = [行 for 行 in self.文本.splitlines() if 行.startswith("CMD")][0]

        self.assertIn("--proxy-headers", 命令)
        self.assertIn('"--forwarded-allow-ips", "*"', 命令)

    def test_把_IP_地区库拷进镜像(self):
        """`app.region.默认库` 是 `/srv/ipdb/ip2region_v4.xdb`。漏拷的话统计照样出、
        只是永远印「没有找到 IP 地区库」——不报错，最容易漏看。"""
        self.assertIn("COPY license_server/ipdb /srv/ipdb", self.文本)
        self.assertIn("py-ip2region==", _读("requirements.txt"))

    def test_把共享协议拷进镜像(self):
        self.assertIn("COPY license_protocol", self.文本)

    def test_装的是钉死版本的那份依赖(self):
        """不钉版本的话，开发机与容器拿到不同的组合——而「本地全绿、线上起不来」
        查起来毫无头绪（实测撞过一次：fastapi 0.94 配 httpx 0.28）。"""
        self.assertIn("requirements.txt", self.文本)
        self.assertIn("==", _读("requirements.txt"))


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.文本 = _读("docker-compose.yml")

    def test_私钥来自环境变量(self):
        self.assertIn("${LICENSE_PRIVATE_KEY", self.文本)

    def test_没设私钥就起不来(self):
        """`:?` 那个写法让 compose 当场拒绝。起来了却签不出有效签名的话，
        服务照常回 200 而每个客户都验不过，日志一切正常。"""
        self.assertIn("${LICENSE_PRIVATE_KEY:?", self.文本)

    def test_域名传进了_Caddy_容器(self):
        """`Caddyfile` 写的是 `{$LICENSE_DOMAIN}`，读的是 **caddy 容器自己**的环境变量。

        `.env` 里的变量只会被代入 compose 文件本身，**不会自动进容器**——caddy
        服务不显式列出来的话，它拿到的站点地址是空串，不会去申请证书，客户那边
        就是「联不上」（2026-10-03 写部署文档时发现，此前从未真部署过）。
        同样要带 `:?`：没设就当场拒绝，而不是起一个没有证书的 Caddy。
        """
        caddy段 = self.文本.split("caddy:", 1)[1]

        self.assertIn("LICENSE_DOMAIN: ${LICENSE_DOMAIN:?", caddy段)

    def test_HTTPS_端口可以用_env_改(self):
        """服务器的 443 常被别的程序占着（实机 2026-10-04：xray 代理），Caddy 起不来、
        报 `address already in use`。端口由 `.env` 的 LICENSE_HTTPS_PORT 决定，默认 443。
        80 不改：Caddy 申请证书走 HTTP-01，要的就是 80。"""
        self.assertIn('"${LICENSE_HTTPS_PORT:-443}:443"', self.文本)
        self.assertIn('"80:80"', self.文本)

    def test_库文件挂在卷上(self):
        """不挂的话，`docker compose up --build` 一次就把全部卡密记录清了。"""
        self.assertIn("/data", self.文本)
        self.assertIn("LICENSE_DB", self.文本)

    def test_心跳与宽限由服务端下发(self):
        """编译进 exe 的话，上线后想调就得重新打包发新版，
        而这两个数正是最可能要调的（spec 2.3）。"""
        self.assertIn("LICENSE_HEARTBEAT_MIN", self.文本)
        self.assertIn("LICENSE_GRACE_HOURS", self.文本)

    def test_挂掉会自己起来(self):
        self.assertIn("restart: unless-stopped", self.文本)

    def test_构建上下文是仓库根(self):
        """`license_protocol` 在服务端目录外面，上下文设成 `.` 就拷不到它。"""
        self.assertIn("context: ..", self.文本)


class CaddyTests(unittest.TestCase):
    def test_转给应用容器(self):
        self.assertIn("reverse_proxy app:8000", _读("Caddyfile"))
        # 更新包下载目录：只读挂进 caddy，Caddyfile 里用 file_server 提供（不开目录列表）
        self.assertIn("./downloads:/srv/download:ro", _读("docker-compose.yml"))
        self.assertIn("file_server", _读("Caddyfile"))
        self.assertNotIn("browse", _读("Caddyfile"))

    def test_域名从环境变量来(self):
        """写死域名的话，这个文件就成了「只能给一个人用」的。"""
        self.assertIn("{$LICENSE_DOMAIN}", _读("Caddyfile"))


class READMETests(unittest.TestCase):
    """README 是这套东西唯一的操作说明，漏一步就是部署那天卡住。"""

    def setUp(self):
        self.文本 = _读("README.md")

    def test_四步都写了(self):
        for 关键 in ("gen_keys", "LICENSE_PRIVATE_KEY", "docker compose up", "PUBLIC_KEY_B64"):
            with self.subTest(关键=关键):
                self.assertIn(关键, self.文本)

    def test_点名发行前必须换掉的两处(self):
        """漏掉任何一处，客户看到的提示都会把排查引向他自己的网络。"""
        self.assertIn("PUBLIC_KEY_B64", self.文本)
        self.assertIn("SERVER_URL", self.文本)

    def test_写明必须带_clean_重新打包(self):
        """改的全是常量，而 PyInstaller 会缓存分析结果——实测栽过一次。"""
        self.assertIn("--clean", self.文本)

    def test_写明备份就是拷那个文件(self):
        """不说的话，出事那天没人知道要备份什么——而那时已经晚了。"""
        self.assertIn("data/license.db", self.文本)
        self.assertIn("备份", self.文本)

    def test_写明私钥不能进版本库(self):
        self.assertIn("私钥", self.文本)
        self.assertIn("版本库", self.文本)


if __name__ == "__main__":
    unittest.main()
