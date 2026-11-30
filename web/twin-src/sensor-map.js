// 这个文件负责设置：标签名称、所属设备、位置、传感器编号、测量类型和通道。
// TODO: 这里需要标定真实的传感器标签，目前只是一个参考，还不是真实的传感器，这里需要好好完善一下，需要绑定实际编号，位置等
export const SENSOR_MAP = [
  {
    id: 'server-inlet-temperature-1',
    label: '服务器进风温度 1',
    objectName: 'Server_01',
    measurement: 'temperature',
    unit: '°C',

    // 填入实际编号，例如 'Sensor_22'。
    sensorId: null,
    channel: 1,

    // 在设备包围盒中的相对位置，使用 Three.js 坐标轴。
    // X：左右；Y：高度；Z：前后。
    // 0 = 最小边界，1 = 最大边界。
    position: [0.3, 0.65, 1.04],
  },
  {
    id: 'server-inlet-velocity-1',
    label: '服务器进风风速 1',
    objectName: 'Server_01',
    measurement: 'velocity',
    unit: 'm/s',
    sensorId: null,
    channel: 1,
    position: [0.7, 0.35, 1.04],
  },
  {
    id: 'server-outlet-temperature-1',
    label: '服务器出风温度 1',
    objectName: 'Server_01',
    measurement: 'temperature',
    unit: '°C',
    sensorId: null,
    channel: 1,
    position: [0.3, 0.65, -0.04],
  },
  {
    id: 'server-outlet-velocity-1',
    label: '服务器出风风速 1',
    objectName: 'Server_01',
    measurement: 'velocity',
    unit: 'm/s',
    sensorId: null,
    channel: 1,
    position: [0.7, 0.3, -0.04],
  },
  {
    id: 'ac-supply-velocity',
    label: '空调送风风速',
    objectName: 'Air_Conditioner_01',
    measurement: 'velocity',
    unit: 'm/s',

    // 使用你当前页面已经在读取的 s.fan_speed。
    source: 'fan_speed',
    position: [1.04, 0.15, 0.5],
  },
  {
    id: 'ac-supply-temperature',
    label: '空调送风温度',
    objectName: 'Air_Conditioner_01',
    measurement: 'temperature',
    unit: '°C',
    sensorId: null,
    channel: 1,
    position: [1.04, 0.35, 0.7],
  },
];