# Windows 微信小游戏合作副本辅助工具实施计划

## 背景说明

本项目源于对 Windows 版微信小游戏《永远的蔚蓝星球》合作副本重复操作的自动化需求。目标是在不注入微信进程、不修改游戏文件、不读取游戏内存、不操作网络协议的前提下，通过识别当前可见画面并发送外部鼠标输入，减少重复的匹配、组队和战斗操作。账号是否允许使用此类辅助工具以及由此产生的封禁风险，由使用者自行确认。

已经确认的完整业务流程是：从主城点击“合作模式”，进入合作模式待机页点击“开始挑战”，进入组队大厅后打开“邀请”，依次点击“发布招募”和“一键邀请”，等待任意玩家加入，确认右侧出现玩家卡片和“请离”按钮后点击“挑战”，进入战斗；战斗中根据银币、费用、格子和英雄状态执行召唤、同英雄同星级合成、强化选择和 Boss 宝箱处理；胜利后只点击“返回”，回到组队大厅开始下一轮。失败走同一条路（也只点“返回”、也接着打下一局）——原定的“失败默认暂停，不自动消耗下一张挑战票”已于 07-29 作废，实测证明票在开局时就已扣除，胜负都一样。

战斗规则已经明确：开局 7 个候选格子，每成功召唤 5 次随机解锁 1 个新格子，最多 12 格；程序必须逐格判断 `locked`、`empty` 和 `occupied`，不能假设第 8～12 格固定位置。1、2、3 星的同英雄同星级可以合成，4 星不可继续合成；合成后占用格子减少 1，但已解锁格子总数不减少。存在可合成组合时优先合成；召唤费用高于强化费用且强化可支付时必须强化；英雄少于 5 个、有空闲已解锁格且召唤可支付时优先召唤；资源不足或格子占满时等待、合成或强化，不重复点击。

强化弹窗从左到右随机出现三张卡片，卡片位置不是技能身份。技能选择由可维护的 [技能/技能选择优先级.txt](../../技能/技能选择优先级.txt) 控制，条目格式为 `技能名称_英雄名称`，数字越小优先级越高。当前配置包含千刃横飞_暴风、风如刀刃_暴风、风刃系列、雪姬、哪吒和安妮相关的 25 个技能条目。每局三张卡片都没有配置技能时允许自动刷新一次；刷新后仍没有匹配项则选择左侧第一张。后续调整技能策略只修改 TXT，不修改 Python 代码。

素材方面，之前提供的手机比例图 1～图 9只用于理解流程，不能用于 Windows 坐标和最终模板。当前项目保存了 Windows 固定窗口截图，窗口标题为“永远的蔚蓝星球”，客户区约为 `598×1062`，窗口可拖动但一般不改变大小，也没有其他遮挡物。红点只代表待领取合作券，第一版不识别、不点击，也不作为状态判断条件。完整棋盘截图用于确认 12 格布局和状态变化；单格英雄图用于识别英雄类型、星级和朝向，文件名采用 `英雄名_星级_朝向.png`，不同截图尺寸和外部边距可以由程序统一归一化。

运行控制约定为程序启动后常驻但不自动点击，`F8` 启动/暂停，`F9` 停止并退出。最初尝试使用 F12，但 Windows 通常保留 F12 给调试器，无法稳定注册，因此不再把 F12 作为默认热键。截图正常情况下只保存在内存，异常、超时或调试模式才写入可配置缓存目录。未知页面、低置信度、窗口失焦、资源无法确认或状态超时必须自动暂停。

技术取舍已经确定：Pillow 用于 Windows 客户区截图、裁剪、尺寸归一化和缓存；之前的 Pillow 区域评分器只用于验证接口。正式识别应使用 OpenCV 进行模板匹配、多模板、灰度/边缘/颜色区域和多帧差分，OCR 独立用于中文技能名称、银币、费用和票券数字。当前已完成基础工程、技能和战斗纯逻辑、素材索引、窗口定位、内存截图、F8/F9 常驻控制、基础页面签名加载和测试；真实 OpenCV 页面识别、OCR、组队动作链、12 格动态识别、拖动合成、强化卡片识别、宝箱/胜利回环仍按本计划继续实施。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Windows 版微信固定尺寸小游戏窗口中，通过屏幕截图识别和外部鼠标输入，安全地完成合作副本匹配、组队、战斗操作、奖励处理和胜利后回到组队大厅的循环。

