# 闭环实验平台交付说明

## 1. 修改的原文件

| 文件 | 增量修改 |
| --- | --- |
| sensor_platform/signal_generator.py | 可注入共享 RoomEnvironment，保留原编码与独立随机仿真 |
| sensor_platform/sensor_simulator.py | 复用原从站/多通道构建及更新逻辑；独立入口限制回环地址 |
| sensor_platform/modbus_client.py | 可注入统一配置；RTU 创建前强制硬件门禁 |
| sensor_platform/polling.py | 实际读取与周期时间统一 UTC，区分数据模拟/硬件标签 |
| sensor_platform/data_storage.py | 保持宽表列与历史目录；新增 run.json、明细 SimulationMode |
| analysis/visualization.ipynb | 保留原五类图，追加八行闭环图与跨策略比较 |
| requirements.txt | 补充 Notebook 执行/导出依赖 nbconvert |
| README.md | 新增完整启动、配置、架构、网页、协议边界与测试指南，保留原采集参考 |

`sensor_platform/config.py`、`sensor_platform/data_parser.py` 与原有两批历史 CSV 保持不变。本目录原先无 Git 元数据，未执行提交操作。

## 2. 新文件

- 配置/协议：configs/settings.monitor.json、sensor_platform/platform_config.py、firmware/known29.json、sensor_platform/action_mapping.py、PROTOCOL_REVIEW.md。
- 虚拟物理与通信：sensor_platform/room_environment.py、sensor_platform/ac_simulator.py、sensor_platform/ac_driver.py。
- 控制：controllers/base/manual/rbc/pid/mpc/drl_controller.py、sensor_platform/control_manager.py、sensor_platform/safety_manager.py。
- 策略：sensor_platform/policy_manager.py、sensor_platform/policy_worker.py、examples/cooling_policy.py、examples/cooling_policy.json。
- 数据：sensor_platform/action_logger.py、sensor_platform/alignment.py、analysis/analysis_plots.py。
- 服务与界面：sensor_platform/platform_service.py、web/server.js、web/package.json、web/public/index.html/app.js/style.css。
- 运行：launch.py、stop.py、start.ps1、stop.ps1、.gitignore。
- 验证：tests/test_platform.py、tests/run_closed_loop.py、IMPLEMENTATION_PLAN.md、本说明。

`runtime/` 保存验证报告、策略版本、临时运行令牌和截图；`outputs/` 仅新建实验目录。手册只读，未修改或在实物上执行其操作步骤。

## 3. 架构与已实现能力

38 个物理设备/48 个测点 → 传感器 Modbus TCP 1502 → 原轮询/解析 → 原 CSV；
观测 → 单一 ControlManager → 独立 SafetyManager → ACDriver → 空调 Modbus TCP 1503 →
唯一共享 RoomEnvironment → 下一次传感器观测。

Manual、RBC、具备积分与输出限幅/离散映射的 PID 实际运行。采集、控制、对齐和 API 分线程，仿真更新在事件循环；长时间网格计算在释放采集/动作锁后进行。Node 3000 仅代理 Python 8765，不访问串口。任何故障指令不替换有效动作；未生效时保持上一指令，明确标记 uncertain。

物理模型考虑室外温度、三台服务器功率、空气/墙体热容、制冷能力、风档、送风和空调功耗及门。随机种子固定；协议地址/测点仍由原配置提供，不把传感器数与从站数混同。

## 4. 启动与停止

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Conda 激活环境后可直接 `python launch.py`。需 Node.js 20+，不需要额外 npm 包。
停止：启动终端 Ctrl+C，或 `powershell -ExecutionPolicy Bypass -File .\stop.ps1`。
默认参数为采集 5 秒、控制 300 秒；网页可独立调整，短控制周期用于模拟验证。
全部测试进程均已正常停止，重启会创建新实验，不自动恢复自动控制。

## 5. Dashboard

访问 http://127.0.0.1:3000，账号 admin，密码在每次启动终端随机显示。
已在浏览器验证四个页面、手机和桌面布局、手动控制得到 simulated_verified、动作历史显示。
截图：runtime/dashboard_desktop.jpg、runtime/hvac_mobile.jpg。

当前只有 admin 账号；Bearer API、会话 cookie、CSRF/Origin 校验、限流、操作审计已实现。
role 字段为后续权限系统预留。默认 API 和 Modbus 均只监听 loopback；仅网页可按学校授权网络配置 LAN。

## 6. 策略修改、上传、验证、部署与回滚

