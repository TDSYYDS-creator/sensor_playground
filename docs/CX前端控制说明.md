# CX-IR001 前端手动控制

关闭 CX-IR001 调试软件和其他占用 COM7 的程序，停止原平台进程，再双击“启动平台.bat”。登录后进入“空调控制”，在“手动接管”区域点击开机、关机、温度、风速、模式或灯光的按钮。

默认硬件连接为 COM7、9600、地址 2。修改 configs/settings.json 的 cx_ir001 配置后需要重启后端。enabled=false 可关闭该面板并恢复原有模拟手动控制。

每次按钮只设置一个项目，页面显示原始 TX/RX。风速通道：1~5 档分别对应通道 1~5，强劲=6、自动=7、静音=8。模式、温度、开关和灯光使用现有 cx_ir001.py 的码库指令。学习风速帧可能携带温度/模式等完整状态，请观察实际效果。

温度遵守平台 safety.min_temperature / max_temperature，当前为 20~28℃。指令间隔至少 3 秒，显式开关机切换至少间隔 120 秒；失败不自动重试。连接按需打开、单实例加锁，退出平台释放串口。启动或刷新网页不会打开串口或发送指令。

本次实现的是“前端直接控制真实空调”：传感器和原算法后端仍保留当前模拟配置，页面明确提示模拟数据；CX 面板启用时后台控制调度不运行，自动控制入口被禁用，旧手动接口不再接受动作。尚未将真实空调接入闭环算法或真实传感器总线，请勿把监测曲线当作真实空调反馈。

Node 登录/权限/CSRF 校验仍保护新的 /api/ac/manual 接口，由 Python 独占串口。操作结果写入当前实验目录 control_events.csv，事件名 cx_ir001_manual，标记 target=hardware；这类单项命令不伪造完整 Action，也不写成模拟执行成功。页面上的“已应答”仅指通信应答，execution_verified 始终为 false。

主要文件：sensor_platform/ac_control/web_control.py（串口所有者、验证及日志），sensor_platform/platform_service.py（路由和生命周期），web/public/index.html / app.js（真实控制面板），web/server.js（认证代理路由）。用户提供的 sensor_platform/ac_control/cx_ir001.py 未修改。

离线测试：使用项目虚拟环境运行 `python -m unittest discover -s tests -v`。新测试覆盖按钮对应的命令转换、串口惰性初始化、无效输入、限频、故障关闭以及自动控制拒绝；不发送实际红外信号。
