# 在本机测试 Laya 识图

服务读取项目原有的 JEV 截图、场景说明和候选项。在同一个 GPU 进程内，Qwen3.5-0.8B 提取图像和文字特征，Vega-U 根据这些特征给候选项打分。两份权重都从本地读取。为了让 6 GB 显卡只加载一份基座，服务直接调用 Laya 使用的 `vegaml._vision.VegaVision`。

## 运行

在项目根目录启动服务。

```powershell
.\.venv\Scripts\python.exe -m naruto_daily.llm.laya_local.serve
```

另开一个 PowerShell，在项目根目录用历史 JEV 自动按钮题回放小队突袭的四张截图。现行日常使用普通多模态模型识别三种战斗状态。

```powershell
.\.venv\Scripts\python.exe -m naruto_daily.llm.laya_local.replay
Invoke-RestMethod http://127.0.0.1:18765/health
```

`/v1/systemone` 只监听本机，接收带内嵌 PNG 的选择题。`/health` 返回加载耗时、已处理的请求数和 PyTorch 测得的显存峰值，单位为 MiB。回放的耗时从发出本地 HTTP 请求算到收到答案，不含截屏和请求前的缩图。回放只打印判断。前台运行时，按 Ctrl+C 可结束服务。

## RTX 3050 6 GB 实测

Windows，驱动 616.56，截图原图均为 1920×1080。沿用项目的 JEV 缩图逻辑后，模型接口收到 1568×882。未针对火影训练。两种运行方式分别启动和测量。

| 运行方式 | 首张耗时 | 预热后单张耗时 | PyTorch 实际分配峰值 |
| --- | ---: | ---: | ---: |
| 本目录的单基座 BF16 服务 | 1.46 秒 | 0.598 秒（8 次中位数） | 2030 MiB |
| Laya 官方 `Agent.predict(image=...)` 默认精度 | 15.88 秒（含首次加载视觉模型） | 12.18–12.60 秒（其余 3 张） | 5178 MiB |

单基座服务加载模型用时 6.24 秒，加载后占 1721 MiB，分配器预留峰值为 2166 MiB。服务与桌面合计占用显存的采样峰值为 4413 MiB。当前 Windows 环境使用 PyTorch 自带的算子。

四张图分别是小队突袭战斗页、准备页、主界面和奖励页。两种方式都把“战斗中且自动按钮可见”排在第一，只有战斗页的标签选对了。单基座服务回放三轮，12 次全部拒答。官方接口在战斗图上允许自动处理，另外三张要求复核。这些结果记录的是回放脚本在旧题上的表现。

两种入口的读题方式也有差别。单基座服务把原题的完整场景说明和截图一起送入视觉后端。官方接口一次接收图片和题目，测试把场景文字放在题目说明里，该说明受 SDK 的长度限制。

## 重建环境

本机使用项目根目录的 `.venv`。在装有 NVIDIA 驱动的 Windows 上，从项目根目录执行以下命令。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128
& $py -m pip install laya==0.5.12 vegaml==0.20.8 transformers==5.19.0
$models = 'naruto_daily/llm/laya_local/.data/models'
$hf = '.\.venv\Scripts\hf.exe'
& $hf download nandakishorm/vega-U --revision 0086015d15fcb924d8d734deaecefa85dec5457e --local-dir "$models/vega-U" --include config.json engine.safetensors port.safetensors stats.npz vega_config.json
& $hf download Qwen/Qwen3.5-0.8B --revision 2fc06364715b967f1860aea9cf38778875588b17 --local-dir "$models/Qwen3.5-0.8B" --include '*.safetensors' '*.safetensors.index.json' '*.json' '*.txt' '*.jinja' LICENSE
```

Vega-U 的根目录对应 Qwen3.5-0.8B。这组参数用于未经火影截图微调的模型。[Vega-U 模型说明](https://huggingface.co/nandakishorm/vega-U)
