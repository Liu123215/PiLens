# Rover 开发指南

[用户手册](README.md) · [实验方法和数据](RESEARCH.md) · [车端](rover.py) · [母机](station.py)

## 模块边界

| 位置 | 负责 | 扩展时检查 |
| --- | --- | --- |
| `host.py`、`rover.py` | 唯一的仿真车端状态、时钟、控制权、停车和动作执行 | 新指令必须经过状态机。浏览器、模型、外部扫描都不直接改速度。 |
| `navigation.py`、`mission.py` | 几何、差速运动、场地、动作语法、A*、路线预览和用时估算 | 增加场地时保证 H 和巡检点可达。预览、执行与回放要用同一个场地。 |
| `mapping.py` | 仅依据仿真位姿和当前回波累积占用证据 | 地图原点、数组顺序和 PGM 行序均有测试。 |
| `station.py`、`transport.py` | Web 静态资源、回环 HTTP、可选车端转发、方案复核 | 新的外部服务地址来自本地配置，拒绝客户端传入任意地址。 |
| `assistant.py`、`diagnostics.py` | 中文离线语法、模型适配、角色边界、按需检查模型列表 | 模型只返回文字和候选动作。格式不合法时丢弃步骤。 |
| `lidar.py`、`vision.py`、`signal_quality.py` | 只读激光桥、PiLens 单帧、离线信号分类 | 对外部数据限长、验时、验形状。缺失值不填成自由空间。 |
| `history.py`、`web/replay.js` | 任务库、文件回放、轨迹 CSV | 新格式需保留旧轨迹兼容性，同步更新导入校验。 |
| `web/app.js`、`web/chat.js`、`web/inspect.js` | 驾驶与编排、对话、传感器与历史界面 | 展示模型文字时使用文本节点，保持急停可用。 |
| `data/bom.csv`、`web/materials.js` | 单车材料目录、阶段预算、库存抵扣与 CSV 导出 | 保持编号唯一稳定。随套行只作核对，选配默认关闭。改动后同步[材料文档](BOM.md)、表格与预算测试。 |
| `web/map.js`、`web/front.js` | 地图与激光画布、场地投影 | 前视图是几何渲染，不代表摄像头或真实测深结果。 |
| `__main__.py`、`core.py` | 独立的直线模拟器和轮速接口示例 | 此入口与 Web 车端分开，用于学习超时和锁存测试。 |

## 请求约定

默认母机为 `http://127.0.0.1:8790`，独立车端为 `http://127.0.0.1:8791`。两端的 `GET /health` 分别返回 `service=station` 和 `service=rover`，同时包含 `simulation=true`。仅母机提供静态文件，其中 `GET /bom.json` 返回只读材料目录，字段与 [CSV](data/bom.csv) 的列名相同，值均为字符串。库存与选配仅保存在浏览器的 `pilens.materials.v1` 中，车端不接收这些数据。其余请求均为 UTF-8 JSON 对象，使用 POST、`Content-Type: application/json` 和 `X-PiLens: 1`，请求体上限 128 KiB。每个标签页生成独立的 `client`，由 8 到 64 个英数字、下划线或连字符组成。只读示例可在启动后直接执行。

```bash
curl -fsS http://127.0.0.1:8790/health
curl -fsS -H 'Content-Type: application/json' -H 'X-PiLens: 1' \
  -d '{"client":"research-01","steps":[{"op":"goto","target":"A"},{"op":"scan"},{"op":"goto","target":"H"}],"speed":0.65}' \
  http://127.0.0.1:8790/api/plan
```

