# Windows 微信小游戏合作副本辅助工具任务进度

> 更新时间：2026-07-28 01:30（分支 `feature/automation-tasks`）
>
> 依据当前工作区代码、素材目录、测试结果和实施计划整理。状态分为：已完成、部分完成、未开始。
>
> 逐次改动见文末「变更记录」。

## 总体状态

当前完成的是“基础工程与配置系统、OpenCV 模板匹配、多锚点页面识别、动作执行安全门控、纯逻辑策略、素材索引，以及**队长招募路线的完整组队流程**（主城 → 合作模式 → 组队大厅 → 发出邀请 → 队友加入检测 → 挑战门控），且已有真实截图驱动的端到端整合测试”。

当前尚未完成的是“数字识别（票券/银币/费用）、棋盘格子动态识别、战斗实际操作、宝箱与结算自动化和完整自动循环”。

两个尚未验证的前提：**从未在真实游戏窗口里运行过**（所有验证都基于静态截图）；参考截图为 598×1116 而 `runtime.json` 的 `client_size` 是 598×1062，相差一条标题栏高度（54 像素），需实机核对 `GetClientRect` 才能确定坐标基准。程序目前不会在未知状态下盲目点击。

组队路线是单选参数 `team_mode`（当前 `captain_recruit`），将来可扩展队员视角等其他流程。

```text
基础工程与测试             已完成
配置系统与依赖清单         已完成
技能配置与战斗决策         已完成
素材索引                   已完成
常驻程序与热键             已完成
窗口截图                   已完成
OpenCV 模板匹配            已完成
多锚点页面识别             已完成
动作执行与安全门控         已完成
组队自动化（队长招募路线） 已完成
数字识别（票券/银币/费用） 未开始
战斗棋盘识别               未开始
自动召唤/合成/强化         未开始
宝箱与结算自动化           未开始
完整监督运行               未开始
```

测试：`python -m unittest discover -s tests` 当前 **180 项全部通过**。

## 按顺序的任务清单

### Task 1：依赖和配置基础

状态：`已完成`（提交 `dff7652`）

计划目标：

- 创建 `requirements.txt`；
- 创建 `config/runtime.json`；
- 创建 `config/regions.json`；
- 添加配置 UTF-8、热键、窗口标题、缓存路径和区域坐标校验；
- 将 `dry_run` 默认设置为 `true`。

当前情况：

- `requirements.txt` 已列出 Pillow / opencv-python / numpy；
- `config/runtime.json` 含窗口标题、客户区尺寸、F8/F9 热键、截图间隔、
  `min_state_confidence`、缓存目录、异常截图上限，且 `dry_run` 默认为 `true`；
- `config/regions.json` 已覆盖全部按钮、12 格英雄格子、资源与结算区域，
  全部使用 0.0~1.0 相对坐标；
- `wechat_helper/config.py` 负责 UTF-8 加载与校验，非法区域坐标、缺失字段
  会在启动时报错；测试见 `tests/test_config.py`。

### Task 2：OpenCV 视觉适配器

状态：`已完成`（提交 `e2d511b`、`15877c5`）

计划目标：

- 使用 `opencv-python` 和 `numpy`；
- 实现 `cv2.matchTemplate` 模板匹配；
- 支持多模板、灰度、边缘和颜色区域；
- 支持按钮、标题、技能卡片和英雄图标识别。

当前情况：

- 当前环境已安装 OpenCV 4.11.0 + numpy 1.26.2；
- `wechat_helper/cv_matcher.py` 提供 `TemplateMatcher`：同一目标可登记多个
  模板，尺寸归一化后参与匹配（`match`），另有保持模板原始尺寸的精确定位
  方法 `locate`（用于取得子位置坐标）；
- `wechat_helper/recognizer.py` 保留 Pillow 评分器作为默认后端，可通过参数
  切换到 `cv_matcher.CvImageMatcher`；延迟导入 `cv2`，使默认路径不强制依赖；
