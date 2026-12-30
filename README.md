# Data Center TwinLab — 数据中心智能孪生平台


> 2026-12-03 更新：默认启用现场地址注册表（`sensors.profile = "site"`），按用户地址表与三份手册组织采集、仪表盘、三维标签和测点历史。当前仍运行模拟模式，旧单点风速串口任务与 CX 实物手动入口默认关闭。18 个 PT100 测点已按用户提供的接线图绑定到 8 路和 16 路变送器。配置、资料依据与剩余事项见 [现场接入说明](docs/SENSOR_REGISTRY.md)。下文的 38 设备 / 48 测点描述是保留的 `legacy` 演示配置。

在原有 **38 个物理设备、48 个测点**采集平台上增加共享机房模型、Modbus 空调模拟器、Manual/RBC/PID、独立安全检查、动作审计和网页控制台。原有测点地址、多通道能力、寄存器解析、五张 CSV 宽表与历史数据全部保留。


## 服务器运行概览

实时监测页展示浪潮 NF5468M6 的两颗 CPU、六张 NVIDIA L20 和十二个内部风扇。CPU 区显示整机 CPU 利用率和内存使用，标题右侧显示整机输入功率。服务器采集字段、模拟策略及接入方式见 [服务器遥测接口](Servers/README.md)。

## 文件项目

| 目录 / 文件 | 功能与内容 |
|---|---|
| **`sensor_platform/`** | **核心业务模块**：传感器采集、数据解析、设备仿真、控制管理、安全检查、数据存储和 Python API 服务；包含 `config.py`、`platform_config.py` |
| `configs/` | 运行配置目录；`settings.monitor.json` 为统一运行配置，管理端口、采集周期、设备参数和安全阈值；`settings.json` 仅保留模拟/测试配置 |
| `controllers/` | 控制算法模块；包含手动控制、RBC、PID，以及 MPC、DRL 接口 |
| `sensor_platform/ac_control/` | 空调设备控制模块；包含红外控制器通信驱动、网页控制逻辑及使用说明 |
| `sensor_platform/fan_speed/` | 风速传感器模块；负责读取设备数据、数值换算和记录 |
| `firmware/` | 设备固件与协议配置；保存寄存器、指令映射及适用条件等信息 |
| `web/` | Web 服务；包含 Node 服务、登录认证、安全机制、接口代理及前端测试 |
| `web/public/` | 网页静态资源；包含 HTML 页面、CSS 样式和 JavaScript 交互逻辑 |
| `analysis/` | 离线数据分析；包含 `visualization.ipynb` 和 `analysis_plots.py`，用于实验曲线绘制与策略对比 |
| `examples/` | 示例策略及参数文件，供学习、修改和部署验证使用 |
| `tests/` | Python 单元测试和端到端仿真验证脚本 |
| `scripts/` | 辅助运维脚本；目前包含校园网络访问配置脚本 |
| `docs/` | 项目文档；包含开发规划、数字孪生方案、使用说明、协议审查及交付记录 |
| `data/` | 本地持久化应用数据；包含 `auth/` 账户数据和连续数据库 `platform.db`、内容哈希快照 |
| `outputs/` | 旧版按运行建立目录的历史实验；新平台运行不再写入，见 `docs/STORAGE.md` |
| `runtime/` | 运行状态与辅助文件；包含启动锁、会话信息、策略版本、测试报告和历史备份。**其中策略等内容需要保留，不宜整体当缓存删除** |
| `logs/` | 服务运行日志，用于检查启动、通信和运行异常 |
| `.venv/` | 项目 Python 虚拟环境及安装的依赖 |
| `__pycache__/` | Python 自动生成的字节码缓存，各 Python 目录下均可能出现 |
| `.git/` | Git 版本管理数据，保存提交历史和版本状态 |
| **`README.md`** | **项目总入口文档**：介绍功能、启动方式、配置方法和使用流程 |
| `requirements.txt` | Python 依赖列表，用于安装项目运行环境 |
| `.gitignore` | Git 忽略规则，避免提交虚拟环境、运行数据、日志和账户数据等文件 |
| **`启动平台.bat`** | **Windows 双击启动入口**，调用 `start.ps1` |
| `start.ps1` | PowerShell 启动入口，定位 Python 环境并调用 `launch.py` |
| `launch.py` | 平台启动管理器，协调 Python 后端与 Node 服务，管理启动锁和运行会话 |
| `stop.ps1` | PowerShell 停止入口，调用停止逻辑并检查本项目残留的网页服务进程 |
| `stop.py` | 根据运行会话向 Python 后端发送关闭请求 |


