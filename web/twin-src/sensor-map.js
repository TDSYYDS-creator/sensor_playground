// 三维绑定来自后端统一注册表，设备地址与通道只在 configs/devices.json 中维护。
export function sensorMap(snapshot) {
  return (snapshot?.points ?? []).filter(p => p.twin).map(p => ({
    ...p.twin, id: p.id, label: p.sensor_name, sensorId: p.sensor_id,
    measurement: p.measurement, channel: p.channel, column: p.column, unit: p.unit,
  }));
}