- 页面锚点识别（Task 3）已实际使用 OpenCV 后端；测试见 `tests/test_cv_matcher.py`。

### Task 3：页面锚点识别

状态：`已完成`（提交 `75dcc43`、修复 `7592ea1`）

已完成：

- [x] `wechat_helper/page_signatures.py`：多锚点页面签名，锚点模板在运行时
      从 `用户游戏截图/` 按 region 裁剪，不在代码中硬编码坐标或图片；
- [x] 锚点匹配复用 `cv_matcher.TemplateMatcher`（OpenCV 归一化模板匹配）；
- [x] `ContinuousStateConfirmer` 连续帧确认，过滤单帧抖动；
- [x] 每状态可配 `min_anchor_hits`/`confirm_frames`/`timeout_ms`/
      `min_confidence`，默认阈值取自 `config/runtime.json`；
- [x] `wechat_helper/workflow.py` 的 `WorkflowStateTracker.observe`
      串联“单帧识别 + 连续帧确认”，未知页面返回 `UNKNOWN_STATE`；
- [x] 动态内容污染修复：锚点区域重新标定，避开玩家昵称、动态数字与动画，
      并补充锚点抗扰动测试（连续遮挡边缘而非随机散点）；
- [x] 超时判定基准修复：改用相邻帧间隔而非首帧起算；
- [x] 红点未出现在任何状态签名中，明确不作为状态条件。

### Task 4：动作调度与安全门控

状态：`已完成`（提交 `15a6b20`，修复 `681db04`、`cc15c71`）

已完成：

- [x] F8 启动/暂停、F9 停止并退出、常驻线程和停止事件；
- [x] `wechat_helper/actions.py` 的 `ActionExecutor` 作为所有自动点击的
      唯一安全出口，逐项门控：运行状态非 RUNNING、页面状态未知、意图过期
      （`state`/`state_version` 与 `confirm_state` 不一致）、动作未登记坐标、
      置信度低于阈值、动作处于冷却期、窗口找不到或不在前台；
- [x] `dry_run`（默认 `true`）：通过全部门控后只记录 `DRY_RUN` 日志，
      不发送真实鼠标输入；
- [x] 动作日志 `ActionLogEntry` 记录每次执行与拒绝原因；
- [x] 异常截图钩子按 `max_error_screenshots` 上限滚动清理，不会撑满磁盘；
- [x] `min_confidence` 改为必填参数（`cc15c71`），避免置信度门控被默认值
      静默关闭。

未完成（留待后续任务）：

- [ ] 点击前后画面校验；
- [ ] 拖动合成动作的真实轨迹合成——目前拖动即便 `dry_run=False` 也只记
      `DRY_RUN`，不冒充“已执行”，实际实现随 Task 8 接入。

### Task 5：主城到组队大厅

状态：`已完成`（提交 `f6466e3`，修复 `c5a9ccc`）

计划目标：

- 识别主城“合作模式”；
- 识别合作模式待机页“开始挑战”；
- 识别组队大厅“邀请”；
- 打开邀请列表；
- 一局只执行一次“发布招募”和一次“一键邀请”；
- 邀请动作超时后暂停。

当前情况：

- `wechat_helper/team_workflow.py` 的 `TeamWorkflowEngine` 已实现主城 →
  合作模式 → 组队大厅 → 发出邀请全流程状态机，只产生动作意图，
  实际点击仍由 `ActionExecutor` 门控；
- 已修复“幂等标志在动作执行前置位”的正确性缺陷：`recruit_published`/
  `bulk_invited` 改为调用方通过 `notify_result` 回填 `EXECUTED`/`DRY_RUN`
  结果后才置位，动作被拒绝（如窗口失焦）时下一 tick 重试同一动作；
