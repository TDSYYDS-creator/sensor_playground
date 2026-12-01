// 三维绑定来自后端统一注册表，设备地址与通道只在 configs/devices.json 中维护。
// 同一物理位置只生成一个标记；温湿度或温度/风速在同一位置时合并到同一张卡片。
export function sensorMap(snapshot) {
  const groups = new Map();
  const order = { temperature: 0, humidity: 1, velocity: 2 };
  const measurementLabel = {
    temperature: '温度',
    humidity: '湿度',
    velocity: '风速',
    co2: 'CO2',
  };
  const historyMeasurements = new Set([
    'temperature', 'humidity', 'velocity', 'power', 'door',
  ]);

  for (const p of snapshot?.points ?? []) {
    if (!p.twin) continue;

    // 显式 group 用于服务器同一风口、空调出风/回风等跨设备合并。
    // 没有 group 时沿用原来的“同一设备 + 同一位置”规则。
    const key = p.twin.group
      ? `group:${p.twin.group}`
      : `${p.sensor_id}:${p.twin.objectName}:${p.twin.position.join(',')}`;
    let group = groups.get(key);

    if (!group) {
      group = {
        ...p.twin,
        id: key,
        label: p.twin.groupLabel || p.sensor_name,
        sensorId: p.sensor_id,
        measurement: p.twin.measurement || p.measurement,
        measurements: [],
        points: [],
      };
      groups.set(key, group);
    }

    if (!group.measurements.includes(p.measurement)) {
      group.measurements.push(p.measurement);
    }
    group.points.push({
      sensorId: p.sensor_id,
      measurement: p.measurement,
      channel: p.channel,
      column: p.column,
      unit: p.unit,
      label: p.twin.seriesLabel || measurementLabel[p.measurement] || null,
      history: historyMeasurements.has(p.measurement),
    });
  }

  for (const group of groups.values()) {
    group.points.sort((a, b) =>
      (order[a.measurement] ?? 99) - (order[b.measurement] ?? 99));
    group.measurements.sort((a, b) =>
      (order[a] ?? 99) - (order[b] ?? 99));
  }

  return [...groups.values()];
}
