# CX-IR001 前端手动控制

现场配置 `configs/settings.monitor.json` 使用 `sensor_mode: "hardware"` 和 `ac_mode: "cx_ir001"`。此模式使用 `cx_ir001` 的串口配置，启动时无需旧驱动的 `ac` 配置或 `ac.firmware` 寄存器映射。在 `cx_ir001` 中填写现场核实的 `serial_port`、`baudrate` 和 `address`，将 `enabled` 设为 `true`。重启后进入“空调控制”，可手动开关机及调节温度、风速、模式和灯光。

自动策略继续通过“策略管理”保存、部署，再在“空调控制”选择并启用。内置策略和 `decide(context)` 自定义策略使用同一个 CX 执行通道。启用自动控制前，在 `cx_ir001.fan_levels` 为 `actions.fans` 中的每个策略档位配置已学习的风速通道。手动接管会暂停自动控制，重启平台后也需要重新启用。

现场端口分配：COM6 / 9600 / 8N1 为普通传感器，COM7 / 9600 / 8E1 为功率计，COM8 / 9600 / 8N1 为 CX-IR001 空调控制（从站地址 1）。CX 现在使用独立串口，不再与传感器共用总线；只有把 `cx_ir001.serial_port` 配成与 `sensors.serial_port` 相同时，平台才会走共享串口逻辑并校验注册表中的控制器地址。历史调试记录里的 COM7、9600、地址 2 属于旧接线。

每次按钮只设置一个项目，页面显示原始 TX/RX。风速通道：1~5 档分别对应通道 1~5，强劲=6、自动=7、静音=8。模式、温度、开关和灯光使用现有 cx_ir001.py 的码库指令。学习风速帧可能携带温度/模式等完整状态，请观察实际效果。

温度遵守平台 safety.min_temperature / max_temperature，当前为 20~28℃。指令间隔至少 3 秒，显式开关机切换至少间隔 120 秒；失败不自动重试。连接按需打开、单实例加锁，退出平台释放串口。启动或刷新网页不会打开串口或发送指令。

`configs/settings.monitor.json` 为统一运行配置：传感器走 COM6、功率计走 COM7、CX 走 COM8，CX 已启用。`start.ps1` / `启动平台.bat`、`python launch.py` 和 `python -m sensor_platform.platform_service` 默认都加载该文件；`configs/settings.json` 仅保留作模拟/测试配置。旧手动接口不再接受动作。

Node 登录、权限和 CSRF 校验保护 `/api/ac/manual` 和 `/api/control`。操作写入平台数据库，手动和自动发送分别记录 `cx_ir001_manual` 和 `cx_ir001_strategy` 事件。页面上的“已应答”表示控制器收到了指令，实际执行状态仍需现场确认。

主要文件：sensor_platform/ac_control/web_control.py（串口所有者、验证及日志），sensor_platform/platform_service.py（路由和生命周期），web/public/index.html / app.js（真实控制面板），web/server.js（认证代理路由）。`sensor_platform/ac_control/cx_ir001.py` 的配置读取已统一为 `cx_ir001.serial_port`。

离线测试：使用项目虚拟环境运行 `python -m unittest discover -s tests -v`。新测试覆盖按钮对应的命令转换、串口惰性初始化、无效输入、限频、故障关闭以及自动控制拒绝；不发送实际红外信号。