**Architecture:** 程序采用分层结构：Windows 窗口层负责定位、截图、热键和鼠标输入；视觉层负责 OpenCV 模板/区域/OCR 识别；状态机负责识别当前流程阶段；策略层负责组队、召唤、合成、强化和结算决策；配置与素材层负责可维护的技能优先级、按钮区域和英雄模板。所有动作必须经过状态确认和安全门控，未知画面默认暂停。

**Tech Stack:** Python 3.13；Windows 11；Win32 `ctypes`；Pillow 用于截图读取、裁剪和内存图像处理；OpenCV 用于模板匹配、局部差分和英雄/卡片识别；Tesseract 或 Windows OCR 用于中文技能名称、银币和费用数字识别；`unittest` 或 `pytest` 用于自动化测试。

## Global Constraints

- 所有代码、配置、日志和文档使用中文 UTF-8。
- 当前操作系统是 Windows 11，命令行使用 PowerShell；Git Bash 运行 Python 也必须兼容。
- 游戏窗口标题包含“永远的蔚蓝星球”，客户区固定约 `598×1062`，窗口位置可能改变。
- 手机比例图只用于理解流程；最终坐标和模板必须使用 Windows 固定窗口截图。
- 红点代表待领取合作券，第一版不识别、不点击、不作为状态条件。
- 不注入微信进程、不修改游戏文件、不读取游戏内存、不操作网络协议。
- 截图默认只保存在内存中；仅在异常或调试开关开启时写入可配置缓存目录。
- F12 不作为默认热键，因为 Windows 通常保留 F12 给调试器；默认使用 F8 启动/暂停、F9 停止并退出。
- 任何未知页面、低置信度识别、窗口失焦、资源数字无法确认或状态超时都必须暂停。
- 胜利结算只点击“返回”，不点击“双倍奖励”；失败结算同样只点击“返回”并继续下一局（票在开局时已扣，停下来保不住任何东西），且**绝不**在失败页领双倍奖励。

---

## 需求与验收标准

### 1. 常驻与控制

- 启动命令 `python -m wechat_helper` 后进程常驻，不自动点击。
- `F8` 在停止/暂停与运行之间切换。
- `F9` 立即停止并退出，清空待执行动作。
- 找不到“永远的蔚蓝星球”窗口时记录日志并暂停。
- 窗口移动后重新获取客户区左上角，点击仍使用客户区相对坐标。
- 运行状态至少包含 `STOPPED`、`RUNNING`、`PAUSED`、`UNKNOWN`。

### 2. 完整业务流程

```text
HOME（首页，误操作兜底）
  → 点击底部导航“领地”
MAIN_CITY
  → 点击“合作模式”
COOP_IDLE
  → 点击“开始挑战”
TEAM_LOBBY_EMPTY
  → 点击“邀请”
INVITE_DIALOG
  → 点击“发布招募”一次
  → 点击“一键邀请”一次
TEAM_LOBBY_WAITING
  → 检测右侧队友卡片和“请离”按钮
TEAM_READY
  → 点击“挑战”
BATTLE
  → 召唤/合成/强化/处理宝箱
VICTORY_RESULT
  → 点击“返回”
TEAM_LOBBY_EMPTY
```

每局必须重置 `recruit_published`、`bulk_invited`、`summon_count`、`slot_unlocked`、`upgrade_refresh_used` 和英雄棋盘快照。

**首页兜底恢复**：关闭任何子页面都会回到首页（`HOME`），因此误操作后流程不会
卡死——识别到首页即点击底部导航「领地」回到 `MAIN_CITY` 继续。注意底部导航
第 4 格在首页显示「领地」、在领地页显示「返回」（点它会退回首页），因此
`领地按钮` 只在确认处于 `HOME` 时才点。首页只是中转，本局会话变量要等真正
回到 `MAIN_CITY` 才重置。

