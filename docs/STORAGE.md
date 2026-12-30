# 平台数据存储

## 目标

平台采用一条连续时间线，不按进程启动创建 run/session ID。

- 重启平台继续写同一个 `data/platform.db`；
- 当前读数、控制动作、事件、服务器遥测写入同一个 SQLite 数据库；
- 切换控制模式/策略时新增 `control_segments` 时间段；
- 配置和设备结构按内容哈希保存快照，内容不变时不重复写。

## 数据库位置

```text
data/platform.db
data/platform.db-wal
data/platform.db-shm
data/snapshots/config_<hash>.json
data/snapshots/devices_<hash>.json
```

`PLAYGROUND_DB_PATH` 可覆盖数据库路径，自动化测试使用独立数据库。

## 表结构

### `control_segments`

一次控制模式/策略的连续运行段：

```sql
segment_id, mode, policy_id, policy_version, checkpoint,
started_at, ended_at, operator, parameters_json, config_hash, device_hash
```

启动时：

- 如果存在未结束段，且 mode / policy / config_hash / device_hash 一致，继续使用；
- 否则关闭旧段并创建新段。

因此普通重启不会新增段 ID；只有模式、策略或配置/设备结构变化时才新增。

### `samples`

传感器时间序列：

```sql
timestamp, read_at, sensor_id, sensor_name, location, slave_id, channel,
measurement, column_name, value, unit, quality, simulation_mode, segment_id
```

每轮采样追加，不按启动分表。

### `actions`

控制动作审计：

```sql
action_id, timestamp, segment_id, payload_json
```

`payload_json` 保留请求/发送/应答/生效时间、策略、版本、通信与执行状态。

### `events`

平台事件：

```sql
timestamp, segment_id, event, details_json, simulation_mode
```

启动、停止、策略切换、部署、回滚、通信失败、用户操作都写这里。

### `server_samples`

服务器硬件遥测，与传感器共用时间线和控制段：

```sql
timestamp, segment_id, payload_json
```

### `energy_samples`

实验室环境与能源快照（温湿度、CO2、光照、光伏、单车、蓄电池、负载）：

```sql
timestamp, segment_id, payload_json
```

### `trials`（预留）

正式策略对比实验时可使用；日常运行不需要。

## 采样与写入

`Runtime.sample_loop` 每 `sampling_interval`：

1. 轮询 Modbus；
2. 读取一次服务器遥测；
3. 在一个 SQLite 事务中写入该轮 `samples` 和 `server_samples`；
4. 更新内存中的当前读数和最近观测，供 `/status` 使用。

网页 `/status` 仍按 `web_poll_interval` 刷新，但不触发新的采样或写库。

## 能源与环境接口

`/status` 增加 `energy` 对象：

```text
lab.temperature_c / humidity_pct / co2_ppm / illuminance_lux
pv.power_w / energy_today_kwh / status
bike.power_w / energy_today_kwh / status
battery.soc_pct / power_w / status
loads.ac_power_w / other_it_power_w
devices[]
quality
```

模拟模式由 `energy_simulator.py` 生成；硬件模式下没有接口的字段保持空值，并由前端显示为 `—`。实验室温湿度优先取 `DEV_19`，CO2/光照/光伏功率优先取对应注册表测点，缺失时才使用模拟值或在硬件模式下留空。

## 运行数据接口

运行数据页直接查询 SQLite，不再需要选择实验目录或 CSV 文件：

- `/catalog` 返回按环境、服务器测点、空调、玻璃房壁、能源、服务器硬件分组的可选测点；
- `/series?from=<ISO时间>&to=<ISO时间>&series=<key1,key2>&segment_id=<可选>` 返回指定时间范围的曲线；
- `/export?from=<ISO时间>&to=<ISO时间>&series=<key1,key2>&source=<hardware|simulated>` 由服务端流式生成当前筛选范围的**原始采样 CSV**：不按 `MAX_SERIES_POINTS` 聚合、不截断 5000 条，按每个测点自身采样时间逐条导出（含失败/空值及质量标记）；需要 `download` 权限，访客返回 403，文件带 UTF-8 BOM 和 `runtime-raw-<起止UTC时间>.csv` 文件名；
- `/export/meta?from=...&to=...&series=...&source=...` 返回原始导出的测点数、估算采样间隔和预计记录数，供前端提示和格式校验；
- 历史查询使用独立只读 SQLite 连接（WAL），整月聚合或流式导出不会占用采样写入的锁，也不会阻塞 `/status`；
- `/series` 图表查询仍按时间跨度自动选择降采样桶（5 秒到 5 分钟），避免一次返回过多原始样本；运行数据页的“导出原始 CSV”与图表聚合相互独立，由浏览器直接流式下载，不把整月文件装入浏览器内存；
- `samples`、`energy_samples`、`server_samples` 均包含 `ts_ms` 毫秒时间戳及范围查询索引；
- 旧数据库首次启动时自动补充并回填 `ts_ms`，不需要手工迁移；
- 图表使用项目内 `web/public/vendor/echarts.min.js`，不依赖 CDN。

## 兼容接口

旧接口继续保留，供已有脚本和外部调用使用：

- `/status` 继续返回 `run`，值为当前 `segment_id`；
- `/runs` 返回 `control_segments` 的 segment_id 列表；
- `/history?file=readings.csv` 从 `samples` 查询并返回原来的明细字段；
- `/history?file=temperature.csv` 等从 `samples` 透视成宽表；
- `/history?file=actions.csv`、`control_events.csv` 从数据库查询；
- `/history?file=aligned_dataset.csv` 按数据库数据实时生成；
- `/download` 从数据库生成 CSV，不再依赖实验目录文件。

旧的 `outputs/<run>/` 目录保留为历史遗留数据，不再由新运行写入。需要时可另行导入数据库。

## 快照

`PlatformStorage.save_snapshot(kind, data)`：

1. 对配置/设备数据做稳定 JSON 序列化；
2. 计算 SHA-256 前 16 位；
3. 写入 `data/snapshots/<kind>_<hash>.json`；
4. 已存在则不重复写。

`control_segments.config_hash` / `device_hash` 指向对应快照。

## 重启行为

- 同一 Manual 模式、同一配置/设备：复用原 `segment_id`，只继续追加样本；
- 部署新策略或切换自动/手动：关闭旧段，开新段；
- 修改采样周期等数据相关配置：配置哈希变化，自动开新段；
- 普通重启不新增 run、session 或文件。

## 迁移

当前代码保留 `CsvStorage` 供旧命令行采集和单元测试使用。平台运行时使用 `PlatformStorage`。旧 CSV 历史仍可通过文件系统访问；后续如需统一查询，可写一次性导入脚本：

1. 读取旧 `outputs/<run>/readings.csv`；
2. 写入 `samples`，并按需为每个旧目录生成一个 legacy segment；
3. 保留原目录不删除。
