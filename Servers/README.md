# 浪潮 NF5468M6 遥测接口

`SERVER_01` 使用 CPU 0–1、NVIDIA L20 GPU 0–5 和 FAN 01–12 的固定槽位。

运行 `python Servers/receiver.py --bind <接收端本机IP>`，默认监听 TCP 8765。服务器采集程序每次发送一个 UTF-8 JSON 对象并加换行。接收端默认追加到本目录的 `server_metrics.jsonl`。正常采集建议每 5 秒发送一条。

| 字段 | 内容 |
|---|---|
| `timestamp` | 带时区的 ISO 8601 时间 |
| `hostname`、`model` | 主机名、服务器型号 |
| `power_state`、`hardware_alerts` | `on` 或 `off`，以及硬件告警文字数组 |
| `cpu.usage_percent` | 整机 CPU 利用率（%） |
| `cpu.packages` | 每颗 CPU 的 `socket_index`（0–1）、`usage_percent`、`temperature_c` |
| `memory` | `used_gib`、`total_gib`、`usage_percent` |
| `gpus` | 每卡的 `gpu_index`（0–5）、`gpu_name`、`gpu_utilization_percent`、`gpu_temperature_c`、`vram_used_mib`、`vram_total_mib`。也可保留 `gpu_power_w` 供历史记录使用 |
| `system_power_w` | 整机输入功率（W） |
| `fans` | 每个风扇的 `fan_index`（1–12）、`id`、`rpm`、`status`。兼容 `FAN 01` 形式的 `id` |
| `storage` | 按 `id` 区分的 `used_gib`、`total_gib`、`health` |
| `network` | 按 `id` 区分的 `rx_mbps`、`tx_mbps` |

风扇状态和磁盘健康可使用 `ok`、`warning` 或 `fault`。未采集字段可以省略，仪表盘显示为无读数。

`/status` 采用最后一条有效记录，按 `safety.stale_seconds` 判断是否过期。平台在模拟模式下收不到新鲜记录时，按 `sampling_interval` 生成完整的模拟快照，网页标注「模拟数据」。有新鲜实测记录后自动切回实测。模拟快照保存在响应中，实测日志只保留采集记录。