### 3. 组队规则

**组队路线是单选参数** `team_mode`（`config/runtime.json`，枚举
`wechat_helper.config.TeamMode`）。下述规则描述的是当前唯一实现的路线
`captain_recruit`——自己当队长去拉野区队友。将来若支持别的路线（加入他人
队伍、固定好友队等），在 `TeamMode` 新增取值并在
`TeamWorkflowEngine._decide` 中加分支即可；未实现的取值不会通过配置校验，
不存在「配了别的模式却悄悄跑成本路线」的情况。

- 不按昵称筛选队友，任何加入的玩家都接受。
- 进入邀请列表后，同一局最多点击一次“发布招募”和一次“一键邀请”。
- “＋邀请”消失、右侧出现玩家卡片且“请离”按钮出现时，认定队友加入。
- 只有确认队友加入、挑战按钮可用、挑战票券数量大于零时才能点击挑战。

### 4. 战斗规则

- 只扫描左侧自己的 12 个英雄格子，不扫描右侧队友和中上方战斗区域。
- 初始解锁 7 格；每成功召唤 5 次随机解锁一个新格子；最多 12 格。
- 解锁位置随机，不能按“第 8 格/第 9 格”的固定位置判断。
- 每个格子状态是 `locked`、`empty` 或 `occupied`。
- 同英雄同星级可合成；1、2、3 星可合成；4 星不可继续合成。
- 合成后占用格子减少一个，但已解锁格子总数不减少。
- 有可合成组合时优先合成。
- 召唤费用大于强化费用且强化可支付时，必须优先强化。
- 英雄少于 5 个、有空闲已解锁格且召唤可支付时，优先召唤。
- 已占满已解锁格子时禁止召唤，只允许合成或强化。
- 资源不足时等待击杀怪物获得银币，不重复点击按钮。

### 5. 强化技能选择

技能配置文件是 [技能/技能选择优先级.txt](../../技能/技能选择优先级.txt)，每行格式为：

```text
01 千刃横飞_暴风
```

当前优先级从高到低：

```text
01 千刃横飞_暴风
02 风如刀刃_暴风
03 风刃摧城_暴风
04 风刃啸空_暴风
05 飞沙拽石_暴风
06 剧毒旋风_暴风
07 风起云涌_暴风
08 呼啸而至_暴风
09 风驰电掣_暴风
10 冰雪凤鸣_雪姬
11 装甲巨熊_安妮
12 冰核巨化_雪姬
13 冰球爆炸_雪姬
14 冰川延滞_雪姬
15 乾坤分化_哪吒
16 二度分化_哪吒
17 乾坤万身_哪吒
18 万化分身_哪吒
19 冰火交锋_哪吒
20 混天绫_哪吒
21 三昧真火_哪吒
22 真火焚烬_哪吒
23 大力熊掌_安妮
24 熊熊烈火_安妮
25 巨躯增幅_安妮
```

选择规则：

1. 对左、中、右三张卡片识别技能名称和英雄名称。
2. 选择配置中优先级数字最小的卡片，与卡片所在位置无关。
3. 三张卡片都不在配置时，如果本局未刷新则点击一次刷新。
4. 刷新后重新识别；仍没有配置技能时选择左侧第一张。
5. 每局 `upgrade_refresh_used` 只能从 `false` 变为 `true` 一次。

### 6. 宝箱与结算

- Boss 宝箱**会自动拾取并自动开始滚动**，程序不需要点击宝箱本身。
- 滚动 2~3 秒后自行停止，此时点击宝箱区域外的空白处即可关闭
  （游戏自身的提示就是「点击空白处关闭」）。
- **不需要多帧差分判断滚动是否停止**：滚动期间点击无害，只是关不掉，
  因此隔约 2 秒尝试点一次、没关掉再等一轮重试即可。这比多帧差分实现简单，
  也少一处可能误判的识别。
- 胜利页识别“战斗胜利”和“返回”，只点击“返回”。
- 失败页默认暂停并保存异常截图。

---

## 技术决策