- 主城/合作模式按钮区域坐标已标定并写入 `config/regions.json`；
- 邀请等待超时（默认 30 秒）暂停并记录 `pause_invite_timeout`；
- `tests/test_team_workflow.py` 共 18 个用例覆盖上述行为（含 5 个
  执行结果确认/重试用例）。

### Task 6：队友加入和发起挑战

状态：`已完成`（提交 `ba01ded`、`18eea85`；票券数字读取归入 Task 7 的数字识别）

计划目标：

- 检测右侧“＋邀请”消失；
- 检测右侧玩家卡片出现；
- 检测“请离”按钮出现；
- 确认挑战票券数量大于零；
- 点击底部“挑战”；
- 支持挑战确认或加载过程。

当前情况：

- 新增 `wechat_helper/policy/team_policy.py`：`TeamLobbySnapshot` +
  `is_teammate_joined`（＋邀请消失 且 玩家卡片出现 且 请离按钮出现）+
  `decide_challenge`（CHALLENGE / WAIT / PAUSE_NO_TICKET /
  PAUSE_TICKET_UNKNOWN），不含任何图像识别代码，可无图测试；
- 不按昵称筛选队友：昵称字段仅供日志，任何昵称（含空昵称）都接受，
  已有专门测试覆盖；
- 票券保护：票券为 0/负数或未能识别（None）时一律禁止挑战并暂停，
  票券检查优先于等待队友，避免没票时空等到超时；
- `TeamWorkflowEngine` 增加 `TEAM_READY` 分支与 `step(..., lobby=...)`
  参数，产生“挑战按钮”意图，一局只成功执行一次（`challenge_started`，
  同样经 `notify_result` 回填成功结果后才置位）；缺少大厅快照时暂停
  `pause_team_snapshot_missing`，绝不盲点消耗挑战票；
- 视觉输入已接上：`wechat_helper/lobby_detector.py` 的 `TeamLobbyDetector`
  在真实截图上产出 `TeamLobbySnapshot`（＋邀请占位、队友卡片、请离按钮、
  挑战按钮四个信号，实测区分度均 >0.6）。队友卡片模板只取区域左边缘窄条，
  避开会随队友变化的昵称与战力数字，并有“涂掉昵称仍能识别”的回归测试；
- 端到端整合测试 `tests/test_captain_recruit_flow.py`：真实截图 → 检测器 →
  引擎 → 执行器 → `notify_result` 全链路打通，并锁定“引擎动作名必须与
  `config/regions.json` 区域名一一对应”——这类接缝问题会让各部件单测全绿
  但流程点不动；
- 测试：`test_team_ready.py` 23 项、`test_lobby_detector.py` 5 项、
  `test_captain_recruit_flow.py` 3 项，全套 180 项通过；
- 计划正文原定改 `wechat_helper/workflow.py`，实际按 Task 5 已确立的分层
  落在 `policy/team_policy.py` + `team_workflow.py` + `lobby_detector.py`：
  `workflow.py` 只负责页面状态跟踪，组队决策属于策略层，画面→数据属于
  视觉层，保持“策略与识别分离”。

归入后续任务的两项（不属于 Task 6 遗留缺陷）：

- **票券数字读取**归 Task 7：读“挑战”按钮上的票券数需要数字识别
  （`TextRecognizer`），与银币/召唤费用/强化费用是同一件事，计划正文本就
  把资源数字识别放在 Task 7。在它接入前 `challenge_tickets` 恒为 `None`，
  流程会在 `TEAM_READY` 如实暂停（`pause_ticket_unknown`），不会误消耗
  挑战票——该行为已有测试覆盖，属于设计而非缺陷；
- **“支持挑战确认或加载过程”**：点击挑战后的确认弹窗/加载页尚无截图，
  等补充截图后随实机验证一并处理。
- 玩家昵称不筛选的规则已确定；
- 队友变化识别和挑战动作尚未实现。

### Task 7：战斗棋盘和资源识别