路径与来源检查用于减少跨站误操作。`client` 与 `permit` 不是用户登录凭证，能访问本机的程序可以构造请求。请只在可信的单用户主机使用。跨机连接见[部署说明](README.md#母机与机器人主机分开运行)。

| 车端和母机共同接口 | 请求中除 `client` 外的字段 | 返回值 |
| --- | --- | --- |
| `/api/config` | 无 | 地图、车型、动作预设、超时值和平台。母机另附角色、后端与桥接配置状态，不返回密钥。 |
| `/api/state` | 无 | `mode`、`locked`、`fault`、`owned`、`permit`、`layout`、`pose`、`v`、`w`、`wheels`、`ranges`、路障、事件、地图摘要和 `task`。 |
| `/api/plan` | `steps`、可选 `speed` | 归一化动作、路线点、总距离 `distance`、各步预估秒数 `durations` 和合计 `eta`。 |
| `/api/survey` | 可选 `metric` 和 `speed` | 按 `distance` 距离或 `eta` 预计用时排序。从当前点访问四个点并回 H，比较 24 种次序，返回 `order`、`distance` 和 `steps`。 |
| `/api/grid` | 无 | `width`、`height`、`origin`、`resolution`、`coverage`、`frames` 和按行展开的 `data`。 |
| `/api/history` | 无 | 最近 50 条任务摘要，按新到旧排列。 |
| `/api/run` | 正整数 `id` | 单个记录快照，包括任务动作、轨迹和保存的扫描帧。 |
| `/api/command` | `action` 与对应参数 | 一般返回新状态。心跳返回 `ok`，结束后的迟到心跳返回 `ok=false`。 |

| 仅母机接口 | 输入和输出 |
| --- | --- |
| `/api/chat` | `role`、`provider`、`query`，可选 `history`、`previous`、`speed`。返回 `answer`、`steps` 和有方案时的 `review`。 |
| `/api/check` | `provider` 选 `ollama`、`llamacpp` 或 `compatible`，仅读取本机模型列表。 |
| `/api/vision` | 显式启用 `--camera-port` 才可用。请求 PiLens 单帧，返回图像与检测框。 |
| `/api/scan` | 校验并规范化 `scan`，不改变车端。 |
| `/api/lidar` | 只从 `--lidar-file` 指定的普通文件读取最新的 `scan` 和 `age`。 |
| `/api/quality` | 输入 `scan`，返回本地模型类别、得分、缺测和跳点计数。无控制权。 |
| `/api/map` | 返回 Base64 字段 `archive`，解码后得到地图 ZIP。 |

400 表示格式、状态或联锁条件不符，403 表示来源或头部检查失败，404 表示未知接口，503 表示服务不可用。启动请求超时后先读状态，避免重复提交。HTTP 协议仅用于软件仿真，不能承担实车的硬实时安全职能。

## 状态机与控制权

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> manual: 按住方向
    manual --> idle: 松开或制动
    idle --> running: 确认任务
    running --> paused: 暂停、失联、受阻、故障或急停
    paused --> running: 确认继续且复核通过
    running --> completed: 全部动作完成
    running --> cancelled: 取消
    paused --> cancelled: 取消
    completed --> idle: 复位
    cancelled --> idle: 复位
```

完成或取消后也可以直接申请下一次手动控制或新任务。`locked` 和 `fault` 独立于任务阶段。`interrupted` 只标注中断的历史记录。车端重启从 H 待命。

* `start`、`manual`、`resume`、`cancel`、`reset`、`unlock`、`sensor`、`obstacle` 和 `heartbeat` 校验当前 `permit`。控制权交接或释放时更新该值，使迟到的旧命令失效。
* `pause` 和 `estop` 可跨会话制动。`release` 用于释放本会话的手动控制，允许处理先于按下到达的松开事件。解除急停不会恢复运动。
* 手动 `direction` 取 `forward`、`reverse`、`left`、`right`。任务限速 0.10 至 0.90 m/s，默认 0.65 m/s。手动上限 0.50 m/s。`reset` 可选择 `warehouse`、`slalom`、`yard`，运动或暂停中禁止复位。
* `sensor` 只改变仿真 LiDAR 的 `online` 布尔值。`obstacle` 用 `x`、`y` 添加边长 0.8 米的临时方障，或用 `clear=true` 一次清除。最多 8 个。变更时先制动，重查剩余路径，无法通行就暂停。
* 控制线程以约 25 毫秒周期唤醒，实际积分步长最多 40 毫秒。控制会话约每 150 毫秒续期。手动超时 0.45 秒，任务超时 2 秒。调度间隔超过 0.5 秒时不追赶位移，直接制动。单步超过 360 秒暂停。页面隐藏停止续期。
* 预览对场地和起点取快照。启动和继续时由车端重新检查当前场地与联锁条件。聊天、摄像头采集、模型推理与路径预览均不占用控制锁等待外部服务。

## 数据格式

一个任务有 1 至 24 个步骤。导入可用[示例](examples/patrol.json)。命名点为 A、B、C、D、H。坐标和距离用米，原点在西南角，X 向东，Y 向北。位姿 `yaw` 用弧度，从 X 正方向逆时针增加，H 的初始航向为 90°。相对转向动作使用角度。

```json
{
  "speed": 0.65,
  "steps": [
    {"op": "goto", "target": "A"},
    {"op": "scan"},
    {"op": "goto", "x": 1.6, "y": 4.0},
    {"op": "wait", "seconds": 2},
    {"op": "turn", "degrees": -90},
    {"op": "goto", "target": "H"}
  ]
}
```

等待取 0.5 至 30 秒，转向绝对值取 1 至 180 度。`scan` 静止约 1 秒后保存一帧。动作字段严格校验，多余字段会被拒绝。

* 任务进度为已完成步数加当前步完成比例，再除以总步数。行驶步依据已走和剩余路程估算，转向步依据剩余角度，定时动作依据已用时间。这不是剩余时间的线性比例。
* `pilens.rover.v1` 轨迹行依次为 `[t, x, y, yaw, v, omega, steps_done]`，单位是秒、米、米、弧度、米每秒、弧度每秒和整数。回放兼容只含前四列的旧文件。轨迹约每 0.2 秒采样，超过 4500 行会抽稀。暂停时间不计入任务用时。`events` 最多 200 条，`changes` 最多 500 条。
* `LaserScan` 子集见[扫描样例](examples/scan.json)。`angle_min` 与 `angle_increment` 用弧度，0 对应车头，正向为左。每帧 2 至 4096 个值，`null` 表示无效回波。实时桥使用 `{"stamp": Unix秒, "scan": 扫描对象}`，拒绝来自未来或超过 1.5 秒的时间戳。
* 栅格原点为 `[-0.1,-0.1,0]`，含外围一格，共 142 × 92 格。数组从左下角开始按行递增，值为 -1 未知、0 空闲、100 占用。PGM 从左上角开始，三种像素值依次为 205、254、0。覆盖率按累积证据非零的格数计算。

## 加入或替换模块

1. 扩展模型时先在 `assistant.Copilot` 注册请求和响应协议，返回中文说明与受限步骤。新角色在 `ROLES` 和 `web/chat.js` 中配套更新。流程由程序复核，模型没有自行批准或直接执行的接口。
2. 新传感器先输出 `LaserScan` JSON，用 `robot.lidar` 桥验证时间戳、缺测和坐标方向，再接入只读显示。不要把未经标定的数据替代仿真定位或制动输入。
3. 修改动作时同步修改 `mission.normalize`、`mission.plan`、车端执行、编辑器、回放校验及相应测试。新增场地应通过 `tests/mission_matrix.py` 的完整巡检。
4. 单帧神经网络只从仓库内的数值 JSON 加载参数。默认用标准库计算。可选的 `--quality-engine onnx` 从同一份权重构造 ONNX 图并用 CPU 推理。训练、导出和验证步骤在[研究报告](RESEARCH.md)中。

## 验收命令

从仓库根目录运行。浏览器测试使用独立数据库、回环端口和测试数据。需要 Python Playwright 和 Chromium，可通过 `CHROMIUM` 指定浏览器路径。双进程端到端验收约一分钟，`--output` 会覆盖目录内同名样本。

```bash
python3 -m unittest discover -s tests
python3 tests/console_browser.py
python3 scripts/build_rover.py
python3 tests/mission_e2e.py --app .runtime/PiLens-Rover.pyz --output .runtime/demo
python3 tests/mission_matrix.py --workers 3 --output .runtime/missions.csv
python3 scripts/train_lidar.py --report .runtime/signal.json
```

原相机项目的 `tests/smoke.py` 另有树莓派硬件、相机和系统传感器要求，不计入无人车仿真验收。