### Pillow 与 OpenCV 的职责

之前先做 Pillow 版本，是因为当前环境已有 Pillow，而没有 OpenCV；这样可以先验证窗口截图、区域坐标、内存处理和状态框架，不需要等待依赖安装。它适合：

- `ImageGrab` 截取窗口客户区；
- 图片裁剪、尺寸归一化和缓存；
- 简单的同尺寸区域差异评分；
- 调试截图保存。

正式识别不应只依赖 Pillow 的逐像素差异，因为游戏动画、数字变化、特效、轻微压缩和位置偏差会导致误判。正式方案使用 OpenCV：

- `cv2.matchTemplate` 做按钮、标题和卡片模板匹配；
- 灰度、边缘和颜色掩码降低背景变化影响；
- 多模板和置信度阈值处理左/中/右卡片差异；
- ROI 多帧差分判断宝箱滚动是否结束；
- 英雄格子内使用模板匹配识别类型、星级和朝向；
- OCR 只应用于技能标题、银币、费用和票券数字。

因此最终依赖文件应包含：

```text
Pillow
opencv-python
numpy
```

OCR 方案先抽象为 `TextRecognizer` 接口；运行环境确定后接入 Windows OCR 或 Tesseract，不能把 OCR 实现散落在状态机中。

### 截图和缓存

默认每帧只保存在内存中：

```text
窗口客户区截图
→ ROI 裁剪
→ OpenCV/Pillow 分析
→ 释放当前帧
```

只有以下情况写入缓存：

- 识别失败；
- 状态超时；
- 未知弹窗；
- 用户开启调试模式；
- 用户按调试截图热键。

配置接口：

```python
@dataclass(frozen=True)
class CaptureConfig:
    interval_ms: int = 150
    save_frames: bool = False
    save_error_frames: bool = True
    cache_dir: Path = Path("cache")
    max_error_frames: int = 100
```

缓存目录可配置为相对路径或绝对路径，例如 `D:/game-helper/cache`；超过数量后按时间删除最旧异常截图，不删除用户素材。

---

## 代码结构与接口

### Windows 层

**文件：** `wechat_helper/window.py`

```python
def find_window_by_title(title: str) -> int | None: ...
def get_client_bounds(hwnd: int) -> ClientBounds: ...
def capture_client(hwnd: int) -> Image.Image: ...
def click_client_point(hwnd: int, x: int, y: int) -> None: ...
```

使用 `ctypes.windll.user32.EnumWindows`、`GetClientRect`、`ClientToScreen`、`SetCursorPos` 和鼠标按下/释放事件。点击函数只能接受已经通过 `ActionGate` 校验的客户区坐标。

### 视觉层

**文件：** `wechat_helper/recognizer.py`、`wechat_helper/vision.py`

```python
@dataclass(frozen=True)
class Region:
    x: float
    y: float
    width: float
    height: float

    def to_pixels(self, image_width: int, image_height: int) -> tuple[int, int, int, int]: ...

@dataclass(frozen=True)
class Detection:
    name: str
    score: float
    box: tuple[int, int, int, int]

class PageRecognizer:
    def detect(self, frame: Image.Image) -> tuple[str, float]: ...
```

正式 `PageRecognizer` 通过 JSON/YAML 配置加载每个页面的多个锚点。页面必须至少命中两个独立锚点才可进入动作状态。

### 状态层

**文件：** `wechat_helper/runtime.py`、`wechat_helper/workflow.py`

```python
class RuntimeState(Enum):
    STOPPED = "stopped"
    RUNNING = "running"
    PAUSED = "paused"
    UNKNOWN = "unknown"

class WorkflowEngine:
    def tick(self, frame: Image.Image) -> WorkflowResult: ...

@dataclass(frozen=True)
class WorkflowResult:
    state: str
    action: str | None
    confidence: float
    reason: str
```

`WorkflowEngine.tick` 只产生动作意图，不直接移动鼠标；`ActionExecutor` 再检查状态、冷却、窗口焦点和置信度后执行动作。

### 策略层

**文件：** `wechat_helper/policy/skill_policy.py`、`wechat_helper/policy/battle_policy.py`