状态：`格子识别已完成，英雄识别与数字识别未开始`

计划目标：

- 固定扫描左侧 12 个候选格子；
- 识别 `locked`、`empty`、`occupied`；
- 处理随机位置解锁；
- 识别当前银币；
- 识别召唤费用和强化费用；
- 识别英雄类型、星级和朝向；
- 维护召唤次数和 7～12 格解锁规则。

当前情况：

- `wechat_helper/board_detector.py` 已能判定 12 个候选格位各自是
  locked / empty / occupied，并给出 `unlocked_count`（对应 `slot_unlocked`）；
- 格位模型：3 列 × 4 行固定网格。开局固定 7 格（顶部中列 + 中间两行），
  「随机」指的是**哪个候选位被解锁**而非位置漂移——实测第 8 格正好落在
  网格内的既有候选位上。开局 7 格坐标为实测标定，另外 5 个由网格外推，
  有测试把外推锁在标定值上；
- 判定信号经真实截图实测选定：台座**下沿**与**左边沿**分别与空台座模板
  比对取较高者（已解锁最低 0.663、未解锁最高 0.211），上半部纹理区分
  空 / 占用（空 ≤0.079、占用 ≥0.140）；
- 8 张棋盘截图交叉验证，检出英雄数与文件名标注全部吻合；
- `wechat_helper/resource_detector.py` 已能判定召唤/强化**是否买得起**：
  买不起时费用数字变红，画面自带答案，不需要读数值。实测买得起红占比
  0.000、买不起 ≥0.062，阈值 0.03 无交叠；
- 资源区坐标已重新标定：原 `银币` 指向屏幕顶部（实际在画面中上部胶囊内），
  原 `召唤费用`/`强化费用` 框在按钮上方的空白处。新增结构不变量测试：
  费用区域必须落在对应按钮区域内、两个按钮不得重叠；
- `wechat_helper/text_recognizer.py` 已实现数字识别：字模在运行时从已标注
  截图裁出（0~9 齐全，`windows图11_战斗页面_银币495` 补齐了 5 和 9），
  不引入通用 OCR 引擎，依赖清单不变。银币与召唤/强化费用均已接入
  `ResourceSnapshot`；
- 仍未开始：**英雄类型/星级/朝向识别**（现有手工模板在真实棋盘上得分仅
  0.2~0.6，需要补干净帧与多动画帧素材）。

数字识别的两条实现要点：

- 归一化用 HSV 的 **V 通道**而非灰度：白字比背景亮、红字灰度化后反而比背景
  暗，两者对比极性相反，用灰度会让白字字模在红字上得强负分——恰恰在「买不
  起」时读不出数。也试过二值掩码，但小字形缩放后内部结构丢失，把 380 读成
  360。V 通道下白字 255、红字 200 同为高值，描边 50 为低值，方向一致且保留
  灰度细节；
- 数值超过千位会缩写为 `1.1K`，精确值不可得，此时返回 `None`。可支付性仍由
  颜色给出，不影响决策。

### Task 8：合成、强化和刷新

状态：`未开始`

计划目标：

- 同英雄同星级的 1/2/3 星合成；
- 4 星禁止合成；
- 通过拖动完成合成；
- 识别三张强化技能卡片；
- 从 TXT 读取可维护优先级；
- 每局最多刷新一次；
- 刷新后无目标技能时选择左侧第一张。

当前情况：

- 纯逻辑技能选择已完成；
- 技能优先级文件已完成；
- 英雄和技能素材索引已完成基础版本；
- 实际图片识别、OCR、拖动和点击尚未实现。

### Task 9：宝箱、胜利和失败

状态：`未开始`

计划目标：

- Boss 击败后点击宝箱；
- 等待奖励滚动停止；
- 点击安全空白区域关闭；
- 识别胜利页并点击“返回”；
- 返回组队大厅并重置本局变量；
- 识别失败页并暂停、保存异常截图。

