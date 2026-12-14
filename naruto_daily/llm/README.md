# 多模态网关路由

日常任务所有需要模型的判断都通过普通多模态网关完成。截图、候选状态和导航工具请求使用同一套渠道、Redis 轮询计数器和超时规则。模板识别继续在本地执行。d3-nano 只用于离线评估。

## 截图判断

固定选项的场景把候选标签随截图发给模型。响应需要给出本次候选中的一个标签，程序按标签取回预先定义的状态或目标编号。标签无效时，识别报错，业务流程按已有规则处理。各场景的候选见 [scene_choices.py](scene_choices.py)。

文字、数字、按钮坐标和毒风导航等场景使用各自的提示词，业务流程校验结果后执行动作。提示词见 [prompts.py](prompts.py)。

| 选择场景 | 判断内容 |
| --- | --- |
| 主界面确认 | 检查玩家信息、资源栏和底部功能栏，判断当前前景是否为主界面 |
| 战斗是否结束、丰饶结算前景 | 已结束、进行中和未知等有限状态；未知时保持停止点击并重新观察 |
| 秘境结算兜底 | 每 10 轮未回房时识别一次奖励弹层、失败结算、无遮挡的房间或未知；识别奖励时允许标题被战斗倒计时遮挡 |
| 装备材料动作、弹层类型、所选装备能否进阶 | 固定操作枚举及 6 个装备槽位 |
| 一乐外卖 | 先判断是否有免费外卖或奖励弹层。确认仍可领后，用新截图核对标签、盒子和感叹号。每次只点一个未领取的盒子，未知页面停手 |

装备、活动和奖励入口均按固定坐标点击。只有点完一级装备入口后会调用普通多模态模型，确认二级菜单已经展开。第一次未确认就补点一级入口一次，再次未确认则停止。确认后点击二级装备的固定坐标，接着由装备升级流程读取总览。活动入口点击后由具体活动流程查找下一项，奖励入口点击后沿用每日任务卡片检查。

小队突袭先在准备页用本地识别检查可收益次数、四倍奖励和匹配或扫荡按钮。出战后由普通多模态模型区分「自动已开」「战斗中自动未开」「未进入战斗」。已开时等待，未开时直接点一次固定坐标 `(45, 330)` 开启自动，未进入战斗则回查准备页次数。

读取昵称、券数、重置次数、装备数值和副本名称，也使用普通多模态网关。任务子进程继承父进程解析好的渠道配置，修改配置后需重启 worker。

秘境结算按外层轮次计数，同轮的模板补查不重复计数；第 10、20、30…轮仍未回房才启用兜底，新截图本地已确认房间、大厅或忍者选择页则直接按原流程处理。模型确认奖励或失败时使用原有空白坐标关闭，确认房间则结束结算；未知仅继续观察，不立即再次调用。每次 worker 接口重试都重新截图并先跑本地检查，模型响应后也重新检查本地页面，避免请求期间已经回房还点奖励。重试与等待继续共用原任务截止时间。

## 手动对测

在项目根目录运行以下命令。脚本把仓库内的测试截图发给日常任务当前配置的模型，并用各场景的提示词核对答案。

```powershell
.\.venv\Scripts\python.exe -m naruto_daily.llm.comparison.run_local gateway
```

如果本机保留了 `comparison/.data/live/` 下的实拍截图，也会复测对应的题。缺图的本机题会列为跳过。逐题结果保存在 `comparison/.data/gateway.json`。

## 配置

在选定 Cloudflare namespace 中配置 OpenAI、DeepSeek 的 key 列表、模型名、启停状态，以及 Redis 和路由计数器。以下为云端示例，每行对应一项 KV，示例 key 需替换为真实值：

```dotenv
DEEPSEEK_API_KEY=["your-deepseek-key-1","your-deepseek-key-2"]
DEEPSEEK_MODEL=your-multimodal-model
DEEPSEEK_ENABLED=true
OPENAI_API_KEY=[]
OPENAI_MODEL=
OPENAI_ENABLED=false
REDIS_URL=redis://127.0.0.1:6379/0
MULTIMODAL_ROUTING_COUNTER_KEY=naruto:multimodal-test-jev:route:sequence
```

| 渠道 | 固定基础地址 | 密钥变量 | 模型变量 |
| --- | --- | --- | --- |
| DeepSeek 官方 | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` | `DEEPSEEK_MODEL` |
| OpenAI 官方 | `https://api.openai.com/v1` | `OPENAI_API_KEY` | `OPENAI_MODEL` |

`*_API_KEY` 支持 JSON 字符串数组，也兼容原有纯文本单 key。每个渠道最多 20 个 key，每个 key 最长 512 个字符；列表元素不能为空或含控制字符。模型名最长 200 个字符。OpenAI、DeepSeek 的 `*_ENABLED` 使用 `true` / `false`；未设置时保留原行为，有 key 就启用。设置 `false` 后跳过整个渠道；空列表或空 key 也不参与轮询。每个 key 与该渠道的同一模型配成一项，按列表顺序轮询。