保留现有纯逻辑接口：

```python
def choose_skill(
    cards: Iterable[SkillChoice],
    priorities: Iterable[SkillPriority],
    refresh_used: bool,
) -> SkillDecision: ...

def choose_battle_action(snapshot: BattleSnapshot) -> str: ...
```

视觉识别只负责提供 `SkillChoice` 和 `BattleSnapshot`，不在 OCR 代码里决定策略。

### 素材层

**文件：** `wechat_helper/assets/catalog.py`

当前已支持：

- `英雄/英雄名/英雄名_星级_朝向.png` 单格英雄模板；
- `英雄/棋盘+英雄/` 完整棋盘参考图；
- 不完整模板集可正常索引。

单格模板最终按以下键索引：

```python
HeroTemplate(hero_name: str, star_level: int, direction: str)
```

棋盘识别必须固定扫描左侧 12 个格子，不能全屏搜索英雄。

---

## 配置文件

### `config/runtime.json`

```json
{
  "window_title": "永远的蔚蓝星球",
  "client_size": [598, 1062],
  "start_hotkey": "F8",
  "stop_hotkey": "F9",
  "capture_interval_ms": 150,
  "min_state_confidence": 0.88,
  "cache_dir": "cache",
  "save_error_screenshots": true,
  "max_error_screenshots": 100,
  "dry_run": true
}
```

`dry_run` 默认必须为 `true`；完成人工监督测试后才能由用户明确改为 `false`。

### `config/regions.json`

所有区域用相对坐标，格式为 `[x, y, width, height]`，其中数值范围是 `0.0～1.0`。必须包含：

- 主城合作模式入口；
- 合作模式开始挑战；
- 组队邀请、发布招募、一键邀请、挑战；
- 队友区域和请离按钮（均在画面**右侧**：队友卡片与「请离」按钮都属于队友一侧，
  左侧那张是自己的队长卡，不能拿来判断队友是否加入）；
- 己方棋盘区域（左侧棋盘整体外接范围，必须完全落在画面左半边）；
- 开局固定的 7 个英雄格子（`英雄格子_01~07`：顶部 1 格 + 中间两行各 3 格）；
  注意：**不能**配置 `英雄格子_08~12`——第 8 格起解锁位置随机，只能在
  `己方棋盘区域` 内动态检测（见下方 Task 7）；
- 银币、召唤费用、强化费用；
- 召唤、强化按钮；
- 强化弹窗三张卡片；
- 宝箱和奖励滚动区域；
- 双倍奖励按钮（**仅用于识别，禁止点击**）和返回按钮。

**禁止点击清单**（`wechat_helper.actions.FORBIDDEN_CLICK_ACTIONS`）：
`请离按钮`、`双倍奖励按钮`。这两个动作名不得出现在 `ActionExecutor` 的
点击点表中（构造时即报错），执行器也会在所有门控之前无条件拒绝它们。
区域配置里保留同名区域是允许的——识别需要，点击不需要。

### `技能/技能选择优先级.txt`

继续作为用户可维护配置，不生成 Python 常量。启动时验证重复序号、缺失英雄名和非法格式，并将错误写入日志后暂停启动。

---

## 实施任务与测试门禁

### Task 1: 依赖和配置基础

**Files:**
- Create: `requirements.txt`
- Create: `config/runtime.json`
- Create: `config/regions.json`
- Modify: `README.md`
- Test: `tests/test_config.py`

- [ ] 写测试：验证 JSON 配置使用 UTF-8、窗口标题为“永远的蔚蓝星球”、默认热键为 F8/F9、区域坐标均在 `0～1`。
- [ ] 运行 `python -m unittest discover -s tests -v`，确认测试因配置模块缺失失败。
- [ ] 实现配置数据类、格式校验和默认路径。
- [ ] 再次运行测试，确认配置测试通过。

### Task 2: OpenCV 视觉适配器

**Files:**
- Create: `wechat_helper/cv_matcher.py`
- Modify: `wechat_helper/recognizer.py`
- Test: `tests/test_cv_matcher.py`

