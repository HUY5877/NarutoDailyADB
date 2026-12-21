# NarutoDailyADB

基于 Windows 和雷电模拟器 9 的《火影忍者》手游 ADB 自动化项目。QQ 扫码登录后，按选择执行一类任务。

| 任务 | 代码目录 | 执行范围 |
| --- | --- | --- |
| 日常 | [naruto_daily](naruto_daily/) | 按日常清单执行，从奖励页的「完成秘境探险」卡片进入秘境 |
| 周胜 | [naruto_weekly](naruto_weekly/) | 决斗场设置、入口、战斗和独立计时 |
| 团队副本 | [naruto_team_raid](naruto_team_raid/) | 共用取图、匹配和房间识别。对外开放 [十尾人柱力](naruto_team_raid/ten_tails/) |

三类任务共用登录、设备和配置。命令行入口仍为 `naruto_daily.cli`。从旧目录结构升级时，在项目虚拟环境运行一次 `python -m pip install -e . --no-deps`，让现有命令也能找到新目录。

主界面、战斗结束、秘境结算、丰饶、装备和一乐外卖等需要模型判断的环节统一走普通多模态网关。选择题只接受本次提供的候选标签，脚本根据标签决定下一步。数字、坐标和导航请求也使用同一网关。

测试 worker 和扫码客户端均在各自 `.env` 设置 `APP_ENV=test`，读取 Cloudflare 的 `hyrz-test` namespace；正式环境使用 `APP_ENV=prod`，读取现有 `hyrz` namespace。两者内部使用相同的普通变量名，Redis 队列、日志、OSS 前缀、模型计数器和本地状态目录均由各自配置决定，代码不追加 `test-jev` 后缀。缺少测试配置时停止启动，不读取正式配置。客户端消息、当前配置示例和部署条件见[测试协议](docs/test-jev-client-protocol.md)。测试必须使用独立模拟器实例池。

需要 Python 3.11+。模拟器必须设置为 **1920×1080 横屏、DPI 240**，并开启 ADB 本地连接。

新电脑可以让 AI 读取根目录 [agent.md](agent.md)，按指南完成安装、配置和预检。

## 安装

clone 后在项目根目录执行。已有虚拟环境或配置文件会保留。

```powershell
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
    python -m venv .venv
}
.\.venv\Scripts\python.exe -m pip install -e ".[test,login-service]"
if (-not (Test-Path .\.env)) {
    Copy-Item .\.env.example .\.env
}
```

## 配置