当前情况：

- 宝箱滚动中/结束截图已保存；
- 胜利截图已保存；
- 失败页截图仍未补齐；
- 宝箱多帧差分、结算按钮和回环调度尚未实现。

### Task 10：人工监督运行与打包

状态：`未开始`

计划目标：

- `--check` 素材检查；
- `dry_run=true` 状态识别和动作日志；
- 人工监督下逐个开启页面动作；
- 验证异常暂停和 F9 强制停止；
- 通过小规模循环后再考虑 PyInstaller 打包。

当前情况：

- `python -m wechat_helper --check` 已可运行；
- 当前测试通过；
- 真实页面识别和自动点击尚未启用；
- 尚未进行游戏窗口内人工监督运行。

## 已完成文件

- `requirements.txt`：Pillow / opencv-python / numpy；
- `config/runtime.json`、`config/regions.json`、`config/page_signatures.json`：
  运行参数、相对坐标区域、页面锚点签名；
- `wechat_helper/config.py`：UTF-8 配置加载与校验；
- `wechat_helper/app.py`：素材检查入口和常驻入口；
- `wechat_helper/runtime.py`：运行状态、F8/F9 控制基础；
- `wechat_helper/window.py`：窗口查找、客户区截图和鼠标点击接口；
- `wechat_helper/vision.py`：相对区域换算和安全门控；
- `wechat_helper/cv_matcher.py`：OpenCV 模板匹配（`match`/`locate`）；
- `wechat_helper/recognizer.py`：Pillow 评分器 + 可切换的 OpenCV 后端；
- `wechat_helper/page_signatures.py`：多锚点页面签名、连续帧确认；
- `wechat_helper/workflow.py`：页面状态跟踪流水线；
- `wechat_helper/actions.py`：`ActionExecutor` 安全门控与动作日志；
- `wechat_helper/team_workflow.py`：组队状态机 `TeamWorkflowEngine`（按
  `team_mode` 分派组队路线）；
- `wechat_helper/lobby_detector.py`：组队大厅视觉检测，画面 → `TeamLobbySnapshot`；
- `wechat_helper/policy/team_policy.py`：队友加入判定与挑战票券保护；
- `wechat_helper/policy/skill_policy.py`：技能优先级和刷新规则；
- `wechat_helper/policy/battle_policy.py`：银币、格子和基础动作策略；
- `wechat_helper/assets/catalog.py`：英雄模板和棋盘参考图索引；
- `tests/`：当前 `180` 项测试全部通过（含真实截图驱动的检测与整合测试）；
- `技能/技能选择优先级.txt`：用户可维护技能配置；
- `docs/superpowers/plans/2026-07-27-wechat-game-helper.md`：完整实施计划。

## 当前交接结论

当前仓库可以继续开发，但**不能宣称已经完成自动化功能**：队长招募路线从主城到发起挑战已经打通并有真实截图驱动的整合测试，但整个程序**从未在真实游戏窗口里运行过**，也还没有战斗内的任何自动化。

下一位接手者的建议顺序：

1. **实机核对坐标基准**（最优先，成本最低）：开着游戏跑一次，确认 `GetClientRect` 返回的客户区尺寸究竟是 1062 还是 1116。所有区域坐标都以此为准，弄错会让每个 Y 坐标偏移约 5%。
2. **数字识别 `TextRecognizer`**（Task 7 的一部分）：票券、银币、召唤/强化费用是同一件事。做完后组队流程才能真正跑完整（当前会在票券未识别处暂停）。需要用户补充不同数值的截图作为素材与验证集。
3. 按 Task 7～Task 10 推进棋盘识别、合成强化、结算回环。

每个任务都必须遵循：先写失败测试、确认失败、实现最小功能、重新运行测试、再进入下一任务。

## 变更记录