- [ ] 写测试：同一模板得分为 1；明显不同模板低于阈值；不同尺寸模板先归一化；ROI 越界直接返回失败。
- [ ] 运行测试确认失败。
- [ ] 使用 `cv2.cvtColor`、`cv2.matchTemplate` 和 `cv2.TM_CCOEFF_NORMED` 实现模板匹配。
- [ ] 为按钮、技能标题、英雄图标和弹窗分别支持多个模板。
- [ ] 再次运行测试确认通过。

### Task 3: 页面锚点识别

**Files:**
- Create: `wechat_helper/page_signatures.py`
- Modify: `wechat_helper/workflow.py`
- Test: `tests/test_page_signatures.py`

- [ ] 写测试：主城命中合作模式入口和底部导航；组队大厅命中邀请/挑战；战斗命中波次/资源/左侧格子；未知页返回 `UNKNOWN`。
- [ ] 运行测试确认失败。
- [ ] 使用多个锚点组合判断页面，红点不参与判断。
- [ ] 对每个状态设置最小置信度、连续确认帧数和超时。
- [ ] 再次运行测试确认通过。

### Task 4: 动作调度与安全门控

**Files:**
- Create: `wechat_helper/actions.py`
- Modify: `wechat_helper/runtime.py`
- Test: `tests/test_actions.py`

- [ ] 写测试：未知状态不能点击；状态变化后旧动作失效；同一按钮冷却期内不重复点击；窗口失焦时暂停。
- [ ] 运行测试确认失败。
- [ ] 实现 `ActionExecutor`，统一处理点击、拖动、等待和动作日志。
- [ ] 实现 F8/F9 热键和工作线程停止事件。
- [ ] `dry_run=true` 时只记录动作，不发送鼠标输入。
- [ ] 再次运行测试确认通过。

### Task 5: 主城到组队大厅

**Files:**
- Modify: `wechat_helper/workflow.py`
- Modify: `config/regions.json`
- Test: `tests/test_team_workflow.py`

- [ ] 写测试：主城点击合作模式；待机点击开始挑战；空队伍打开邀请列表；发布招募和一键邀请各执行一次。
- [ ] 运行测试确认失败。
- [ ] 实现组队状态转移、邀请幂等标记和邀请超时暂停。
- [ ] 再次运行测试确认通过。

### Task 6: 队友加入和发起挑战

**Files:**
- Modify: `wechat_helper/workflow.py`
- Modify: `wechat_helper/policy/team_policy.py`
- Test: `tests/test_team_ready.py`

- [ ] 写测试：右侧从“＋邀请”变成玩家卡片和“请离”后进入 `TEAM_READY`；票券不足禁止挑战；任何昵称都接受。
- [ ] 运行测试确认失败。
- [ ] 实现队友区域变化检测和挑战前资源保护。
- [ ] 再次运行测试确认通过。

### Task 7: 战斗棋盘与资源识别

**Files:**
- Create: `wechat_helper/board_detector.py`
- Create: `wechat_helper/text_recognizer.py`
- Modify: `wechat_helper/policy/battle_policy.py`
- Test: `tests/test_board_detector.py`

- [ ] 写测试：12 个候选格子随机解锁；分别识别 locked/empty/occupied；银币、召唤费用、强化费用转为整数；资源不足返回等待。
- [ ] 运行测试确认失败。
- [ ] 开局 7 格用 `英雄格子_01~07` 的固定 ROI；第 8~12 格在 `己方棋盘区域`
      内检测灰色台子获得，**不得**为它们写死坐标（解锁位置随机）。
      只扫描己方棋盘区域，不扫描右侧队友或整张画面。
      已实测的候选布局：3 列 × 4 行，列 x≈0.142/0.222/0.302，
      行 y≈0.599/0.644/0.686/0.728，格子约 0.078×0.042；开局 7 格占据
      前三行（首行仅中列），第 4 行与首行左右两列留给随机解锁——该布局
      由「未召唤」和「7 格占满后底部新增空格」两张截图观察得到，
      第 8~12 格的具体位置仍以检测结果为准，不要当成已验证的固定坐标。