| 位置 | 需要填写的内容 |
| --- | --- |
| `config.example.json` | 服务共用的完整日常任务配置；保留现有任务和资源引用，屏幕尺寸保持 1920×1080，无需复制本地任务配置 |
| 根目录 `.env` | `APP_ENV=test`、共用的 Cloudflare Token/account、`CLOUDFLARE_KV_NAMESPACE_ID_TEST`，以及雷电控制台路径和测试专用实例池等机器参数 |
| Cloudflare KV | `hyrz` 与 `hyrz-test` 两个 namespace 各自保存普通变量名的纯文本配置，例如 `REDIS_QUEUE_KEY`、`OSS_KEY_PREFIX` 和 `MULTIMODAL_ROUTING_COUNTER_KEY`。字段见[配置表](docs/test-jev-client-protocol.md#cloudflare-配置) |

Cloudflare Token 需要目标账户的 **Workers KV Storage → Read** 权限，列出 key 和批量读取均须允许。`APP_ENV` 只能是 `prod` 或 `test`，省略时为 `prod`；测试工作区须显式设置 `test`。prod 选择 `CLOUDFLARE_KV_NAMESPACE_ID_PROD`，兼容旧 `CLOUDFLARE_KV_NAMESPACE_ID`；test 必须提供 `CLOUDFLARE_KV_NAMESPACE_ID_TEST`。启动只读取选定 namespace，全部读取成功才发布配置，修改后需重启。Redis、OSS、数据库和隔离路径不从本地旧配置回退。

OpenAI 和 DeepSeek 由 Cloudflare 配置。每个渠道的 `*_API_KEY` 可使用 JSON 字符串数组，兼容旧单 key，按每组 model + key 共用 Redis 计数器轮询。`*_ENABLED=false` 关闭渠道。管理员可在 `NarutoLoginClient` 的「大模型渠道」页面编辑并测试，网站后端 Token 另需 KV 写权限。具体配置和升级顺序见[多模态网关说明](naruto_daily/llm/README.md#配置)。

扫码服务还需配置 OSS、雷电控制台路径和实例池，见[扫码服务说明](naruto_daily/login_service/README.md)。服务按分配到的实例覆盖任务配置中的 ADB 路径和 `serial`。

登录统一使用扫码授权。`tasks.login` 点击“开始游戏”后检查“当前账号已在其他设备登录”提示，出现时点“确定”，然后等待 15 秒加载。清理登录弹窗后检查“我回来了”。如果出现回归礼包，领取礼物并选择第一个忍者，确认绿色勾出现后再点“确定选择”。随后返回主界面。直接执行 `python -m naruto_daily.cli run login --config config.example.json` 或 `run all` 前，需要先完成扫码并停留在“开始游戏”页面。

如果仍使用旧版 `config.local.json` 或其他自定义任务配置，请将 `tasks.login` 替换为当前示例中的登录收尾动作。顶层 `tap`、`swipe`、`back`、`optional_template_tap`、`authorize_account` 和 `finish_login_authorization` 已移除，旧配置会明确报错。ADB 路径、设备编号和其他自定义任务设置按需保留。

登录后依次处理公告和领取按钮，再检查通用关闭按钮；未发现关闭按钮时，使用本地图片模板识别“组织争霸赛”弹窗。确认弹窗仍在后，点击底部空白位置 `(1220,975)` 关闭，继续原有主界面检查。未识别到该弹窗时沿用原流程；此规则仅在登录收尾的 `return_to_main.dismiss_popup` 中配置。

### 战斗区域点击

丰饶之间通过 `run_battle_without_first_skill` 使用普通 ADB 命令并发点击二技能、大招、普攻，按配置中的点击间隔执行，默认不额外等待，每 30 秒暂停检查。秘境探险和决斗场在兼容的雷电设备上优先使用高速 ADB 点击通道；秘境通过 `run_battle(..., prefer_fast_taps=True)` 点击一技能、二技能、大招、普攻，每 18 秒暂停检查。丰饶和秘境使用各自配置中的坐标，保留原有战前检查和结束判断。共享配置保持原来的四按钮结构，不需要新增配置。

丰饶之间从进入战斗模块开始单独计时，最多 180 秒，截图、模型识别和重试等待均计入这段时间。到时先停止并等待全部战斗点击退出，跳过战后结算，由原有的下一步回主界面动作恢复，再继续后续任务。正常结束仍执行原结算流程；整次日常先到总时限、ADB 故障或配置错误仍停止任务。局部计时不会重置日常总时限，也不需要修改旧配置。

丰饶普通连点显式连接 `127.0.0.1:5037`，连接失败时阻止 ADB 命令自行启动另一份服务。本批全部点击返回后，主线程用 socket 检查 5037：能连接就跳过失败点击，进入下一批；不能连接才启动一次服务。Windows 的不同任务进程通过具名互斥锁串行检查和启动，避免同时拉起服务。失败点击不重放、不计入成功次数，检查和启动耗时仍计入原 180 秒及日常总时限。设备离线、未授权、普通命令错误或服务启动失败仍停止任务；其他任务的点击路径保持原行为。

决斗场提供独立函数 `naruto_daily.battle.run_duel_battle(client, battle, ...)`。调用方完成入场并传入适用于决斗场的结算识别配置后，该函数将按钮列表替换为以下六个区域的点击位置；字母仅用于对应截图中的区域，不会发送键盘信号。I 对应二技能，不包含一技能 J。

| 截图区域 | 操作 | 1920×1080 点击坐标 |
| --- | --- | --- |
| E | 秘卷 | `(1730,445)` |
| R | 通灵 | `(1680,260)` |
| I | 二技能 | `(1530,750)` |
| K | 普攻 | `(1715,885)` |
| 空格 | 替身 | `(1300,965)` |
| L | 大招 | `(1730,650)` |

高速通道使用持续 ADB 连接，各按钮使用独立触点同步按下、短暂保持后抬起。秘境和决斗场目标每个按钮每秒 20 次；配置了更长点击间隔时遵守该间隔。每轮确认抬起后才发送下一轮，不积压待发批次。截图和模型检查期间只停止发送点击，保持连接；继续战斗时复用原连接。通道只在战前检查通过后的首次实际点击时打开，按下前重新检查任务时限和结算检查边界，战斗结束或异常退出时释放触点并关闭连接。决斗场使用上述六个按钮（含替身），通灵坐标向左偏移以避开大厅入口；分辨率不为 1920×1080 时停止。

高速通道预检设备名、触点数量、1920×1080 坐标范围、写权限和 Android 事件格式；预检不兼容时沿用原有的多线程 ADB 坐标点击。发送后发生通道错误则停止，不补发同一批次。秘境和决斗场共用通道管理和战斗循环，支持 `model`、`end_detector`、`before_attack` 和 `check_interval_seconds`，不会修改传入的战斗配置。调用方仍需确保在战斗画面启用循环，坐标点击本身不识别场景。

扫码客户端通过 `userOptions.mainTask: "arena_weekly"` 选择决斗场周胜，省略或选择 `daily` 时沿用完整日常。周胜复用扫码登录收尾和弹窗清理，随后执行 `config.example.json` 中独立的 `tasks.arena_weekly`：按固定坐标点击主界面设置按钮，不依赖该按钮模板；确认进入设置页后再点击高级设置，在两列选项之间的空白区域向上滑动 10 次滚到底部（`scroll_swipes` 可配置为 1 到 20 次）；定位“决斗场只匹配玩家”，仅在已勾选时点击取消，并重新截图确认未勾选。随后调用现有回主界面模块，确认回到主界面后先在主场景安全区域向右滑动 5 次，归位到最左侧，再从该位置开始搜索，最多向左滑动 15 次。每个搜索位置只调用一次常规生成模型，根据当前截图定位决斗场入口。模型确认入口并返回有效坐标时，通过 ADB 直接点击。未确认入口或未返回有效坐标时，继续向左滑动搜索。进入决斗场后，每隔 3 秒截图一次，用 OpenCV 在同一张图的下半屏识别称号和赛季段位弹窗的“下一步”、“确定”或“继续”。识别到任一按钮就点击，并将未识别轮数清零。连续两轮都找不到这三个按钮后，开始识别忍术对战入口。每次识别和点击前复查都先查“升段奖励”，识别到就点击奖励并重新截图。没有奖励弹窗时，连续两帧确认忍术对战图标后点击，再等“好友切磋”标记出现后开始战斗。滑动次数用尽仍未找到入口，或入场失败时，停止本次任务。

第一次调用决斗场六区战斗模块时开始独立计时 40 分钟；准备页面耗时不占用这 40 分钟。进入后持续运行该模块，到时正常结束本次任务，父进程立即终止执行子进程并关闭、释放实例，常驻 worker 继续领取其他任务。该定时结束不经过失败保留现场的 60 秒等待。更新时需同时保留新版 `config.example.json`、`assets/arena_title_next.png`、`assets/arena_title_confirm.png`、`assets/arena_title_continue.png`、`assets/arena_rank_reward.png`、`assets/arena_ninjutsu_battle.png`、`assets/arena_friendly_match.png`，以及新增的 `assets/main_settings.png`、`assets/settings_advanced_tab.png`、`assets/arena_players_only_label.png`、`assets/settings_checkbox_checked.png`、`assets/settings_checkbox_unchecked.png`，并重启常驻 worker。

## 启动

完成配置后，双击唯一启动入口 [启动扫码服务.cmd](启动扫码服务.cmd)。它运行常驻 Redis worker，生成并上传二维码，扫码后执行日常；按 `Ctrl+C` 停止。服务默认是 `mock`，真实运行需设置 `EMULATOR_DRIVER=ldplayer`。

奖励列表使用本地 OpenCV 识别卡片内部起点，每次左拖 450 像素、持续 600 毫秒。前后截图确认实际移动后才计入成功次数，默认最多成功滑动 20 次；未移动会换起点重试，不占用这 20 次。日志分别记录尝试次数、实际位移和成功次数。无法确认位移或多个内部起点都不响应时暂停滑动，日常服务继续在原任务总时限内观察。

完整日常和登录后的日常在生存挑战之后、秘境探险之前执行小队突袭。从奖励卡片进入，卡片显示“已完成”时跳过。准备页用本地模板读取「今日可收益次数」。读到 `0/2` 就结束，读到 `1/2` 或 `2/2` 就检查四倍奖励，勾选时先取消并复查，再点「匹配」或「扫荡」。遇到四倍奖励弹窗只点「继续出战」。

出战后，普通多模态模型看截图判断三种状态。战斗中已开自动就等待，未开就直接点一次左侧「自动」的固定坐标 `(45, 330)`，未进战斗就回查次数。后续截图回到准备页时，直接用本地模板读取次数。次数减少且仍有剩余时进入下一轮。如果点击没生效，要等一轮，再次确认次数相同才重试。

旧配置可以不包含 `squad_assault`。使用新版配置时，也可运行 `python -m naruto_daily.cli run squad_assault --config config.example.json` 单独执行。

### 十尾人柱力团队副本

团队副本、日常任务和决斗场周胜三选一。团队副本目前只开放十尾人柱力。扫码后清理弹窗并回到主页，随后只执行团本。命令行的 `run all` 和 `run login` 均不会打团本。

扫码任务使用 `"userOptions": {"mainTask": "team_raid", "teamRaidMode": "ten_tails"}`。选了团队副本但省略 `teamRaidMode` 时自动选十尾人柱力。给日常或周胜附加 `teamRaidMode` 会被拒绝。扫码服务不接受练习模式。

本地运行前确认已登录，`adb_path` 和设备指向要操作的模拟器。只支持 1920×1080 横屏，使用当前忍者。旧配置需要从示例复制 `tasks.ten_tails`。

| 用途 | 命令 |
| --- | --- |
| 正式挑战或续打 | `python -m naruto_daily.cli run ten_tails --config config.example.json` |
| 无奖励练习 | `python -m naruto_daily.cli run ten_tails --practice --config config.example.json` |
| 只检查任务，不发送游戏输入 | `python -m naruto_daily.cli run ten_tails --dry-run --config config.example.json` |

1. 正式任务首次挑战核对副本、剩余挑战券和扣 1 张券的提示。已经开启的挑战直接续打。无可用券且没有未完成的挑战，或游戏提示无奖励时，返回主页。练习只接受无奖励提示。
2. 只点组队大厅的「匹配」，进房后等团长发起准备，确认使用当前忍者。不创建或解散队伍，不点招募列表的「加入」。识别到「抖音搜」「抖音看」等已知引流字样立即退队。满员等 15 秒或进房等 30 秒仍未发起准备，就退出重新匹配。准备中断回到房间后重新计时，同一房间连续 3 次准备中断就换房。大厅排队不计入房内等待时间。
3. 战斗中按小地图和门上的箭头移动。个人阵亡回营地后继续赶路。出现十字奉火提示时暂停攻击，尝试靠近卷轴。确认通关后正式任务领取挑战奖励，返回主页结束。
4. 匹配期间换房不单独计重试次数。再次匹配到本次已排除的房间，直接退队。匹配超时、被移出团队、确认整队失败或提前回到大厅时，按配置重试。正式重试只续打标有「正在挑战中」的副本，绝不再次确认扣券。通关后的领奖异常不重开，陌生弹窗不确认。
5. 每轮匹配上限 `match_wait_seconds` 为 30 到 600 秒，示例为 360 秒。排队和换房共用这个上限。`max_retries` 分别限制组队重试和战斗重试，默认各 2 次。比如开战前已重试两次，进场后全团失败，仍可重新匹配。任何一类失败超过上限就停止，设为 0 可关闭重试。每轮开始前需至少剩下匹配时间加 18 分钟。所有尝试共享任务截止时间。重试用尽或无法安全继续时报告失败，已消耗的券能否返还由游戏决定。

[佩恩入侵](naruto_team_raid/pain/)、[忍界大战](naruto_team_raid/shinobi_war/)、[尾兽战场](naruto_team_raid/tailed_beasts/)和[轮墓边狱](naruto_team_raid/limbo/)仍在实测。它们的识别和战斗代码独立存放，未加入扫码选项、日常或周胜。

团本按需取图。有 E 盘时，当前画面临时写入 `E:\NarutoDailyADB\replays\team-raids-live`，从文件读取后自动清除。不同任务使用独立文件。没有 E 盘时只处理当前画面，其他盘不留图。正式任务不保存整场录像。

进房和换人时会尝试用 Windows 自带的中文文字识别查找代打、加群等招揽信息。只读取队名和昵称区域，不上传截图，不在日志中记录识别出的名字。系统没有中文识别组件时，仍检查已知广告字样和开团等待时间。陌生写法可能漏判。

匹配等待和战斗时优先使用雷电 9 自带的截图接口，需要 64 位 Windows 和雷电目录下的 `adb.exe`。脚本会核对实例序列号和分辨率。黑屏、画面卡住或取图中断时，用 ADB 重新获取 PNG。已正常出图的通道中断后，下次取图会重新连接。若首帧就取不到，本阶段继续用 ADB。确认消耗挑战券、退队弹窗和领奖仍用普通 ADB 截图。

### 其他主界面操作

`main_menu_tap` 用 `main_menu` 指定入口，按固定坐标点击。旧配置中的 `multimodal` 字段仍可加载。回到主界面时由普通多模态模型确认页面。

- 点击一级装备入口后，普通多模态模型看截图，判断二级菜单是否展开。确认后点击二级「装备」的固定坐标，随后由装备升级流程读取装备总览。第一次没看到菜单就原位补点一级入口一次，再次没看到就停止。
- 点击活动入口后，由具体活动流程查找下一项，例如「一乐外卖」。
- 点击奖励入口后检查每日任务卡片。未看到卡片时点一次「每日任务」并等待。卡片出现后继续，超时则停止。

启动前可查看实例池配置和占用，不执行游戏任务或模型请求：

```powershell
.\.venv\Scripts\python.exe -m naruto_daily.login_service.pool_admin list
```

该命令仍需读取 Cloudflare KV，并要求服务配置完整。每个实例的分辨率和 DPI 要单独核对；首次资源下载、回归活动和额外引导需先手动完成。

详细安装与验收见 [agent.md](agent.md)，扫码实例池和服务参数见[扫码服务说明](naruto_daily/login_service/README.md)。请仅用于个人研究和界面自动化测试，并了解游戏规则与账号风险。