sensor_platform/ 内部文件的具体分工：
```
sensor_platform/
├── ac_control/      # 空调设备通信与控制
├── fan_speed/       # 风速传感器读取
├── config.py
├── platform_config.py
└── 其他核心业务模块
```

其他核心业务模块：
| 文件 | 功能 |
|---|---|
| `config.py` | 传感器测点、通信参数、数据类型、换算规则及采集输出位置 |
| `platform_config.py` | 项目根路径定位、运行配置加载与校验、UTC 时间及硬件启用检查 |
| `platform_service.py` | Python 后端主服务，组织采集、仿真、控制、状态查询及 API |
| `modbus_client.py` | Modbus TCP / RTU 客户端通信 |
| `rs485_bus.py` | RS485 总线共享与通信协调 |
| `polling.py` | 生成读取计划、周期轮询传感器并记录采集结果 |
| `data_parser.py` | 原始寄存器解码、字节顺序处理及物理量换算 |
| `platform_storage.py` | 平台运行时使用的连续 SQLite 存储、控制段、动作/事件和服务器遥测 |
| `data_storage.py` | 旧命令行采集使用的实验目录和 CSV 写入；保留用于兼容与测试 |
| `signal_generator.py` | 生成模拟测量信号并编码为寄存器数据 |
| `sensor_simulator.py` | 模拟传感器 Modbus 服务 |
| `room_environment.py` | 房间环境与热动态仿真 |
| `ac_simulator.py` | 空调控制设备的 Modbus 仿真 |
| `ac_driver.py` | 空调控制指令发送与执行结果验证 |
| `action_mapping.py` | 控制动作与设备指令、红外码及寄存器的映射 |
| `control_manager.py` | 协调控制器、控制周期、动作执行及运行状态 |
| `safety_manager.py` | 检查动作范围、数据有效性和控制安全条件 |
| `policy_manager.py` | 策略保存、版本管理、验证、部署与回滚 |
| `policy_worker.py` | 在受限执行逻辑中解析并运行用户策略 |
| `action_logger.py` | 记录控制动作、执行结果与控制事件 |
| `alignment.py` | 按时间关联测量数据与已生效动作，生成分析数据集 |


## 一键启动（Windows / Conda）

日常使用可以直接双击项目目录里的 `启动平台.bat`，不必先切换终端目录。使用期间保持启动窗口打开；关闭整个窗口可能使数据服务停止。若显示“数据服务未连接”，请重启整个平台。经用户明确同意，网页已开启校园网共享（web.host=0.0.0.0，端口3000），保留admin登录及当前权限，尚未启用HTTPS；Python API与Modbus继续仅监听本机。可用`ipconfig`查询当前校园网IPv4，同事使用`http://该IPv4:3000`访问。校园网设备隔离或Windows入站防火墙仍可能阻止异机连接。

需要 Python 3.11+（当前验证为 Conda Python 3.13.5）、Node.js 20+（当前验证 24.22.3）。项目现有 `.venv` 可直接使用：

```powershell
cd "C:\Users\YYDSTDS\Desktop\GPE\服务器传感系统搭建\sensor_playground"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start.ps1
tailscale funnel status  
```

无现成环境时也可使用 Conda：

```powershell
conda create -n sensor_playground python=3.13 -y
conda activate sensor_playground
python -m pip install -r requirements.txt
python launch.py
```