OpenAI 沿用项目的 Chat Completions 协议，需要配置支持图片输入及所需工具调用的模型；连通性测试只证明基本请求可达，不保证所有任务能力。请求参数依据 [OpenAI 官方接口文档](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)，OpenAI 路由将 `max_tokens` 转换为 `max_completion_tokens`，去掉 DeepSeek 的 `thinking` 和通用请求中的 `reasoning_effort`，避免向不支持这些参数的模型发送它们。

DeepSeek 使用 `/chat/completions`，地址依据[官方 API 文档](https://api-docs.deepseek.com/)。模型名是独立配置项，示例名称可按该渠道提供的多模态模型修改。

DeepSeek 官方不支持在思考模式下强制或指定工具，详见[请求参数文档](https://api-docs.deepseek.com/api/create-chat-completion)。路由层仅对该渠道此类导航请求关闭思考模式，保留工具约束；普通图片识别沿用原参数，重试切到其他兼容渠道时不会继承 DeepSeek 官方参数适配。

启动时验证配置格式，并按启停状态和 key 列表确定有效项，不请求上游验证 key、模型或额度。有效渠道必须填写模型名；没有有效渠道或缺少 `REDIS_URL` 时明确报配置错误。只配置一个 key 也正常参与 Redis 计数。

DeepSeek、Redis 和路由计数器使用所选 namespace 中的同名 KV key，不回退到本地 `.env`。根目录 `.env` 还需配置 `APP_ENV`、`CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ACCOUNT_ID` 和对应的 `CLOUDFLARE_KV_NAMESPACE_ID_PROD` / `CLOUDFLARE_KV_NAMESPACE_ID_TEST`，详见[项目配置说明](../../README.md)与[完整字段表](../../docs/test-jev-client-protocol.md#cloudflare-配置)。

服务启动只拉取一次所选 KV namespace，读取全部成功后初始化网关。有效渠道列表在本次启动中固定，修改配置后重启服务；任务子进程继承父进程的 `APP_ENV`、模型配置、已解析 `REDIS_URL` 和 `MULTIMODAL_ROUTING_COUNTER_KEY`，不重复拉取云端。普通脚本访问模型也使用相同的启动加载流程。

DeepSeek 和 OpenAI 配置使用上表中的变量，key 留空即不参与轮询。任务 JSON 的 `multimodal` 只需保留 `timeout_seconds` 和 `max_calls`，请删除旧的 URL、模型占位符；它们不再决定实际路由，也不再通过旧配置自动补齐。

`NarutoLoginClient` 的管理员菜单只管理 OpenAI 和 DeepSeek：查看当前环境、编辑模型及 key 列表、启停渠道、逐个 key 测试连通性。页面只显示已存 key 的脱敏摘要，可保留、替换、删除或新增；测试当前填写的值不会保存配置，也不会消耗 Redis 路由计数。保存写入当前网站环境的 namespace，等待 KV 同步后重启 worker 生效；已经运行的子进程继续使用旧快照。

升级顺序：先部署支持列表的 worker 和 client，再通过管理页保存列表并重启 worker。旧版 worker 不认识 JSON key 列表，不能先把正在使用的单 key 改成 JSON。初始 OpenAI 配置为 `OPENAI_API_KEY=[]`、空 `OPENAI_MODEL`、`OPENAI_ENABLED=false`，填写真实 key 与模型、测试通过后再启用。

## 请求流程

1. 启动时按预定义顺序筛选启用渠道，将每个渠道的 key 列表展开成独立轮询项，冻结有效列表和配置。
2. 每次生成模型的实际 HTTP 尝试前，对所选 namespace 的 `MULTIMODAL_ROUTING_COUNTER_KEY` 执行原子 `INCR`。当前测试值为 `naruto:multimodal-test-jev:route:sequence`，代码不固定 key 或追加后缀；缺少该配置时停止初始化。
3. 用返回值对有效 `model + key` 项数取模，作为有效列表的下标，同时替换 URL、Authorization 和请求体中的 `model`。
4. 请求成功返回；非 200 或网络异常按现有规则等待并重试，下一次尝试再次 `INCR`。图片重试仍重新截图，导航历史和已执行的工具动作保留。

计数器不存在时 Redis 从 0 增加到 1，按有效列表长度取模选择下标；仅一个有效渠道时，下标始终为 0。已有计数器继续累计，不在服务启动时清零，也不设置过期时间。多个进程共用同一 Redis URL、数据库和 key；它们应部署一致的渠道配置。并发情况下其他请求也会消耗序号，因此单个请求的相邻重试不保证切换到另一渠道。

Redis 操作失败会记录 `error_kind=redis_routing`，在原有请求预算内重试；不会回退到进程内计数或绕过路由发送 HTTP。有效列表不会因一次请求失败而动态剔除渠道。日常任务只接受 HTTP 200，其他状态和网络错误每隔 10 秒重试，单次请求上限 30 秒，所有请求共用任务截止时间；独立调用最多额外重试 3 次。

每次路由选择（包括重试）的日志显示渠道名、完整请求 URL、模型名、序号和有效渠道数量，不输出密钥和 Redis 凭据。这类日志仅输出到 Python 后台诊断日志，不转发为客户端日志事件，也不写入客户端读取的 Redis 日志流。
