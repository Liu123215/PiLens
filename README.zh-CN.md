# PiLens

## 一键安装完整工作台

推荐 Raspberry Pi 5 8GB、官方 Raspberry Pi OS 64 位桌面版 Trixie，预留至少 20 GiB。完整安装要求 ARM64、桌面用户会话，且项目位于 `~/PiLens`；若目录已存在，先核对现有项目再续装。用普通桌面账户打开终端，联网执行一次。请先阅读安装脚本和 [Gemma 使用条款](https://ai.google.dev/gemma/terms)，按提示输入 sudo 密码。

```bash
sudo apt-get update && sudo apt-get install -y git && cd "$HOME" && git clone --depth 1 --branch main https://github.com/Liu123215/PiLens.git PiLens && bash "$HOME/PiLens/install.sh" --full
```

自动安装 PiLens、[个人工作台](https://github.com/Liu123215/raspberry-pi-workbench)、YOLO26n、Gemma 4 E4B、SenseVoice、朗读和隔离 Python。为当前用户配置风扇、缓存、系统更新和电源操作的受限 sudo 助手。安装脚本启用 PiLens 用户服务，并由它拉起 Gemma 服务；管理页只监听本机。只需基础视觉功能时保留原命令 `bash install.sh`。

- 双击桌面「PiLens 管理助手」，或运行 `~/pilens-pair` 并在 http://127.0.0.1:8766/manage 输入一次性配对码。试问「设备权限」「风扇现在多少转」。参阅 [中文指南](guide.html)。
- 中断后运行 `cd ~/PiLens && bash install.sh --full`。已有配置会保留；模型配置冲突时完整安装会在软件包下载、模型下载或服务变更前停止，先核对提示，不会覆盖现有配置。模型支持断点续传与 SHA-256 校验。已下载完整且通过校验的临时文件可直接复用，普通传输中断会保留临时文件供续传；若完整临时文件校验失败或curl 报告续传范围不受支持（错误 33），安装脚本只清除该临时 `.part` 文件并停止，重新运行即可重新下载。已存在但校验失败的正式模型文件保留不动，需手动核对。可用 HF_ENDPOINT 指定可信镜像，软件包使用当前系统源。完成后日常推理可离线。
- 自检运行 `cd ~/PiLens && bash install.sh --check`。安装前接好摄像头。SSH、Connect 账户绑定与个人备份恢复需单独处理。

**本地管理助手** · [配置 Gemma 和个人工作台](LOCAL-GEMMA.md) · 访问 `/manage`，可对话查设备、排障和确认风扇调速。完整安装会配置模型和配套服务。

[English](README.md) · **简体中文**　|　[Wiki 首页](https://github.com/Liu123215/PiLens/wiki) · [快速上手](https://github.com/Liu123215/PiLens/wiki/Getting-started) · [模型配置](https://github.com/Liu123215/PiLens/wiki/Configuration) · [故障排查](https://github.com/Liu123215/PiLens/wiki/Troubleshooting) · [接口与测试](https://github.com/Liu123215/PiLens/wiki/Reference)

PiLens 把树莓派和摄像头变成一个本地视觉工作台。打开浏览器，就能看实时画面、用 YOLO 识别物品、保存 JPEG 照片，或把物品出现的记录导出为 CSV。界面使用中文，[Wiki 首页](https://github.com/Liu123215/PiLens/wiki) 提供中英文按钮对照。

## 从这里开始

- **树莓派实机：** 按 [在树莓派上运行](#在树莓派上运行) 连接摄像头并进行检测。
- **固定数据预览：** 选择 **Code → Download ZIP**，解压后在电脑浏览器中打开 [index.html](index.html)。无需树莓派、摄像头或模型。将置信度从 **45%** 调至 **65%**：手机的模拟得分为 62%，因此消失；键盘和杯子保留。
- **Rover 仿真：** [PiLens Rover](robot/README.md) 提供司机控制台、仿真车辆、AI 副驾、任务编排、激光建图与回放。使用 Python 3.10+ 运行 `python3 -m robot.station --open`；无需相机、电机或另行下载聊天模型。[使用与研究报告](robot/RESEARCH.md) · [全套设施材料清单与预算](robot/BOM.md)。

## 历史实测基线与当前完整安装目标

| 项目 | 已记录的实测配置 |
| --- | --- |
| 硬件与摄像头 | 树莓派 5，CSI OV5647 |
| 画面与识别 | 640 × 480 JPEG；YOLO26n，推理尺寸 320 |
| 早期功能 smoke test 助手 | Python 3.13；llama.cpp + Qwen3.5-2B |
| 当前完整安装目标 | Raspberry Pi OS 64 位桌面版 Trixie；LiteRT-LM 0.21.0 + Gemma 4 E4B；YOLO26n |

下方实机测试是功能 smoke test，不含识别准确率评测和全新系统安装验证。完整安装仍需在真正全新的实机系统上验证。页面 FPS 统计浏览器完成画面刷新的频率，不是 YOLO 单独推理 FPS；帧 API 吞吐量、延迟是不同指标，跨模型、负载或图像尺寸比较时应控制测试条件。

## 安全与数据

视觉工作台无用户登录；管理页 `/manage` 的操作需一次性配对码（5 分钟有效，输错也会失效），配对会话最长 8 小时，新的成功配对会终止上一会话。设备修改需确认；系统安装更新、重启、关机还需输入指定确认文字。两个页面均只监听本机，远程访问使用下方 SSH 隧道。摄像头画面在树莓派和连接的浏览器之间传输；保存画面或导出 CSV 时由浏览器下载。视觉助手的文字发送到配置的模型服务；配对管理页可把用户明确选择的图片发送给本机 Gemma 服务。勿暴露页面或分享配对码。

## 画面和指令如何处理

```mermaid
flowchart LR
    Cam["CSI 或 USB 摄像头"] -->|画面| Pi["树莓派上的 PiLens"]
    Pi -->|画面| Y["CPU 上的 YOLO"]
    Y -->|检测框| Pi
    Pi -->|JPEG 和检测框| UI["浏览器"]
    UI -->|按钮操作或文字指令| Pi
    Pi -.->|仅发送文字| L["可选的本地语言模型"]
    L -.->|工具名称| Pi
```

摄像头画面在树莓派和连接的浏览器之间传输。浏览器负责绘制检测框和下载文件。视觉助手根据文字指令选择识别、拍照或查询设备状态，Gemma 模式还可回答文字问题。管理页另有受限设备工具与确认流程。**不安装语言模型也能直接使用这些基础功能。**

## 在树莓派上运行

以下为基础视觉安装，不会自动部署 Gemma、个人工作台或离线语音。准备 64 位 Raspberry Pi OS、Git、可用的软件源和网络连接。先关闭其他占用摄像头的应用。使用 CSI 排线摄像头时，先运行 `rpicam-hello --list-cameras`，确认系统能列出摄像头。

```bash
git clone https://github.com/Liu123215/PiLens.git
cd PiLens
bash install.sh
```

[安装脚本](install.sh) 使用 `sudo` 安装系统依赖，创建 `.venv` 虚拟环境，安装 Python 包并下载 YOLO26n 权重。如果没有 `settings.env`，脚本会从[示例配置](settings.env.example)复制一份。使用 USB 摄像头时，先在 `settings.env` 中取消 `PI_USB=0` 的注释，按实际设备修改编号。

```bash
bash start.sh
```

在树莓派上访问 <http://127.0.0.1:8766/>。**摄像头默认待机**；点击「启动摄像头」开启预览，或点击「识别一次」单次采集。连续检测默认勾选，但只有启动预览才会连续运行。第一次识别需要加载模型。用完后点击「停止摄像头」释放设备，在服务终端按 `Ctrl+C` 退出。

### 启动检查与快速排查

成功启动后，点击「启动摄像头」显示摄像头画面；预览开启时默认连续检测，检测到目标时显示框和置信度。首次识别需要加载模型。

| 情况 | 先检查 |
| --- | --- |
| 摄像头未识别 | 关闭其他占用摄像头的应用；CSI 摄像头先运行 `rpicam-hello --list-cameras`。USB 摄像头检查 `PI_USB` 编号。 |
| 权重下载失败 | 检查网络与安装脚本输出，再重试下载。 |
| 8766 端口被占用 | 检查树莓派上的服务和终端日志，停止占用该端口的其他服务后重试。 |
| SSH 隧道无法访问 | 检查用户名、主机名、隧道是否保持连接及两端端口 8766，再访问本机地址。 |

更多步骤见 [Wiki 故障排查](https://github.com/Liu123215/PiLens/wiki/Troubleshooting)。

### 从另一台电脑访问

如果树莓派不接显示器，启动时改用 `PI_HEADLESS=1 bash start.sh`。在另一台电脑上打开终端，将 `USER` 和 `PI_HOST` 分别替换为树莓派的 SSH 用户名和主机名或 IP，运行以下命令并保持连接。

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 USER@PI_HOST
```

在这台电脑上访问 <http://127.0.0.1:8766/>。视觉工作台无用户登录，请保留本机监听，隧道两端使用端口 8766。需要管理时，在树莓派 SSH 终端生成配对码，经同一隧道访问 `/manage`。

## 第一次使用

| 想做什么 | 怎么操作 | 会看到什么 |
| --- | --- | --- |
| 只识别一帧 | 关闭「连续检测」，点击「识别一次」 | 新画面中的类别和置信度。阈值可在 10%–95% 之间调节。 |
| 保存当前画面 | 点击「保存画面」 | 浏览器下载 JPEG，保留可见的检测框。想要无框照片，可关闭连续检测，等画面更新后再保存。 |
| 记录物品出现 | 开启「记录目标出现」，完成检测后点「导出 CSV」 | 某类物品数量增加时新增一行。同一物品消失后再出现，可能被再次记录。 |
| 查看设备状态 | 点击「设备状态」 | 可读取的 CPU 温度、可用内存和磁盘剩余空间。 |

浏览器最多保留最近 **500 条记录**，刷新页面前记得导出。CSV 的三列是 `time_utc,label,count`，分别表示 UTC 时间、类别和该帧中的同类物品总数。[查看杯子从 1 → 3 → 0 → 1 时的记录示例](https://github.com/Liu123215/PiLens/wiki/Reference)。

## 模型和配置

修改 `settings.env` 后，通过[启动脚本](start.sh)重启服务。启动脚本会将该文件作为 Shell 代码执行，请只使用可信的配置文件和模型权重。

- **目标检测**　`PI_YOLO=models/yolo26n.pt` 指定权重，`PI_SIZE=320` 控制推理输入尺寸。要识别自定义类别，需提供用相应类别训练过的兼容模型。
- **完整安装助手**　`PI_BACKEND=litert`、`PI_LLM=gemma-4-e4b` 连接本机 `127.0.0.1:8080` 的 LiteRT-LM 服务，完整安装自动提供模型和服务，参阅 [LOCAL-GEMMA.md](LOCAL-GEMMA.md)。
- **基础安装的可选后端**　示例配置连接 `127.0.0.1:8080` 上支持 JSON Schema 的 llama.cpp 服务，模型别名为 `pi-chat`。若使用端口为 `11434` 的 Ollama，请设置 `PI_BACKEND=ollama`，并将 `PI_LLM` 改为已安装的模型名。基础安装不会自动部署这两种服务。
- **试一句指令**　发送“识别画面里的物品，再查温度”，预期依次看到 `detect` 和 `status`。发送“拍一张照片”可请求助手重新采集一张无框照片。

## 实机测试

保持服务运行，关闭预览页和其他摄像头客户端，在树莓派另一个终端进入项目目录。第一行运行基础测试，第二行额外检查助手的工具选择。

```bash
.venv/bin/python tests/smoke.py
TEST_AGENT=1 .venv/bin/python tests/smoke.py
```

[测试脚本](tests/smoke.py)会临时启停摄像头，检查画面采集、设备重开、并发请求、参数校验和跨源请求拒绝。测试过程中不保存照片。

无硬件回归测试：在项目根目录执行 `python3 -m unittest discover -s tests -v`。这些测试按需使用隔离仿真或模拟对象，不等同于实测摄像头、风扇或全新系统安装。实测配置与范围见 [历史实测基线](#历史实测基线与当前完整安装目标)。


## 许可与第三方组件

仓库不包含模型权重和实拍图片。仓库根目录未发现项目 LICENSE 文件；使用或再分发项目代码前，请向维护者确认授权。

模型权重与依赖分别受其项目条款约束，部署或再分发前请查看：[Gemma 使用条款](https://ai.google.dev/gemma/terms)、[Ultralytics 许可](https://www.ultralytics.com/license)、[Qwen3.5-2B 模型卡](https://huggingface.co/Qwen/Qwen3.5-2B) 和 [llama.cpp 许可](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE)。其他依赖请查阅 [安装脚本](install.sh)及各项目许可证。