- [ ] 从单格模板识别英雄类型、星级和朝向；缺失模板时返回未知并暂停该决策。
- [ ] 维护 `summon_count` 和 `slot_unlocked = min(7 + floor(summon_count / 5), 12)`，每次召唤后用画面校验。
- [ ] 再次运行测试确认通过。

### Task 8: 合成、强化和刷新

**Files:**
- Create: `wechat_helper/merge_executor.py`
- Create: `wechat_helper/upgrade_detector.py`
- Modify: `wechat_helper/policy/skill_policy.py`
- Test: `tests/test_merge_upgrade.py`

- [ ] 写测试：同英雄同星级 1/2/3 星可合成；4 星不可合成；技能按 TXT 优先级选卡；每局最多刷新一次；刷新后无目标选左卡。
- [ ] 运行测试确认失败。
- [ ] 实现拖动轨迹、合成后状态校验和强化弹窗三卡片位置无关识别。
- [ ] 技能 OCR 失败时使用技能模板；英雄类型用于消歧，不把卡片位置作为技能身份。
- [ ] 再次运行测试确认通过。

### Task 9: 宝箱、胜利和失败

**Files:**
- Modify: `wechat_helper/workflow.py`
- Modify: `config/regions.json`
- Test: `tests/test_end_states.py`

- [ ] 写测试：宝箱滚动中不点击；滚动稳定后点击安全空白；胜利只点击返回；失败暂停并保存截图。
- [ ] 运行测试确认失败。
- [ ] 使用多帧差分检测宝箱滚动停止。
- [ ] 实现胜利返回组队大厅和新局变量重置。
- [ ] 再次运行测试确认通过。

### Task 10: 人工监督运行与打包

**Files:**
- Modify: `README.md`
- Create: `scripts/run_check.ps1`
- Create: `scripts/run_dry_run.ps1`

- [ ] 运行素材检查：`python -m wechat_helper --check`。
- [ ] 运行全量测试：`python -m unittest discover -s tests -v`。
- [ ] `dry_run=true` 下人工观察状态识别、动作日志和异常截图。
- [ ] 只在每个页面状态连续稳定识别后，逐步开启单个动作。
- [ ] 最后再考虑 PyInstaller 打包，不在识别模板未稳定前打包发布。

---

## 当前代码与文档状态

已经落地：

- `wechat_helper/runtime.py`：运行状态、F8/F9 基础控制；
- `wechat_helper/window.py`：窗口查找、客户区坐标、Pillow 截图、鼠标点击接口；
- `wechat_helper/vision.py`：相对区域和安全动作门控；
- `wechat_helper/recognizer.py`：当前 Pillow 版基础区域评分；
- `wechat_helper/policy/skill_policy.py`：技能 TXT 解析、优先级和一次刷新；
- `wechat_helper/policy/battle_policy.py`：资源和格子基础决策；
- `wechat_helper/assets/catalog.py`：单格英雄/棋盘参考图索引；
- `tests/`：当前 23 个测试通过。

尚未完成但已明确接口：

- OpenCV 模板匹配适配器；
- 页面多锚点状态识别；
- 中文 OCR；
- 12 格随机解锁和英雄识别；
- 拖动合成；
- 强化卡片识别和运行时动作调度；
- 宝箱滚动停止识别；
- 胜利/失败完整回环。

## 交接注意事项

- 以后补充英雄图片时使用 `英雄名_星级_朝向.png`，例如 `暴风_2星_朝左.png`。
- 单格截图大小和外部边距可以不同，归一化在素材层处理；不能把整块棋盘截图当成最终英雄模板。
- 完整棋盘图只用于确定固定 12 格布局、随机解锁状态和测试验证。
- 技能卡片左中右位置不是技能身份；运行时先分割三张卡片，再识别卡片内部技能名称和英雄图像。
- 不要把红点、玩家昵称、动态伤害数字和怪物位置作为唯一页面状态条件。
- 任何动作都必须先通过状态确认、置信度阈值、连续帧确认和冷却时间。
- 未完成页面识别时，程序宁可暂停，也不能通过固定坐标循环点击。