在策略页载入模板，或上传 examples/cooling_policy.py 和同名 JSON。
受限接口 `decide(context)` 接受当前/历史观测、上一动作、UTC 时间、参数、dt 和可选扰动，返回完整离散 Action。
不对网页代码使用 eval/exec；只解释经过白名单验证的 Python AST，禁止 import/属性/循环/文件/网络。
子进程清除凭据环境并有超时和指令/数据大小限制。此机制不是通用任意 Python/NumPy/PyTorch 运行平台，也不声称具备 OS 容器或独立低权限账户隔离。

保存时检查语法、接口、5 个工况和 360 秒 RC 模型试跑；每个成功版本是不可变的新文件。
部署与回滚均要求人工确认并重新验证；部署不会自行启用自动控制，到空调页选策略并启用即可。
选择旧版本重新部署实现回滚；所有旧代码保留。重启需重新确认部署。
内置可信类代码可以查看，网页替换版本请使用 decide 接口；复杂模型通过可信适配器扩展。

## 7. 对齐数据和可视化

各次实验 `outputs/<run>/` 内新增 actions.csv、control_events.csv、aligned_dataset.csv。
原 readings.csv 保留逐请求 ReadTimestamp。统一网格向后匹配已读数据和成功动作；无未来信息、无动作插值。
失败/异常/过期值为空并附质量，不伪造 0。模拟标签在 run.json、明细及新表中声明，原宽表格式兼容。
网页数据页可选择旧实验、查看/下载 CSV；对当前实验可重建对齐数据。

analysis/visualization.ipynb 的 13 个单元已全部执行，验证副本为 runtime/visualization_verified.ipynb。
导出图为 runtime/closed_loop_experiment.png，八行共享 UTC 时间轴，包括阶梯设定点、风档和策略。
比较仅为给定工况统计，正式算法比较需固定初始条件、扰动和实验时长。

## 8. 验证结果

17 项单元/组件测试通过：原38/48测点、多通道、各线序编码、动作容量、RC热惯性/热负荷/门/风档、FC06/FC03、RBC/PID、未部署策略、安全限值/间隔、失败通信、故障回退重试、策略子进程超时与隔离、版本部署回滚、缺失/过期/无未来对齐和原CSV兼容。

22 项实际端到端检查通过：Node 登录/鉴权 → Python → 两台虚拟 Modbus 服务 → 机房响应 → CSV。
包括手册所列远程/来电自启/轮换/定时配置逐项写0和读回，Manual/RBC/PID不停机切换，MPC/DRL拒绝，策略保存/确认/部署/回滚，非法动作审计和CSV下载。
可机器读取的最终报告：runtime/e2e_report.json，实验目录见其中 run 字段；过程日志：runtime/e2e_process.log。

此外 Node 两个 JavaScript 文件语法检查、Python 编译检查、pip check 通过；Notebook 全单元执行通过。

## 9. 明确尚未完成的功能

- MPC 优化求解器与 DRL 真实权重/推理；当前保留接口并禁止激活，不产生随机替代动作。
- 实物 RTU、电气接线、红外学习和空调执行验证；本次只连接虚拟 TCP。
- 60组升级版实际容量及寄存器；V3.9未给出该协议，不作推断。
- 完整多用户/RBAC、TLS/学校VPN部署、独立OS低权限运行账户、生产报警与故障回退设计。
- 厂商特定的 Wi-Fi 功率计驱动、真实机房参数辨识及公平长期策略对照实验。

上述功能不影响当前本机模拟闭环验收；真实硬件模式仍被默认门禁拒绝。

## 10. 实物到货后的配置与核对

参考 PROTOCOL_REVIEW.md，已核对用户补充的 V3.9 手册，记录了版本条件和表格笔误。
在独立固件映射中确认机型、29/60码容量、发射写入值（手册仅示例学习写1）、功能关闭方式和学习码。
空调统一使用 configs/settings.monitor.json 的 cx_ir001.serial_port（默认 COM8、9600 8N1、地址 1）；旧 ac 串口硬件驱动已移除。传感器仍用 sensor_platform/config.py 的串口与 MEASUREMENTS。
重新审核 safety、温度/风档动作空间、服务器功率范围和独立报警。
完成全部人工确认、固件 verified_for_hardware、hardware 四项开关及显式环境授权后才允许创建真实串口驱动。
真实红外应答只能记 assumed_executed、execution_verified=false，不能视为已验证执行。

## 追加：九位成员账号

已新增9位成员独立登录、自愿凭当前密码改密、持久化scrypt哈希、admin成员重置以及操作者审计。用户库位于data/auth/；启动不重置已有密码。成员均可控制和部署，admin保留额外账号管理权限。完整名单和操作见USER_ACCOUNTS.md。该追加覆盖上文最初单账号和多用户未实现的旧交付状态。
