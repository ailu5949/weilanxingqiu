# 授权服务

卡密的签发、激活、校验。一台最小的云服务器就够——数据是一个 SQLite 文件。

## 四步装好

### 1. 生成密钥对（只做一次）

```
python tools/gen_keys.py
```

它印两行：**私钥**放服务器环境变量，**公钥**贴进客户端。

> **私钥绝不进版本库、绝不发给任何人。** 它泄露等于整套授权失效——拿到它的人
> 可以自己签发任意到期日的授权，而客户端验签会照单全收。

### 2. 填环境变量

在 `license_server/` 下建一个 `.env`（**已在 `.gitignore` 里**）：

```
LICENSE_PRIVATE_KEY=上一步印出来的私钥
LICENSE_DOMAIN=license.你的域名.com
```

域名要先解析到这台服务器——Caddy 会自动申请 HTTPS 证书，解析没生效时申请会失败。

### 3. 起服务

```
docker compose up -d --build
```

验一下活着：

```
curl -s -X POST https://license.你的域名.com/api/activate \
  -H 'Content-Type: application/json' \
  -d '{"protocol":1,"code":"XLZS-AAAA-AAAA-AAAB","fp":{"board":"a","disk":"b","guid":"c"},"mac_list":[],"app_version":"t"}'
```

预期 `{"ok":false,"error":"invalid_code", ...}`。**这个回答比 200 更有信息量**：
它同时说明服务活着、路由通、而且校验位算法两边一致。

### 4. 把公钥贴进客户端，重新打包

改两处，**两处都必须改**（打包版启动时会自查，还留着占位值就当场拒绝启动）：

| 文件 | 改什么 |
|---|---|
| `wechat_helper/license/verify.py` | `PUBLIC_KEY_B64` ← 第 1 步的公钥 |
| `wechat_helper/license/gate.py` | `SERVER_URL` ← `https://license.你的域名.com` |

然后：

```
python -m PyInstaller 打包/助手.spec --noconfirm --clean
```

**必须带 `--clean`。** PyInstaller 会缓存分析结果，改了源码里的常量不 clean 会
打出旧的那份——而表现是「源码是对的、包里是旧的」，这次改的恰恰全是常量。
（2026-08-24 实测栽过一次：改回真日期重打，打出来的包仍然是过期的。）

## 发卡

```
docker compose exec app python -m tools.gen_cards --db /data/license.db --tier 月卡 --days 30 --count 50 --batch 2026-09 --out /data/月卡.csv
```

**必须 `python -m tools.gen_cards`，不能 `python tools/gen_cards.py`**：后者把
`tools/` 当成脚本目录，`from app import …` 找不到包，直接 `ModuleNotFoundError`。
**`--db` 必须指向容器里那份 `/data/license.db`**：不写的话默认是当前目录下一个新建
的空库，卡发出去了服务却不认识，客户激活报「卡密不存在」。导出的 CSV 落在宿主机
`license_server/data/` 下。

CSV 是 `utf-8-sig`，Excel 直接双击不乱码。**`--days` 必须是正整数**——0 天的卡
一激活就报服务器错误，而那时卡已经在买家手里了，所以这一步就挡住。

档位与天数的对应由你定，程序不认死：`tier` 只是显示给客户看的名字，`days` 才是
真正算到期日的那个数。

## 统计

```
docker compose exec app python -m tools.stats --db /data/license.db
```

按档位印发出／激活／有效中／到期／最近 24 小时与 7 天活跃／不同 IP 数，外加试用转正
（按机器算）、同一 IP 绑过多张卡、每天新激活，以及**按地区**（国内按省、国外按国家）。
地区用离线库 `ipdb/ip2region_v4.xdb` 在本机查，随镜像走；库不在时统计照出、只是不显示地区。**试用就是一档卡，档位名用「试用」**，
统计靠这个名字认。只读，`--db` 写错会直接报错而不是建一个空库。

## 备份

**备份就是拷贝 `data/license.db`。** 没有别的状态。

```
docker compose stop app && cp data/license.db 备份/license-$(date +%F).db && docker compose start app
```

停一下再拷是为了避开 WAL 写到一半——不停也基本没事（WAL 本来就为此设计），
但一年拷十几次，稳妥点不亏。

## 数据里有什么

四张表：`licenses`（发出去的卡）、`machines`（见过的机器指纹哈希）、
`activations`（哪张卡绑在哪台机器上、到期日）、`bind_history`（每次绑定/换机的
流水，对账用）。

存的是硬件标识的**哈希**，不是原值；MAC 与 IP 明文存，只用于人工排查。
发行说明里必须如实告知客户这一点（《个人信息保护法》的告知义务）。

## 常见问题

**客户说「服务器返回的授权签名不对」** —— 公钥没贴对，或者贴完没 `--clean` 重新
打包。这句话听着像网络被劫持，但九成是这个。

**客户说「联不上」** —— 先 `curl` 上面那条。域名解析、证书、防火墙三样都查一遍。

**同一台机器反复被判成新机器** —— 看 `machines` 表是不是有多行指纹相近的记录，
服务端日志里会有「同一份指纹同时命中 N 台机器」的告警。
