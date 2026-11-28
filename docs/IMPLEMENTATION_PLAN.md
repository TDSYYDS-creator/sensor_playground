# 闭环平台实施计划

已扫描原有全部 Python、requirements、README、接线说明、Notebook；无既有测试或厂家 PDF。
原链路：config.Measurement → SignalGenerator → sensor_simulator.build_context →
ModbusClient → polling.build_read_plan/poll_once → data_parser → CsvStorage → Notebook。
默认 38 个设备、48 个测点；保留测点定义、寄存器、编码、解析、宽表及历史 outputs。

1. 新增集中 JSON 配置、固件映射、动作空间、共享 RC 环境、FC03/FC06 空调模拟器及统一驱动。
2. 新增统一控制器、安全管理、串行控制调度、动作/事件日志、按真实读取时间向后对齐。
3. 新增独立 Python API、Node 代理与四页响应式 Dashboard；身份验证、策略受限子进程、版本验证/确认/部署/回滚。
4. 更新 Notebook、Windows/Conda 启停、文档；自动测试和端到端虚拟实验。

设计边界：本次仅连接 loopback TCP。硬件入口默认拒绝，需实物协议核对与显式授权。
上传策略使用无导入/无文件/无属性访问的 Python 子集解释器，不对网页代码调用 eval/exec。
MPC/DRL 提供接口，不生成伪策略。每次实验创建新目录，绝不覆盖历史。

## 已完成

- 四阶段实现与文件级修改已完成。
- 用户补充V3.9手册后已核对协议页，新增定时/轮换关闭和读回，并记录手册差异。
- 17项自动测试、22项端到端检查、Notebook全部13单元及实际浏览器验证通过。
- 使用与边界见 README.md、DELIVERY.md、PROTOCOL_REVIEW.md。