按时间倒序记录本分支（`feature/automation-tasks`）的改动。日期均为 2026-07-27。

| 时间 | 提交 | 类型 | 说明 |
| --- | --- | --- | --- |
| 03:20 | （本次） | feat | 新增 `text_recognizer.py` 数字识别：字模运行时从已标注截图裁出，0~9 齐全（用户补的「银币495」截图补齐 5 和 9），不引入 OCR 引擎。归一化改用 HSV 的 V 通道——灰度会因红字/白字极性相反而在「买不起」时读不出数，二值掩码则会把 380 读成 360。银币与费用已接入 `ResourceSnapshot` |
| 02:50 | `1d13603` | feat | 新增 `resource_detector.py`：发现买不起时费用数字变红，可支付性无需读数值即可判定（实测 0.000 vs ≥0.062）。同时重新标定资源区坐标——原 `银币` 指向屏幕顶部、`费用` 框在按钮上方空白处，全部错位 |
| 02:20 | `a96b512` | feat | 新增 `board_detector.py`：判定 12 个候选格位的 locked/empty/occupied 与已解锁格数。信号经实测选定（下沿+左边沿取高者，间隔 0.452）；交叉验证发现只用左边沿会漏掉被 2 星英雄挡住边框的格子（漏检 1 个英雄），已修正并固化为用例。8 张棋盘截图检出数与标注全部吻合 |
| 01:50 | `0cde030` | feat | 新增首页 `HOME` 页面签名与「领地」恢复动作：关掉子页面会回到首页，识别到即点底部导航「领地」自愈回主城，不再停在未知页面。锚点取导航「领地」文字/「开始挑战」文字/右侧「任务」图标（交叉页面最高分 0.259，避开关卡名、资源数字与红点）。顺带把两处写死「9 个状态」的计数断言改为断言状态集合 |
| 01:40 | `8eb8cc5` | feat | 装配主循环 `AutomationRunner` 并补齐全链路日志：识别→决策→执行串起来，`RuntimeController.pause` 记录原因（同一原因去重），首帧自检客户区尺寸。`WorkflowStateTracker` 新增 `last_detection` —— 该缺口由冒烟测试发现，runner 单测的假跟踪器凭空假设了真实类没有的属性 |
| 01:30 | `1b21404` | test | 新增 `test_captain_recruit_flow.py` 端到端整合测试：真实截图 → 检测器 → 引擎 → 执行器 → 结果回填全链路打通，并锁定“引擎动作名与区域名一一对应”。Task 6 标记为已完成，票券数字读取按计划归入 Task 7 的数字识别 |
| 01:20 | `18eea85` | feat | 新增 `lobby_detector.py`：视觉层首次落地，用真实截图把画面转成 `TeamLobbySnapshot`（＋邀请占位/队友卡片/请离按钮/挑战按钮四个信号，实测区分度均 >0.6）。队友卡片模板只取左边缘窄条以避开昵称与战力数字，并有「涂掉昵称仍能识别」的回归测试。票券数字仍返回 `None`（未接 OCR），流程会如实暂停 |
| 01:00 | `85b7ad8` | feat | 组队路线做成单选参数 `team_mode`（`TeamMode` 枚举 + 配置校验）：当前实现 `captain_recruit`（自己当队长拉野队），`TeamWorkflowEngine._decide` 成为路线分派点，将来加路线只需新增枚举值与分支；未支持的取值启动即报错 |
| 00:45 | `e49a3ae` | feat | 新增禁止点击清单 `FORBIDDEN_CLICK_ACTIONS`（请离按钮、双倍奖励按钮）：登记为点击点即在构造时报错，执行时也无条件拒绝且排在所有门控之前。起因是发现 `胜利按钮`/`失败按钮` 两个名字无害的区域实际都压在「双倍奖励」上，已改为 `双倍奖励按钮`（仅识别、禁点击）并删除废弃的 `失败按钮` |
| 23:55 | `78d1024` | fix | 重新标定 `队友区域`（原坐标框的是左侧自己的队长卡，应为右侧队友卡）与 `请离按钮`（原坐标切出来是纯背景）；补回开局固定的 `英雄格子_01~07`（顶部 1 格 + 中间两行各 3 格），第 8~12 格仍不写死 |
| 23:35 | `898f951` | fix | 移除 `regions.json` 中 12 个作废的 `英雄格子_01~12`：其中 07~12 整片落在右侧队友棋盘上（违反“只扫描己方”），01~06 每个又罩住约 2×2 个真实格子。改为标定 `己方棋盘区域`；同时修复 `test_asset_catalog` 中随素材补齐而失效的脆弱断言 |
| 22:10 | （本次） | docs | 校准进度文档：Task 1～4 由“未开始/部分完成”更正为已完成（代码与测试早已交付但文档未同步），刷新总体状态与文件清单，新增本变更记录 |
| 21:50 | `ba01ded` | feat | Task 6 决策层：新增 `policy/team_policy.py`（队友加入判定、挑战票券保护、不按昵称筛选），`TeamWorkflowEngine` 增加 `TEAM_READY` 分支与 `lobby` 参数；新增 `tests/test_team_ready.py` 23 项 |
| 21:42 | `c5a9ccc` | fix | 幂等标志改为经 `notify_result` 回填执行结果后才置位，修复动作被门控拒绝（如窗口失焦）后「发布招募」永不重试、流程静默漂向邀请超时的缺陷 |
| 20:21 | `f6466e3` | feat | Task 5：新增 `TeamWorkflowEngine`，覆盖主城 → 合作模式 → 组队大厅 → 发出邀请；标定主城/合作模式按钮坐标写入 `config/regions.json` |
| 20:04 | `cc15c71` | fix | `ActionExecutor.min_confidence` 改为必填参数，避免置信度门控被默认值静默关闭 |
| 19:53 | `681db04` | fix | `ActionExecutor.build` 默认复用 `min_state_confidence` 作为置信度门槛 |
| 19:52 | `15a6b20` | feat | Task 4：新增 `ActionExecutor`，作为所有自动点击的唯一安全出口（状态/过期/置信度/冷却/前台门控 + `dry_run` + 动作日志 + 异常截图） |
| 19:32 | `7592ea1` | fix | Task 3 复审修复：锚点区域重标定以避开动态内容污染，超时判定改用相邻帧间隔基准，补充锚点抗扰动测试 |
| 18:54 | `75dcc43` | feat | Task 3：新增多锚点页面识别 `page_signatures.py`，取代整图评分雏形 |
| 18:31 | `15877c5` | fix | `TemplateMatcher` 新增 `locate` 精确定位子位置方法 |
| 18:23 | `e2d511b` | feat | Task 2：新增 OpenCV 模板匹配视觉适配器 `cv_matcher.py` |
| 18:14 | `3a33b94` | fix | 修复技能优先级双正则一致性隐患并补充交叉测试 |
| 18:04 | `dff7652` | feat | Task 1：增加配置系统（`config/*.json` + `config.py`）与依赖清单 |

### 已修正的两类问题（供后续复盘）

1. **状态标志早置位**（`c5a9ccc`）：引擎在“产生动作意图”的同刻就把
   `recruit_published` 等幂等标志置真，等同于假定动作必然成功。一旦执行器
   拒绝该动作，标志已永久置位，重试路径彻底消失。修正原则——**状态变更必须
   跟随执行结果确认，不能跟随意图产生**；同一模式已应用于 `challenge_started`。
2. **文档与实现脱节**（本次）：Task 1～4 早已交付，进度文档仍写“未开始”，
   容易让接手者重复劳动或误判风险。修正原则——**功能改动与进度文档同一次
   提交内同步更新**（见 CLAUDE.md「开发流程要求」）。