访问 [Web Dashboard](http://127.0.0.1:3000)。现支持9位成员独立账号、原 `admin` 和只读访客；成员均可控制空调和部署策略，访客无需账号密码即可进入，可查看数据与灰色锁定的控制界面，但不能操作空调、管理策略或导出/下载数据。详见 `docs/USER_ACCOUNTS.md`。启动时补建缺失账号，已有成员密码持久保留，成员可凭当前密码改密。管理员密码固定为 `admin`，现有管理员账号在启动时迁移。Node后端仅使用内置模块，无需npm install。启动后浏览器可关闭，采集和控制继续运行。

本机已将 Node.js 和所需运行库固定保存在项目的 `.tools/node/` 中。启动程序优先使用这里的 Node，无需修改系统 PATH，也不依赖 Codex 的安装版本；重启电脑或更新 Codex 后仍可使用。`runtime/node_path.txt` 只记录最近使用的位置，不能代替 Node 本身。备份或移动完整项目时请一并保留 `.tools/`；若缺少运行时，可安装 Node.js 20+ 后重新打开终端，或将 `PLAYGROUND_NODE` 设为有效的 node.exe 完整路径。

在启动终端 Ctrl+C，或另开终端运行 `powershell -ExecutionPolicy Bypass -File .\stop.ps1` 停止所有服务；Conda 可用 `python stop.py`。正常停止会刷新最终对齐数据并回收子进程。启动占用由操作系统管理，异常退出或重启电脑后自动释放；`runtime/launcher.lock` 文件会保留，存在本身不代表平台仍在运行，无需手动删除。不要同时启动旧传感器模拟器与完整平台占用 1502。

## 配置和模块关系

```text
configs/settings.monitor.json + sensor_platform/config.py(保留原测点) + firmware/known29.json
                          ↓
RoomEnvironment ← AC 模拟器 :1503 ← ACDriver ← ControlManager ← Manual / RBC / PID
      ↓                                           ↑                  ↑
38 设备 :1502 → ModbusClient → 逐设备轮询 → 观测历史 → SafetyManager   PolicyManager
                                ↓                       ↑             ↑
                          原有 CSV + 动作/事件日志     Python API :8765 ← Node :3000 ← 浏览器
                                ↓
                         aligned_dataset.csv → Notebook
```

两个模拟器在同一 Python 进程共享唯一 `RoomEnvironment`，通过真正的 TCP 请求读取传感器和写入空调。物理更新使用事件循环；采集、控制、对齐、HTTP 服务分属工作线程。上传策略在受限子进程解释执行并设置超时。周期按单调时钟调度，记录采用 UTC；网页展示本地时间。

`configs/settings.monitor.json` 集中设置启动周期，单位为秒。

| 设置 | 默认 | 控制环节 |
|---|---:|---|
| `sampling_interval` | 5 | 后端轮询传感器、采集并落盘的周期，同时用于服务器模拟数据的更新 |
| `web_poll_interval` | 2 | 网页查询 `/status` 并刷新读数的周期 |
| `control_interval` | 300 | 自动控制周期 |

「空调控制 → 更新周期」可以临时修改这三个周期。长期默认值在配置文件里保存，下次启动生效。真实服务器的采集周期由服务器端发送程序设置，接收端按到达的记录写入日志。模拟寄存器的更新间隔另外由同一个配置文件中的 `simulation.tick` 管理，默认 0.2 秒。加速倍率只加速物理模型，日志仍使用真实 UTC。

热模型采用空气和墙体两个热容节点，计入三台服务器、室外换热、门、制冷负荷和送风；COP 暂设 3.2。送风强度影响风速、制冷和风机功耗，温度具有热惯性。原 07/09 作为虚拟回风、08/10 作为虚拟送风；保留原始传感器身份与位置字段。模型用于闭环软件验证，尚未进行实测辨识。固定种子和物理步/动作序列可复现；实际 TCP 调度时刻会有差异。

## 网页控制和策略版本

学校网页代理访问（例如 `https://sslvpn.xjtu.edu.cn/web/1/http/0/<主机IP>:3000/`）使用当前应用路径下的相对静态资源、API与下载地址。`web.trusted_proxy_origins`仅允许明确配置的HTTPS代理来源，当前为`https://sslvpn.xjtu.edu.cn`；没有关闭密码校验、CSRF或Cookie保护。登录按钮在脚本就绪后才启用，避免代理未加载脚本时回车造成空刷新。可用`node web/test_web_proxy.js`验证本地代理模拟；真实学校网关仍需使用者刷新并实际验证，不能以模拟测试代替。

Sangfor网页代理会把属性访问改写成含`0000+4`等旧式八进制字面量的代码，故浏览器端的经典脚本刻意不启用`use strict`；服务端保持严格模式。浏览器API/下载直接使用`./api/...`相对地址，避免读取被网关虚拟化的`window.location`。页面脚本附带版本号以刷新缓存，并新增初始化错误提示。

`web.trusted_proxy_script_hashes`记录用户提供的学校网关控制台所报告的两个SHA-256指纹，由`web/security.js`校验后写入CSP；这是对精确字节指纹的授权，不表示已独立审查网关注入脚本全文。没有添加`unsafe-inline`、`unsafe-eval`或通配来源，未知指纹继续阻止执行。网关脚本若升级、变化，需人工重新核对，不会从浏览器报错中自动放行。用户已授权学校VPN兼容修复。

四页分别显示实际轮询值与通信质量、手动及自动控制、策略编辑部署、历史 CSV 与曲线。手动接管会停止自动调度；安全保护始终优先。自动策略切换不重启程序。两次动作和压缩机启停的间隔集中配置，指令可能被拒绝并写入审计。

策略管理使用步骤：

1. 查看已有代码。内置策略为 `controllers/` 中的可信类接口；网页上传版本使用 `def decide(context):` 接口。点击“使用可部署模板”，或上传 `examples/cooling_policy.py` 和同名参数 `.json`。
2. `context` 含 observation、history、previous_action、timestamp、parameters、disturbances、dt。返回完整的 `{T_set, fan_level, ac_on, ac_mode}` 字典。通过 JSON 索引访问数据；可用局部赋值、条件、数值运算及 min/max/abs/round，不支持 import、循环、属性、文件、网络、eval/exec。参数可用于读取 target 等数值。
3. 保存新版本会进行语法/接口/安全检查、5 个温度工况和 360 秒 RC 模型闭环试跑。有效版本不可变，保存在 `runtime/policies/<name>/<version>.json`。
4. 检查结果，勾选人工确认，再部署。到空调控制页选择此策略并启用自动控制。旧版本可随时重新部署以回滚；不会删除旧代码。

部署状态及自动调度不会跨重启恢复，重启默认 Manual、自动停用；历史版本仍可重新确认部署。MPC/DRL 保留可信模型/求解器接入类，当前禁止激活和用网页脚本覆盖其保留名称；实现后需由开发者接入并验证。需要 NumPy/PyTorch/复杂优化的真实策略应在独立受控环境开发可信适配器，不能直接把任意 Python 上传执行。

## 数据、时间对齐和实验

平台运行时使用连续 SQLite 数据库：

```text
data/platform.db
```

传感器样本、控制动作、平台事件和服务器遥测都写入同一个数据库，不再按每次进程启动创建实验目录。重启平台会继续写入当前控制段；只有切换手动/自动/策略，或测点结构、采样配置发生变化时，才新增 `control_segments` 时间段。配置和设备结构按内容哈希保存到 `data/snapshots/`，内容不变时不会重复生成。

主要表：

| 表 | 含义 |
| --- | --- |
| `control_segments` | 控制模式/策略时间段、开始结束时间、策略版本、配置/设备哈希 |
| `samples` | 每个测点每轮一行的明细，含实际 `read_at`、质量、单位和控制段 |
| `actions` | 控制动作请求、应答、生效时间、策略版本和通信/执行状态 |
| `events` | 策略切换/部署、登录操作、故障、保护、拒绝和手动接管 |
| `server_samples` | CPU/GPU/风扇等服务器遥测，与传感器共用时间线 |
| `energy_samples` | 实验室环境、光伏、单车、蓄电池和负载快照 |
| `trials` | 可选的正式对比实验标记 |

旧版 `outputs/<run>/` 目录保留为历史遗留数据，不再由新运行写入。历史查询和 CSV 下载仍通过 API 提供，但数据来源改为 `platform.db`。详细结构、重启规则和迁移说明见 [数据存储](docs/STORAGE.md)。

实时监测页新增“实验室环境与能源”区域：实验室温湿度来自 `DEV_19`；CO2、光照、光伏、动感单车、蓄电池和负载功率当前没有现场协议/接口，模拟模式下由 `energy_simulator.py` 生成可复现的演示数据，页面标记“模拟数据”。接入硬件后替换为实测值，未接入字段保持空值而不是伪造读数。

三维场景中蓄电池、光伏板和动感单车各增加一个能源测点：蓄电池显示电量与充放电功率，光伏板显示光照强度与发电功率，动感单车显示当前功率和是否有人运动。

`communication_success` 仅表示 Modbus 应答。虚拟环境经共享状态核对后标记 `simulated_verified`；未来真实红外模式只能标记 `assumed_executed`，`execution_verified=false`。失败指令无生效时间，保留上一次已知指令并标记 uncertain，不作为新有效动作。`held` 表示继续保持既有指令，没有重新发射。

打开 `analysis/visualization.ipynb` 执行全部单元，保留五类原曲线，新增八行共用时间轴的设定点、风档、空气温度、送风温度/速度、空调功率、三台服务器功率及策略曲线。最后单元可选多个实验比较；动作和策略为阶梯曲线。也可调用 `analysis.analysis_plots.closed_loop_plot()` 导出图像。

## 自动验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tests/run_closed_loop.py
node --check web/server.js
node --check web/public/app.js
```

端到端实验使用独立 loopback 端口 11502/11503/18765/13000，60 倍物理加速，检查登录与未授权拒绝、38/48 采集、FC06 指令、物理响应、Manual/RBC/PID、MPC/DRL 拒绝、保存/确认/部署/回滚、非法动作拒绝、UTC 日志、无未来动作对齐和 CSV 下载。报告为 `runtime/e2e_report.json`，生成数据在新的 outputs 实验目录。单元测试另覆盖多通道、线序、容量、热惯性、门/热负荷、启停限制、超时、通信失败与缺失/过期数据。详见 `docs/DELIVERY.md`。

## 网络、权限与实物接入边界

当前仅网页按已授权的校园网配置监听0.0.0.0:3000；Python API和Modbus继续仅监听loopback，不新增公网入口。Python API 使用独立随机 Bearer token；Node 使用 HttpOnly/SameSite 会话、CSRF 校验、来源校验、登录限流和操作审计。当前实现9位独立成员账号、admin 和一键只读访客：9位成员均有控制/部署/下载权限，admin另有账号管理权限；访客可查看实时与历史数据、控制界面及状态，但控制、策略、账号、导出和下载接口均由统一权限层拒绝。支持自愿修改密码、凭据版本使旧会话失效，完整使用说明见USER_ACCOUNTS.md。后续调整局域网监听可修改 `web.host`；访问应通过学校授权网络或TLS反向代理；Python 和 Modbus 继续保持 loopback。`runtime/session.json` 含本地停止服务所需的令牌，不应共享、上传或开放该目录。生产运行需要由部署人员配置 OS 账号权限、TLS 和独立保护。

本次没有连接真实串口。`sensor_mode` / `ac_mode` 默认 simulation，硬件模式默认拒绝。实物到货后应依次核对：

- 依据厂家手册确认固件容量、触发值、PDU 地址、学习码、关闭自动/定时功能的方法；已根据用户补充的 V3.9 手册核对 `firmware/known29.json`，加入适用固件条件、轮换与定时寄存器；启动时关闭并读回验证。手册发射写入值缺少明确示例，触发值 1 仍是待厂家确认的模拟约定，`verified_for_hardware=false`。不含未经确认的 60 组地址。详见 `docs/PROTOCOL_REVIEW.md`。
- 另建经核对的固件 JSON；按温度和风档顺序学习 27 个码，或调整离散动作配置。动作数超容量会在启动时报错。16–30°C 只是理论范围，默认动作 20–28°C、三档；与现场安全许可无关。
- 空调控制：现场统一使用 `configs/settings.monitor.json` 的 `cx_ir001.serial_port`（默认 COM8），旧 `ac` 串口硬件驱动已移除；传感器沿用 `sensor_platform/config.py` 的串口和 MEASUREMENTS。以后 Wi-Fi 功率计可通过产生统一 Reading 的独立采集适配器接入，当前未实现厂商 Wi-Fi 协议。
- 重新审核安全限值/回退动作。服务器热状态预警已按进风、出风、CPU/GPU 最高温度实现，并显示在三维机柜顶部；阈值在 `configs/settings.monitor.json` 的 `alarms.server`，当前仍是模拟数据，需现场基线和安全负责人复核后再用于实物。配置硬件四项确认均 true，固件 verified_for_hardware=true，并由操作员显式设置 `SENSOR_PLAYGROUND_HARDWARE_AUTH=I_HAVE_VERIFIED_THE_HARDWARE` 后才允许创建串口驱动。混合虚拟/硬件实验当前拒绝。此开关不能替代现场审批和调试。

## 原有采集工具与测点配置参考

下面保留原项目的独立采集使用说明。`sensor_platform/sensor_simulator.py` 独立运行仍是原有随机信号测试工具；完整闭环请使用上述 `launch.py`，由共享模型驱动所有测点。独立 RTU 入口同样需要先通过上述硬件授权门禁。

在真实传感器到货前，用独立的 Modbus TCP Server 和 Client 验证机房采集流程。默认模拟 38 个物理传感器、38 个从站和 48 个测点。空气温湿度传感器每个提供两个测点，多通道模块可让多个物理传感器共享一个从站。

```text
sensor_platform/signal_generator.py → sensor_platform/sensor_simulator.py ── Modbus TCP ──→ sensor_platform/modbus_client.py
                                                              ↓
                         analysis/visualization.ipynb ← CSV ← sensor_platform/data_storage.py ← sensor_platform/polling.py ↔ sensor_platform/data_parser.py
```

服务端和采集端分别读取 `sensor_platform/config.py`。服务端每秒更新寄存器。采集端每 5 秒按从站顺序读取，对同一个从站和同一个功能码下的连续寄存器合并发出请求。采集端从 TCP 响应取得数据。

| 文件 | 职责 |
| --- | --- |
| `requirements.txt` | 项目依赖，固定 PyModbus 3.11.4 并安装串口支持 |
| `sensor_platform/config.py` | TCP/RTU 参数、采集与仿真参数、测点配置 |
| `sensor_platform/signal_generator.py` | 生成带噪声的模拟信号并编码为原始寄存器 |
| `sensor_platform/sensor_simulator.py` | 初始化多个从站的数据区、监听 TCP 并定时更新寄存器 |
| `sensor_platform/modbus_client.py` | 创建 TCP/RTU 客户端，发起 FC03/FC04 请求并处理通信异常 |
| `sensor_platform/data_parser.py` | 按数据类型和线序解码，并应用缩放系数与偏移量 |
| `sensor_platform/platform_storage.py` | 连续 SQLite 数据库：samples / control_segments / actions / events / server_samples |
| `sensor_platform/data_storage.py` | 旧命令行采集的 CSV 存储；平台服务不再使用 |
| `sensor_platform/polling.py` | 旧命令行轮询入口；按计划采集并写入 CSV |
| `analysis/visualization.ipynb` | 从 CSV 或导出的历史数据绘制时序图 |
| `data/platform.db` | 平台连续数据库 |
| `outputs/<实验目录>/` | 旧版实验目录，保留为历史数据 |
| `logs/communication.log` | 采集程序追加的通信、解析和周期超时日志 |

## 在 VS Code 中运行

用 VS Code 打开 `sensor_playground` 文件夹，再从项目根目录打开 PowerShell 终端。建议使用 Python 3.13。以下命令把依赖安装到项目自己的 `.venv`。

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import pymodbus; print(pymodbus.__version__)"
```

如果默认 `python` 指向其他版本，可用已安装的 Python 3.13 解释器创建环境，例如 `py -3.13 -m venv .venv`（需已由 Python Launcher 注册）。在 VS Code 的 **Python: Select Interpreter** 和 Notebook 的内核选择器中选择项目下的 `.venv\Scripts\python.exe`。直接使用有路径的解释器可以跳过 PowerShell 激活操作。

终端一启动虚拟传感器，等到出现 `127.0.0.1:1502` 的启动消息。

```powershell
.\.venv\Scripts\python.exe -m sensor_platform.sensor_simulator
```

终端二先运行三轮，便于验证。正常情况下每轮应显示成功 38、失败 0。三轮完成后退出。

```powershell
.\.venv\Scripts\python.exe -m sensor_platform.polling --cycles 3
```

需要持续记录时，在终端二运行以下命令。用 Ctrl+C 结束采集和仿真。

```powershell
.\.venv\Scripts\python.exe -m sensor_platform.polling
```

## 仿真和采集数据

下表是虚拟实验的零基 PDU 地址。实际设备的地址、数据类型和比例请以设备手册为准。

| 从站 | 测量量 | 地址 | 类型 | 缩放系数 | 单位 |
| --- | --- | --- | --- | --- | --- |
| 1–10 | 空气温度 | `0x0000` | Int16 | 0.1 | °C |
| 1–10 | 相对湿度 | `0x0001` | UInt16 | 0.1 | %RH |
| 11–21 | PT100 温度 | `0x0000` | Int16 | 0.1 | °C |
| 22–33 | 风速 | `0x0000` | UInt16 | 0.01 | m/s |
| 34–37 | 功率 | `0x0000` | UInt16 | 1 | W |
| 38 | 门禁 | `0x0000` | UInt16 | 1 | 0 关闭 / 1 开启 |

仿真默认使用 FC03（Holding Registers）。PyModbus 3.11.4 的 `ModbusDeviceContext` 会在读写数据块时自动将地址加 1，所以配置、客户端请求和 `setValues()` 均传零基 PDU 地址，只有服务端在初始化数据块时使用加 1 后的内部地址。服务端使用 `StartAsyncTcpServer` 所调用的 `ModbusTcpServer`，以便在监听成功后报告就绪，并在退出时关闭它。

调整 `simulation_random_seed` 可重现实验信号。同一配置和种子下，相同仿真步对应相同寄存器值。实测轮询落到哪个仿真步取决于两个进程的启动和调度时间。全局标准差由 `simulation_noise_std` 控制，单一测点可用 `noise_std` 覆盖。模拟门按 45 秒循环开关。

后续可在 `SignalGenerator.registers()` 编码前加入漂移或异常信号。仿真入口 `serve(points)` 接受指定的在站测点，可用来测试设备缺失。若需要让缺失从站静默以模拟超时，PyModbus Server 支持 `ignore_missing_devices` 参数。

采集程序每次启动会建一个独立目录，例如 `outputs/20261118_080000_123456_abcd1234/`。五张宽表以 `Timestamp` 开头，其余列为该测量量启用的测点，例如 `Sensor_01`。通道 2 及以上的列名附带 `_CH2` 等后缀。每个完成的周期向每个表追加一行。写入时如果收到 Ctrl+C 或遇到写入错误，程序会撤回这一轮已经追加的内容。读取失败或解析失败时对应字段为空，pandas 读取后为 NaN。有效门禁关闭状态写作整数样式的 `0`。

`readings.csv` 每轮为每个测点写一行。它包含周期开始时的 `Timestamp`、读取结束时的 `ReadTimestamp`，以及传感器身份、名称、位置、从站、通道、测量量、宽表列名、值、单位和质量。两个时间列现在统一使用 UTC，精确到微秒；旧实验保持原时间偏移。失败行的 `ReadTimestamp` 是请求或连接尝试结束的时刻。共用同一请求的测点共用该读取时间。

| Quality | 含义 |
| --- | --- |
| `ok` | 收到响应并成功解码 |
| `connection_error` | 无法连接或连接中断，下次请求会尝试建立连接 |
| `timeout` | 等待应答超时 |
| `modbus_exception` | 设备返回异常码，例如寄存器地址非法 |
| `communication_error` | 其他通信异常或响应与请求不符 |
| `parse_error` | 已收到寄存器，但值不符合解码要求 |

终端按唯一从站地址统计成功率。一个从站的全部读取请求均成功时计为通信成功。解析错误单独记录。显示的耗时包括轮询、解析和 CSV 写入。轮询超过周期时写入日志，并跳过已错过的计划时刻。

## 可视化

1. 打开 `analysis/visualization.ipynb`，选择项目环境的 Python 内核。
2. 使用 **Run All** 运行全部单元。Notebook 会选取 `outputs` 中最近一个有数据的实验。也可把 `RUN_DIR` 设为指定子目录。若更改了 `config.output_dir`，同步修改 Notebook 的 `OUTPUT_ROOT`。
3. 将 `SENSORS` 中对应项设置为列名列表，例如温度设为 `["Sensor_01", "Sensor_11"]`。保留 `None` 会绘制该物理量的全部测点。横轴显示 UTC，缺失采样保持为空，门禁采用阶梯图。

也可在项目根目录运行 `.\.venv\Scripts\python.exe -m notebook`，在打开的页面选择该 Notebook。

## 排查常见问题

| 现象 | 排查方法 |
| --- | --- |
| `ModuleNotFoundError` | 检查终端和 Notebook 是否使用项目的 `.venv`，用同一解释器重装依赖 |
| Server 启动失败 | 确认 1502 端口未被已有仿真实例占用。可用 `Get-NetTCPConnection -LocalPort 1502 -State Listen` 查询。也可在 `sensor_platform/config.py` 修改端口并重启两个程序 |
| 全部从站均失败 | 查看服务端是否已启动，确认主机、端口与模式匹配。检查 `logs/communication.log` |
| 个别从站失败或返回异常码 | 核对从站地址、FC03/FC04、零基地址及范围。手册中的 40001、30001 等编号通常需转换为 PDU 地址 |
| 数值明显偏离预期 | 核对有符号/无符号、寄存器数量、字节序、字序、缩放系数和偏移量 |
| Notebook 没有找到数据 | 检查当前工作目录、选定的实验目录及是否已完成至少一轮采集 |

## 接入真实 RS485 传感器

在 `sensor_platform/config.py` 中把 `communication_mode` 从 `"TCP"` 改为 `"RTU"`。现场平台请改用 `configs/settings.monitor.json` 的 `sensors.serial_port` / `power_meters.serial_port` / `cx_ir001.serial_port`。按设备手册设置 `baudrate`、`bytesize`、`parity`、`stopbits`，按总线实际响应时间调整 `timeout`、`retries` 和 `sampling_interval`。保证同一总线内各设备串口参数匹配，独立设备的从站地址不冲突。通过 USB 转 RS485 转换器连接设备后运行 `sensor_platform/polling.py`；虚拟服务可以停止。

在 `MEASUREMENTS` 中新增一个 `Measurement`，或用 `dataclasses.replace` 调整默认条目。每行配置代表一个测量量。复用同一个 `sensor_id` 可表示同一物理传感器上的温度和湿度。复用 `slave_id` 可表示采集模块上的多个测点。填写手册中的功能码、零基起始地址、数量、类型、字节序和字序；物理值按 `decoded_value * scale_factor + offset` 计算。`Int32`、`UInt32` 和 `Float32` 需配置两个寄存器。`byte_order="little"` 会交换每个 16 位寄存器中的两个字节，`word_order="little"` 会反转两个寄存器的顺序。把未接入的设备设为 `enabled=False`。

例如，假设 11 个 PT100 探头都由从站 11 的模块读取，模块使用 FC03、每通道一个 Int16 寄存器、地址 0–10 和 0.1 °C 比例。可把以下代码放在 `MEASUREMENTS` 定义后。11 个探头保留各自的物理编号，轮询时合并成一个 11 寄存器请求。

```python
from dataclasses import replace

MEASUREMENTS = [
    replace(
        point,
        slave_id=11,
        channel=point.slave_id - 10,
        register_address=point.slave_id - 11,
    )
    if point.sensor_type == "pt100" else point
    for point in MEASUREMENTS
]
```

如果模块返回每通道两个寄存器的 Float32，应按手册同时调整 `register_address`、`register_count`、`data_type`、线序和换算参数。当前采集器支持 FC03 和 FC04。真实门禁如使用 Coil 或 Discrete Input，需在通信及解析层增加相应的位读取支持。

