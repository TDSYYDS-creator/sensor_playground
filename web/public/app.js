// Sangfor WebVPN rewrites property access using legacy octal literals; this classic script is non-strict.
const $ = id => document.getElementById(id);
let csrf = '',
  state = null,
  catalog = null,
  historyRows = [],
  noticeTimer,
  currentUser = null;
const cxTemperatureQueue = [];
const titles = {
  monitor: '实时监测',
  hvac: '空调控制',
  policy: '策略管理',
  data: '运行数据'
};

function esc(x) {
  return String(x ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  })[c]);
}

function notice(message, error = false) {
  $('notice').hidden = false;
  $('notice').textContent = message;
  $('notice').className = error ? 'error' : '';
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => $('notice').hidden = true, 9000);
}

async function api(route, data) {
  const r = await fetch(window.playgroundAppUrl('api' + route), {
    method: data === undefined ? 'GET' : 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf
    },
    body: data === undefined ? undefined : JSON.stringify(data),
    signal: AbortSignal.timeout(20000)
  });
  if (!(r.headers.get('Content-Type') || '').includes('application/json')) throw Error('登录或数据请求未返回有效响应，请确认学校VPN仍已登录，再刷新页面。');
  const result = await r.json();
  if (!r.ok) {
    if (r.status === 401 && !['/login', '/change-password', '/users/reset-password'].includes(route)) resetSessionView();
    const error = Error(result.error || '请求失败');
    error.status = r.status;
    throw error;
  }
  return result;
}

function resetSessionView() {
  csrf = '';
  currentUser = null;
  cxTemperatureQueue.length = 0;
  showCxTemperatureQueue();
  $('login').hidden = false;
  $('shell').hidden = true;
  $('userAdminButton').hidden = true;
  $('currentUserLabel').textContent = '';
}

function guarded(fn) {
  return async event => {
    event?.preventDefault();
    try {
      await fn(event);
    } catch (e) {
      notice(e.message, true);
    }
  };
}

function number(x, digits = 1) {
  return x === null || x === undefined ? '—' : Number(x).toFixed(digits);
}

function options(id, values, current) {
  const el = $(id),
    old = String(current ?? el.value);
  el.innerHTML = values.map(v => typeof v === 'object' ? `<option value="${esc(v.value)}" ${v.disabled ? 'disabled' : ''}>${esc(v.label)}</option>` : `<option>${esc(v)}</option>`).join('');
  if ([...el.options].some(o => o.value === old)) el.value = old;
}

function draw(canvas, rows, key, timeKey = 'timestamp') {
  const rect = canvas.getBoundingClientRect(),
    dpr = window.devicePixelRatio || 1,
    w = Math.max(280, rect.width),
    h = 260;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const c = canvas.getContext('2d');
  c.scale(dpr, dpr);
  c.clearRect(0, 0, w, h);
  const valid = rows.filter(r => r[key] !== null && r[key] !== '' && Number.isFinite(Number(r[key])));
  c.font = '11px Segoe UI';
  c.fillStyle = '#91a5b6';
  if (!valid.length) {
    c.fillText('等待有效观测数据…', 30, 100);
    return;
  }
  const vals = valid.map(r => Number(r[key])),
    min = Math.min(...vals) - .5,
    max = Math.max(...vals) + .5;
  const times = rows.map(r => new Date(r[timeKey]).getTime()),
    start = Math.min(...times),
    end = Math.max(...times);
  const X = t => 48 + (t - start) / Math.max(1, end - start) * (w - 70),
    Y = v => h - 35 - (v - min) / (max - min) * (h - 65);
  for (let i = 0; i < 5; i++) {
    const v = min + (max - min) * i / 4,
      y = Y(v);
    c.strokeStyle = '#2a3b48';
    c.beginPath();
    c.moveTo(45, y);
    c.lineTo(w - 15, y);
    c.stroke();
    c.fillText(v.toFixed(1), 2, y + 4);
  }
  c.strokeStyle = '#6ae5c1';
  c.lineWidth = 2;
  c.beginPath();
  let pen = false;
  for (const r of rows) {
    if (r[key] === null || r[key] === '' || !Number.isFinite(Number(r[key]))) {
      pen = false;
      continue;
    }
    const x = X(new Date(r[timeKey]).getTime()),
      y = Y(Number(r[key]));
    if (pen) c.lineTo(x, y);else c.moveTo(x, y);
    pen = true;
  }
  c.stroke();
  if (rows.length === 1) {
    c.beginPath();
    c.arc(X(start), Y(vals[0]), 3, 0, Math.PI * 2);
    c.fillStyle = '#6ae5c1';
    c.fill();
  }
  c.fillStyle = '#91a5b6';
  c.fillText(new Date(start).toLocaleTimeString(), 48, h - 8);
  c.fillText(new Date(end).toLocaleTimeString(), w - 90, h - 8);
}

let liveChartRequest = 0;

async function renderLiveChart(s) {
  const request = ++liveChartRequest;
  const metric = $('chartMetric').value;
  const canvas = $('liveChart');
  canvas.removeAttribute('title');

  if (metric !== 'supply_velocity' || s.sensor_profile === 'site') {
    draw(canvas, s.history, metric);
    return;
  }

  try {
    const query = new URLSearchParams({
      file: 'fan_speed_raw.csv',
      run: s.run,
      limit: '300'
    });
    const result = await api('/history?' + query);
    if (request !== liveChartRequest) return;

    const rows = result.rows.map(row => ({
      timestamp: row.timestamp,
      value: row.quality === 'ok' && row.value != null &&
        String(row.value).trim() !== '' && Number.isFinite(Number(row.value))
        ? Number(row.value)
        : 0
    })).filter(row => Number.isFinite(new Date(row.timestamp).getTime()));

    draw(canvas, rows, 'value');
  } catch (error) {
    if (request !== liveChartRequest) return;
    draw(canvas, [], 'value');
    canvas.title = '真实风速历史读取失败：' + error.message;
  }
}

const serverStatusText = {
  online: '在线', on: '开机', off: '已关机', alert: '硬件告警',
  ok: '正常', fault: '故障', warning: '告警', offline: '离线',
};
const serverComponents = {
  cpu: Array.from({ length: 2 }, (_, index) => index),
  gpu: Array.from({ length: 6 }, (_, index) => index),
};
let latestServerSample = {};
let serverHistoryRequest = 0;

function serverValue(value, unit, digits = 0) {
  return Number.isFinite(value) ? `${number(value, digits)} ${unit}` : '—';
}

function serverCapacity(used, total) {
  if (!Number.isFinite(used) && !Number.isFinite(total)) return '—';
  return `${Number.isFinite(used) ? number(used, 1) : '—'} / ${Number.isFinite(total) ? number(total, 1) : '—'} GiB`;
}

function serverPercent(used, total) {
  return Number.isFinite(used) && Number.isFinite(total) && total > 0 ? used / total * 100 : null;
}

function serverList(value) {
  return Array.isArray(value) ? value.filter(item => item && typeof item === 'object') : [];
}

function serverPart(sample, kind, index) {
  const parts = kind === 'cpu' ? sample.cpu?.packages : sample.gpus;
  const key = kind === 'cpu' ? 'socket_index' : 'gpu_index';
  return serverList(parts).find(part => part[key] === index) || {};
}

function serverChip(kind, index, data) {
  const gpu = kind === 'gpu';
  const usage = gpu ? data.gpu_utilization_percent : data.usage_percent;
  const temperature = gpu ? data.gpu_temperature_c : data.temperature_c;
  const vramUsed = Number.isFinite(data.vram_used_mib) ? data.vram_used_mib / 1024 : null;
  const vramTotal = Number.isFinite(data.vram_total_mib) ? data.vram_total_mib / 1024 : null;
  return `
    <article class="server-chip">
      <div class="server-chip-heading">
        <strong>${kind.toUpperCase()} ${index}</strong>
        <span>${serverValue(temperature, '°C', 1)}</span>
      </div>
      <div class="server-chip-label"><span>利用率</span><strong>${serverValue(usage, '%', 1)}</strong></div>
      ${Number.isFinite(usage) ? `<progress max="100" value="${usage}" aria-label="利用率"></progress>` : ''}
      ${kind === 'cpu' ? `
        <div class="server-chip-label">
          <span>功率</span>
          <strong>${serverValue(data.package_power_w, 'W', 1)}</strong>
        </div>
      ` : ''}
      ${kind === 'gpu' ? `
        <div class="server-chip-label">
          <span>功率</span>
          <strong>${serverValue(data.gpu_power_w, 'W', 1)}</strong>
        </div>
      ` : ''}
      ${gpu ? `<div class="server-chip-details">
        <span>显存 <strong>${serverCapacity(vramUsed, vramTotal)}</strong></span>
        <span>显存占用 <strong>${serverValue(serverPercent(vramUsed, vramTotal), '%', 1)}</strong></span>
      </div>` : ''}
      ${data.alert ? `<div class="server-chip-alert">${esc(data.alert)}</div>` : ''}
    </article>`;
}

function serverPeripheral(id, rows, describe) {
  $(id).innerHTML = rows.length ? rows.map(item => {
    const { value, alert, percentage } = describe(item);
    return `<div class="server-peripheral-row">
      ${id === 'serverStorage' && item.id === '/'
        ? ''
        : `<strong>${esc(item.id || '—')}</strong>`}
      <span class="${alert ? 'server-chip-alert' : 'server-meta'}">${esc(value)}</span>
      ${Number.isFinite(percentage) ? `<progress max="100" value="${percentage}" aria-label="存储占用率"></progress>` : ''}
    </div>`;
  }).join('') : '<p class="server-meta">未采集</p>';
}

function renderServerFans(values) {
  const fans = new Map(serverList(values).map(fan => [
    fan.fan_index ?? Number(/^fan[ _-]*([0-9]+)$/i.exec(fan.id)?.[1]), fan,
  ]));
  $('serverFans').innerHTML = Array.from({ length: 12 }, (_, offset) => {
    const index = offset + 1;
    const fan = fans.get(index) || {};
    const hasSpeed = [fan.rpm, fan.rotor_a_rpm, fan.rotor_b_rpm].some(Number.isFinite);
    const status = serverStatusText[fan.status] || (hasSpeed ? '状态未知' : '未采集');
    const alert = ['fault', 'warning', 'alert', 'offline'].includes(fan.status);
    return `<article class="server-fan">
      <div class="server-chip-heading">
        <strong>FAN ${String(index).padStart(2, '0')}</strong>
        <span class="${alert ? 'server-chip-alert' : 'server-meta'}"></span>
      </div>
      <div class="server-fan-rotors">
        <div>
          <span class="server-meta">转子 A</span>
          <div class="server-fan-speed">
            ${Number.isFinite(fan.rotor_a_rpm) ? serverValue(fan.rotor_a_rpm, 'RPM') : '——'}
          </div>
        </div>
        <div>
          <span class="server-meta">转子 B</span>
          <div class="server-fan-speed">
            ${Number.isFinite(fan.rotor_b_rpm) ? serverValue(fan.rotor_b_rpm, 'RPM') : '——'}
          </div>
        </div>
      </div>
    </article>`;
  }).join('');
  const count = Array.from({ length: 12 }, (_, index) => fans.get(index + 1))
    .filter(fan => Number.isFinite(fan?.rpm)).length;
  // $('serverFanCount').textContent = `${count}`;  # 内部风扇数量
}

function renderServerTelemetry(telemetry = {}) {
  const { quality, timestamp, sample = {} } = telemetry;
  latestServerSample = sample;
  const collectionStatus = {
    ok: '采集在线', stale: '历史快照 · 采集离线', invalid: '采集数据异常', offline: '采集连接中断',
    missing: '等待服务器遥测',
    // simulated: '模拟数据',
  }[quality];
  $('serverStatus').textContent = collectionStatus;
  const collectedAt = Number.isFinite(timestamp)
    ? new Date(timestamp).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : '—';
  const hasSystemReadings = [
    sample.cpu?.usage_percent, sample.memory?.used_gib, sample.memory?.usage_percent,
  ].some(Number.isFinite) || serverList(sample.gpus).some(gpu =>
    [gpu.gpu_utilization_percent, gpu.vram_used_mib].some(Number.isFinite));
  let powerState = null;
  if (quality === 'ok' || quality === 'simulated') {
    if (sample.power_state === 'on' || sample.power_state === 'off') {
      powerState = sample.power_state;
    } else if (quality === 'ok' && hasSystemReadings) {
      powerState = 'on';
    }
  }
  const metadata = $('serverMetadata');
  metadata.dataset.quality = quality || 'missing';
  metadata.textContent = [
    collectionStatus, `开关机状态： ${serverStatusText[powerState] || '未知'}`,
    `最后采集 ${collectedAt}`,
  ].filter(Boolean).join(' · ');
  const alerts = Array.isArray(sample.hardware_alerts) ? sample.hardware_alerts.filter(item => typeof item === 'string' && item) : [];
  const alertText = $('serverAlerts');
  const hardwareAlert = alerts.length ? alerts.join('；')
    : Array.isArray(sample.hardware_alerts) ? '无硬件告警' : '硬件告警未采集';
  // alertText.textContent = `硬件状态 · ${hardwareAlert}${sample.gpu_error ? ` · GPU 采集错误 ${sample.gpu_error}` : ''}`;
  // alertText.classList.toggle('server-chip-alert', Boolean(alerts.length || sample.gpu_error));

  for (const kind of ['cpu', 'gpu']) {
    $(kind === 'cpu' ? 'serverCpu' : 'serverGpu').innerHTML = serverComponents[kind].map(index =>
      serverChip(kind, index, serverPart(sample, kind, index))
    ).join('');
  }
  $('serverPower').textContent = serverValue(sample.system_power_w, 'W');
  const memory = sample.memory || {};
  const metrics = [
    ['整机 CPU 利用率', serverValue(sample.cpu?.usage_percent, '%', 1), sample.cpu?.usage_percent],
    ['内存已用 / 总量', serverCapacity(memory.used_gib, memory.total_gib),
      memory.usage_percent ?? serverPercent(memory.used_gib, memory.total_gib), true],
  ];
  $('serverCpuSummary').innerHTML = metrics.map(([label, value, percentage, showPercentage]) => `
  <div class="server-metric">
    <div class="server-metric-label">
      <span>${label}</span>
      ${showPercentage && Number.isFinite(percentage)
        ? `<small>${serverValue(percentage, '%', 1)}</small>`
        : ''}
    </div>
    <strong>${value}</strong>
    ${Number.isFinite(percentage) ? `<progress max="100" value="${percentage}" aria-label="${label}"></progress>` : ''}
    </div>`).join('');

  renderServerFans(sample.fans);
  serverPeripheral('serverStorage', serverList(sample.storage), disk => {
    const percentage = disk.usage_percent ?? serverPercent(disk.used_gib, disk.total_gib);
    return {
      value: [
          serverCapacity(disk.used_gib, disk.total_gib),
          serverValue(percentage, '%', 1),
          // disk.health === 'ok' ? '' : (serverStatusText[disk.health] || '健康状态未知'),
        ].filter(Boolean).join(' · '),
      percentage,
      alert: ['fault', 'warning', 'alert'].includes(disk.health),
    };
  });
  serverPeripheral('serverNetwork', serverList(sample.network), nic => ({
    value: `接收 ${serverValue(nic.rx_mbps, 'Mbps', 1)} · 发送 ${serverValue(nic.tx_mbps, 'Mbps', 1)}`,
  })); 
}

const energyDeviceStatus = {
  online: '在线',
  offline: '离线',
  warning: '告警',
  fault: '故障',
  unknown: '未接入',
};

const energyQualityText = {
  ok: '实测数据',
  simulated: '模拟数据',
  partial: '部分实测',
  mixed: '实测与模拟补位',
  not_connected: '未接入',
};

function energyText(value, digits = 1) {
  if (value === null || value === undefined || value === '') return '—';
  const numeric = Number(value);
  return Number.isFinite(numeric)
    ? numeric.toLocaleString('zh-CN', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
    : '—';
}

function energySet(id, value) {
  const element = $(id);
  if (element) element.textContent = value;
}

function renderEnergy(energy) {
  const badge = $('energyQuality');
  const updated = $('energyUpdated');
  const devices = $('energyDevices');
  if (!energy) {
    badge.textContent = '等待数据';
    badge.dataset.quality = 'not_connected';
    updated.textContent = '';
    devices.innerHTML = '<span class="energy-note">等待数据</span>';
    return;
  }

  const lab = energy.lab || {};
  const pv = energy.pv || {};
  const bike = energy.bike || {};
  const battery = energy.battery || {};
  const loads = energy.loads || {};
  const sources = energy.sources || {};
  const metric = (id, key, value, digits, signed = false) => {
    energySet(id, (signed && value > 0 ? '+' : '') + energyText(value, digits));
    if (sources[key] === 'simulated') {
      const label = document.createElement('small');
      label.className = 'energy-note';
      label.textContent = ' 模拟';
      $(id)?.append(label);
    }
  };

  metric('energyLabTemp', 'lab.temperature_c', lab.temperature_c, 1);
  metric('energyLabHumidity', 'lab.humidity_pct', lab.humidity_pct, 1);
  metric('energyCo2', 'lab.co2_ppm', lab.co2_ppm, 0);
  metric('energyOutdoorCo2', 'lab.co2_outdoor_ppm', lab.co2_outdoor_ppm, 0);
  metric('energyLight', 'lab.illuminance_lux', lab.illuminance_lux, 0);

  metric('energyPvPower', 'pv.power_w', pv.power_w, 0);
  metric('energyPvToday', 'pv.energy_today_kwh', pv.energy_today_kwh, 2);
  metric('energyBikePower', 'bike.power_w', bike.power_w, 0);
  metric('energyBikeToday', 'bike.energy_today_kwh', bike.energy_today_kwh, 2);

  metric('energyBatterySoc', 'battery.soc_pct', battery.soc_pct, 1);
  metric('energyAcPower', 'loads.ac_power_w', loads.ac_power_w, 0);
  metric('energyItPower', 'loads.other_it_power_w', loads.other_it_power_w, 0);
  metric('energyServerMeterPower', 'loads.server_power_w', loads.server_power_w, 0);
  metric('energyReserveMeterPower', 'loads.reserve_power_w', loads.reserve_power_w, 0);
  $('energyServerMeter').hidden = loads.server_power_w == null;
  $('energyReserveMeter').hidden = loads.reserve_power_w == null;

  const batteryBar = $('energyBatteryBar');
  const soc = Number(battery.soc_pct);
  batteryBar.value = Number.isFinite(soc) ? Math.max(0, Math.min(100, soc)) : 0;

  const batteryPower = battery.power_w === null || battery.power_w === undefined || battery.power_w === ''
    ? NaN
    : Number(battery.power_w);
  if (Number.isFinite(batteryPower)) {
    const state = batteryPower > 5 ? '充电' : batteryPower < -5 ? '放电' : '待机';
    energySet('energyBatteryState', state);
    metric('energyBatteryPower', 'battery.power_w', batteryPower, 0, true);
  } else {
    energySet('energyBatteryState', '未接入');
    energySet('energyBatteryPower', '—');
  }

  const pvStatus = pv.status || 'unknown';
  const pvBadge = $('energyPvStatus');
  pvBadge.textContent = energyDeviceStatus[pvStatus] || pvStatus;
  pvBadge.className = `energy-chip is-${pvStatus}`;

  const quality = energy.quality || 'not_connected';
  badge.textContent = energyQualityText[quality] || quality;
  badge.dataset.quality = quality;

  const stamp = energy.timestamp ? new Date(energy.timestamp) : null;
  updated.textContent = stamp && Number.isFinite(stamp.getTime())
    ? `更新于 ${stamp.toLocaleTimeString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })}`
    : '';

  const rows = Array.isArray(energy.devices) ? energy.devices : [];
  devices.replaceChildren(...rows.map(device => {
    const status = device.status || 'unknown';
    const item = document.createElement('span');
    item.className = `energy-device is-${status}`;
    item.textContent = `${device.label || device.key || '设备'} · ${energyDeviceStatus[status] || status}`;
    return item;
  }));
  if (!rows.length) devices.innerHTML = '<span class="energy-note">暂无设备状态</span>';
}

function serverHistoryMetrics() {
  const metrics = [
    ['整机 CPU 利用率 (%)', sample => sample.cpu?.usage_percent],
    ['内存利用率 (%)', sample => sample.memory?.usage_percent],
    ['整机输入功率 (W)', sample => sample.system_power_w],
  ];
  for (const index of serverComponents.cpu) {
    metrics.push([`CPU ${index} 封装温度 (°C)`, sample => serverPart(sample, 'cpu', index).temperature_c]);
  }
  for (const index of serverComponents.gpu) {
    for (const [label, key, scale] of [
      ['利用率 (%)', 'gpu_utilization_percent', 1], ['核心温度 (°C)', 'gpu_temperature_c', 1],
      ['显存已用 (GiB)', 'vram_used_mib', 1024], ['功耗 (W)', 'gpu_power_w', 1],
    ]) {
      metrics.push([`GPU ${index} ${label}`, sample => {
        const value = serverPart(sample, 'gpu', index)[key];
        return Number.isFinite(value) ? value / scale : null;
      }]);
    }
  }
  for (const { id } of serverList(latestServerSample.network)) {
    for (const [label, key] of [['接收', 'rx_mbps'], ['发送', 'tx_mbps']]) {
      metrics.push([`${id} ${label} (Mbps)`, sample => serverList(sample.network).find(nic => nic.id === id)?.[key]]);
    }
  }
  return metrics;
}

$('serverOpenHistory').onclick = async () => {
  const dialog = $('serverHistory');
  const chart = $('serverHistoryChart');
  const status = $('serverHistoryStatus');
  const picker = $('serverHistoryMetric');
  const request = ++serverHistoryRequest;
  picker.disabled = true;
  const metrics = serverHistoryMetrics();
  options('serverHistoryMetric', metrics.map(([label], index) => ({ value: index, label })), '0');
  const preset = window.serverHistoryPreset || '';
  window.serverHistoryPreset = '';
  const presetIndex = preset ? metrics.findIndex(([label]) => label === preset) : -1;
  if (presetIndex >= 0) picker.value = String(presetIndex);
  chart.hidden = true;
  status.textContent = '正在读取最近 300 条采集记录…';
  dialog.showModal();
  try {
    const result = await api('/server-history');
    if (request !== serverHistoryRequest || !dialog.open) return;
    const render = () => {
      const read = metrics[Number(picker.value)][1];
      const rows = result.rows.map(({ timestamp, sample }) => {
        const value = read(sample);
        return { timestamp, value: Number.isFinite(value) ? value : null };
      });
      chart.hidden = !rows.some(row => row.value !== null);
      status.textContent = chart.hidden ? '该指标暂无历史采集记录' : '数据来源 · 服务器采集日志';
      if (!chart.hidden && dialog.open) draw(chart, rows, 'value');
    };
    picker.onchange = render;
    picker.disabled = false;
    render();
  } catch (error) {
    if (request !== serverHistoryRequest || !dialog.open) return;
    status.textContent = `读取历史失败 · ${error.message}`;
  }
};

function renderStatus(s) {
  const webPollInput = $('webPollInterval');
  if (Number.isFinite(s.intervals.web_poll_interval)) {
    if (!Number.isFinite(state?.intervals.web_poll_interval)) {
      webPollInput.value = s.intervals.web_poll_interval;
    }
    setStatusPolling(s.intervals.web_poll_interval);
  }
  state = s;
  renderServerTelemetry(s.server_telemetry);
  renderEnergy(s.energy);
  // 缓存最近一次状态，解决模型晚于状态数据加载的问题。
  window.twinTelemetry = {
    data: s,
    receivedAt: Date.now(),
  };

  // 通知三维标签更新，不增加新的接口轮询。
  window.dispatchEvent(new Event('twin:telemetry'));

  if (!$('windReading')) {
    const panel = document.createElement('div');
    panel.id = 'windReading';
    panel.className = 'panel';
    $('energyOverview').before(panel);
  }
  // 风速数值显示
  const w = s.fan_speed || {};
  // $('windReading').hidden = !w.enabled;
  // if (w.enabled) $('windReading').textContent = `真实风速传感器 · 地址 ${w.address} · ${w.quality} | ${w.quality === 'ok' ? Number(w.value).toFixed(1) + ' m/s' : w.quality === 'raw_unverified' ? '原始值 ' + (w.raw ?? '—') + '（协议待确认）' : '暂无有效风速'} | ${w.timestamp || '尚未采集'} ${w.error || ''}`;
  $('windReading').hidden = true;

  if (w.enabled) {
    const hasReading =
      w.quality === 'ok' || w.quality === 'raw_unverified';

    let reading = '暂无有效风速';

    if (w.quality === 'ok') {
      reading = Number(w.value).toFixed(1) + ' m/s';
    } else if (w.quality === 'raw_unverified') {
      reading = '原始值 ' + (w.raw ?? '—') + '（协议待确认）';
    }

    // 只有采集到数据且时间有效时，才显示北京时间。
    let timeText = '';

    if (hasReading && w.timestamp) {
      const date = new Date(w.timestamp);

      if (!Number.isNaN(date.getTime())) {
        timeText = ' | ' + date.toLocaleString('zh-CN', {
          timeZone: 'Asia/Shanghai',
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hourCycle: 'h23',
        }) + ' 北京时间';
      }
    }

    const errorText = w.error ? ' | ' + w.error : '';

    // $('windReading').textContent =
    //   `风速: ` +
    //   ` | ${reading}${timeText}${errorText}`;
  }
  
  
  /* ========================================================
   * 数据设置
   * ======================================================== */
  
  const o = s.observation,
    c = s.control;

  
  // 按传感器编号、测量类型和通道读取有效数值。
  function pointValue(sensorId, measurement, channel) {
    if (!sensorId) return null;

    const column = channel === 1
      ? sensorId
      : `${sensorId}_CH${channel}`;

    const point = s.points.find(p =>
      p.sensor_id === sensorId &&
      p.measurement === measurement &&
      (channel === undefined || p.column === column)
    );

    return point?.quality === 'ok' &&
      point.value != null &&
      Number.isFinite(Number(point.value))
        ? Number(point.value)
        : null;
  }

  // 环境与能源数据由后端 energy 字段提供，在 renderEnergy 中渲染。

  // 设置观测正常/异常判断
  // $('connection').textContent = Object.keys(s.worker_errors).length ? '部分模块故障' : o.healthy ? `● 观测正常` : '● 观测异常';
  // $('connection').className = 'status' + (o.healthy ? '' : ' error');

  const hasWorkerErrors = Object.keys(s.worker_errors).length > 0;
  const doorIsOpen = o.door_open === 1;

  const connection = $('connection');
  connection.textContent = hasWorkerErrors
    ? '● 部分模块故障'
    : doorIsOpen
      ? '● 观测异常 · 机房门已打开'
      : o.healthy
        ? '● 观测正常'
        : '● 观测异常';
  connection.className =
    hasWorkerErrors || doorIsOpen || !o.healthy ? 'status error' : 'status';


  // 北京时间
  $('clock').textContent = new Date(o.timestamp).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
});
  $('runLabel').textContent = '实验 ' + s.run;
  const qualityText = {ok:'正常',waiting:'等待采样',not_installed:'未确认安装',protocol_pending:'协议待补充',channel_pending:'通道待绑定',sensor_fault:'探头断线或故障',stale:'数据过期',disabled:'已停用'};
  $('deviceRows').innerHTML = s.points.map((p,i) => `<tr><td>${esc(p.sensor_name || p.sensor_id)}<br><small>${esc(p.sensor_id)} / ${p.slave_id}${p.channel ? ' · CH'+p.channel : ''}</small></td><td>${esc(p.measurement)}</td><td>${esc(p.location)}${p.twin ? p.twin.confirmed ? '' : ' · 三维位置待确认' : ' · 三维位置待绑定'}</td><td>${number(p.value,2)} ${esc(p.unit)}<br><small>${p.source === 'hardware' ? '实测' : '模拟'}${p.installed === false ? ' · 安装待确认' : ''}</small></td><td class="${p.quality === 'ok' ? 'ok' : 'bad'}">${esc(qualityText[p.quality] || p.quality)}</td><td>${p.read_at ? new Date(p.read_at).toLocaleTimeString() : '—'} <button type="button" data-point-history="${i}">历史</button></td></tr>`).join('');
  if (!$('setpoint').options.length) {
    options('setpoint', s.actions.temperatures, 24);
    options('fan', s.actions.fans, 'Medium');
    $('samplingInterval').value = s.intervals.sampling_interval;
    $('controlInterval').value = s.intervals.control_interval;
  }
  const record = c.last_record || {};
  const info = {
    '当前策略': c.policy,
    // '策略版本': c.version,
    '自动调度': c.automatic ? '运行' : '停用',
    // '手动接管': c.manual_override ? '是' : '否',
    // '保持动作': JSON.stringify(c.action),
    // 'Modbus 通信': record.communication_success === true ? '已应答' : record.execution_status === 'held' ? '保持上次指令' : record.execution_status || '尚无指令',
    // '执行确认': c.uncertain ? '状态不确定' : record.execution_status || '尚无确认',
    // '最后操作来源': record.control_source || '—'
  };
  $('controlStatus').innerHTML = Object.entries(info).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  renderLiveChart(s);
  renderCx(s);
}

async function refreshPolicies() {
  catalog = await api('/policies');
  const policies = catalog.policies;
  options('controlPolicy', policies.filter(p => p.deployed).map(p => ({
    value: p.name,
    label: p.name // + (p.deployed ? '' : ' · 未部署')
  })));
  options('editPolicy', policies.map(p => p.name));
  $('policyCatalog').innerHTML = policies.map(p => `<span>${esc(p.name)} · ${p.deployed ? '可用' : '未部署'}</span>`).join('');
  refreshVersions();
}

function refreshVersions() {
  const p = catalog?.policies.find(p => p.name === $('editPolicy').value);
  options('versionSelect', (p?.versions || []).map(v => ({
    value: v.version,
    label: `${v.created_at} · ${v.version.slice(0, 8)} · ${v.validation_cases.length} 工况通过`
  })));
  $('confirmDeploy').checked = false;
}

async function refreshSegments() {
  const r = await api('/runs');
  const select = $('dataSegment');
  if (!select) return;
  const current = select.value;
  select.innerHTML = '<option value="">全部控制段</option>' + r.runs
    .map(run => `<option value="${esc(run)}">${esc(run)}</option>`)
    .join('');
  select.value = current;
}

async function start() {
  const session = await api('/session');
  csrf = session.csrf;
  currentUser = session;
  $('currentUserLabel').textContent = session.username + ' · ' + (session.role === 'admin' ? '管理员' : '成员 · 可控制和部署');
  $('userAdminButton').hidden = session.role !== 'admin';
  $('login').hidden = true;
  $('shell').hidden = false;
  await poll();
  await refreshPolicies();
  await refreshSegments();
  $('policyCode').value = catalog.template;
}

async function poll() {
  try {
    renderStatus(await api('/status'));
    $('connection').removeAttribute('title');
  } catch (e) {
    renderServerTelemetry({ quality: 'offline' });
    $('connection').textContent = e.status === 502 ? '数据服务未连接' : e.status === 401 ? '请重新登录' : '网页连接中断';
    $('connection').title = e.message;
    $('connection').className = 'status error';
  }
}

$('loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const r = await api('/login', {
      username: $('username').value,
      password: $('password').value
    });
    csrf = r.csrf;
    $('password').value = '';
    await start();
  } catch (err) {
    $('loginError').textContent = err.message;
  }
});

$('logout').onclick = guarded(async () => {
  await api('/logout', {});
  resetSessionView();
});

function openPasswordDialog() {
  const form = $('passwordForm');
  form.reset();
  $('passwordMessage').textContent = '';
  $('passwordUsername').value = currentUser ? currentUser.username : $('username').value;
  $('passwordUsername').readOnly = Boolean(currentUser);
  $('passwordDialog').showModal();
}

$('changePasswordFromLogin').onclick = openPasswordDialog;

$('changePasswordFromShell').onclick = openPasswordDialog;

$('passwordCancel').onclick = () => $('passwordDialog').close();

$('passwordDialog').addEventListener('close', () => {
  $('passwordForm').reset();
  $('passwordMessage').textContent = '';
});

$('passwordForm').onsubmit = async event => {
  event.preventDefault();
  $('passwordSave').disabled = true;
  $('passwordMessage').textContent = '正在保存…';
  try {
    const result = await api('/change-password', {
      username: $('passwordUsername').value,
      current_password: $('currentPassword').value,
      new_password: $('newPassword').value,
      confirm_password: $('confirmNewPassword').value
    });
    $('passwordDialog').close();
    resetSessionView();
    $('username').value = result.username;
    $('password').value = '';
    $('loginError').textContent = '密码已更新，请使用新密码登录。';
  } catch (error) {
    $('passwordMessage').textContent = error.message;
  } finally {
    $('passwordSave').disabled = false;
  }
};

async function refreshAccounts() {
  const result = await api('/users');
  $('accountRows').innerHTML = result.users.map(user => `<tr><td>${esc(user.username)}</td><td>${user.role === 'admin' ? '管理员' : '空调控制 / 策略部署'}</td><td>${user.initial_password ? '尚未主动改密' : '已重新设置'}</td><td>${esc(new Date(user.password_changed_at).toLocaleString())}</td></tr>`).join('');
  options('resetUsername', result.users.filter(user => user.role !== 'admin').map(user => user.username));
}

$('userAdminButton').onclick = guarded(async () => {
  await refreshAccounts();
  $('resetPasswordForm').reset();
  $('resetPasswordMessage').textContent = '';
  $('temporaryPassword').textContent = '';
  $('temporaryPasswordBox').hidden = true;
  $('accountDialog').showModal();
});

$('accountClose').onclick = () => $('accountDialog').close();

$('accountDialog').addEventListener('close', () => {
  $('resetPasswordForm').reset();
  $('temporaryPassword').textContent = '';
  $('temporaryPasswordBox').hidden = true;
  $('resetPasswordMessage').textContent = '';
});

$('resetPasswordForm').onsubmit = async event => {
  event.preventDefault();
  if (!$('confirmReset').checked) return;
  $('resetPasswordSave').disabled = true;
  $('resetPasswordMessage').textContent = '正在重置…';
  $('temporaryPassword').textContent = '';
  $('temporaryPasswordBox').hidden = true;
  try {
    const result = await api('/users/reset-password', {
      username: $('resetUsername').value,
      admin_password: $('resetAdminPassword').value
    });
    $('resetAdminPassword').value = '';
    $('confirmReset').checked = false;
    $('temporaryPassword').textContent = result.temporary_password;
    $('temporaryPasswordBox').hidden = false;
    $('resetPasswordMessage').textContent = result.user.username + ' 的密码已重置。';
    await refreshAccounts();
  } catch (error) {
    $('resetPasswordMessage').textContent = error.message;
  } finally {
    $('resetPasswordSave').disabled = false;
  }
};

document.querySelectorAll('nav button').forEach(b => b.onclick = guarded(async () => {
  document.querySelectorAll('.page').forEach(p => p.hidden = p.id !== b.dataset.page);
  document.querySelectorAll('nav button').forEach(n => n.classList.toggle('active', n === b));
  $('pageTitle').textContent = titles[b.dataset.page];
  if (b.dataset.page === 'policy') await refreshPolicies();
  if (b.dataset.page === 'data') await openDataPage();
  if (b.dataset.page === 'monitor' && state) renderLiveChart(state);
}));

$('manualForm').onsubmit = guarded(async () => {
  const r = await api('/manual', {
    action: {
      T_set: Number($('setpoint').value),
      fan_level: $('fan').value,
      ac_on: $('acOn').checked,
      ac_mode: 'cool'
    }
  });
  notice(`${r.execution_status}${r.error ? ': ' + r.error : ''}`, ['rejected', 'uncertain'].includes(r.execution_status));
  await poll();
});

$('controlForm').onsubmit = guarded(async () => {
  if (!state) return notice('正在读取空调控制状态，请稍后再试。', true);
  if (state.ac_mode !== 'cx_ir001' && (state.control_enabled === false || state.cx_ir001?.enabled === true)) {
    return notice('当前模式不支持自动控制策略。', true);
  }
  const policy = $('controlPolicy').value;
  if (!policy) return notice('请选择控制策略。', true);
  if (catalog?.policies.find(item => item.name === policy)?.deployed === false) {
    return notice('该策略尚未部署，请先在策略管理页部署。', true);
  }
  await api('/control', {
    policy,
    parameters: JSON.parse($('controlParams').value),
    automatic: $('automatic').checked
  });
  notice('策略与参数已应用');
  await poll();
});

$('intervalForm').onsubmit = guarded(async () => {
  const intervals = {
    sampling_interval: Number($('samplingInterval').value),
    control_interval: Number($('controlInterval').value),
    web_poll_interval: Number($('webPollInterval').value)
  };
  const saved = await api('/intervals', intervals);
  if (Number.isFinite(saved.web_poll_interval)) setStatusPolling(saved.web_poll_interval);
  notice('周期已更新');
});

$('disturbanceForm').onsubmit = guarded(async () => {
  await api('/disturbances', {
    server_powers: JSON.parse($('serverPowers').value),
    outdoor_temperature: Number($('outdoor').value),
    door_open: $('doorOpen').checked
  });
  notice('虚拟扰动已更新');
});

$('chartMetric').onchange = () => state && renderLiveChart(state);

$('refreshPolicies').onclick = guarded(refreshPolicies);

$('editPolicy').onchange = refreshVersions;

$('viewSource').onclick = guarded(async () => {
  $('policyCode').value = (await api('/policies/source?name=' + encodeURIComponent($('editPolicy').value))).source;
  $('policyName').value = $('editPolicy').value;
  notice('已载入当前代码；内置类接口供查看，新版本请使用受限 decide(context) 模板。');
});

$('useTemplate').onclick = () => {
  $('policyCode').value = catalog.template;
};

$('codeUpload').onchange = guarded(async () => {
  const f = $('codeUpload').files[0];
  if (f.size > 16000) throw Error('策略文件超过 16KB');
  $('policyCode').value = await f.text();
  $('policyName').value = f.name.replace(/\.py$/, '').replace(/[^A-Za-z0-9_-]/g, '');
});

$('configUpload').onchange = guarded(async () => {
  const f = $('configUpload').files[0];
  if (f.size > 8000) throw Error('参数文件超过 8KB');
  $('policyParams').value = JSON.stringify(JSON.parse(await f.text()), null, 2);
});

$('savePolicy').onclick = guarded(async () => {
  const v = await api('/policies/save', {
    name: $('policyName').value,
    source: $('policyCode').value,
    parameters: JSON.parse($('policyParams').value)
  });
  $('validationReport').textContent = `语法、接口、${v.validation_cases.length} 个工况与 ${v.closed_loop_validation.duration_seconds} 秒虚拟闭环试跑通过。版本 ${v.version}，尚未部署。`;
  await refreshPolicies();
  $('editPolicy').value = v.name;
  refreshVersions();
  $('versionSelect').value = v.version;
  notice('新版本已验证并保存，等待人工确认');
});

$('deployPolicy').onclick = guarded(async () => {
  if (!$('confirmDeploy').checked) throw Error('请检查验证结果并勾选人工确认');
  await api('/policies/deploy', {
    name: $('editPolicy').value,
    version: $('versionSelect').value,
    confirmed: true
  });
  await refreshPolicies();
  notice('版本已部署；可在空调控制页激活');
});

$('deactivatePolicy').onclick = guarded(async () => {
  await api('/policies/deactivate', {
    name: $('editPolicy').value
  });
  notice('自动策略已停用，当前空调动作继续保持');
  await poll();
});

const dataPalette = ['#6ae5c1', '#5aa9ff', '#f5c85f', '#ff9d6e', '#b18cff', '#9ae66e', '#ef4444', '#18c4d8'];
const co2Series = [
  ['sensor:DEV_28:co2:DEV_28', 'energy:lab.co2_ppm'],
  ['sensor:DEV_29:co2:DEV_29', 'energy:lab.co2_outdoor_ppm'],
];
let dataCatalog = null;
let dataCatalogSegment = null;
let dataSelection = new Set();
let dataChartInstances = [];
let dataLastResponse = null;
let dataRequestId = 0;
let dataLiveTimer = null;
let dataActiveRange = '1h';

function dataKey(point) {
  return `sensor:${point.sensor_id || point.sensorId}:${point.measurement}:${point.column}`;
}

function co2SeriesAliases() {
  const items = new Map(dataCatalog.groups.flatMap(group => group.series.map(item => [item.key, item])));
  const hardware = $('dataSource').value === 'hardware';
  const aliases = new Map();
  for (const [measured, aggregate] of co2Series) {
    if (items.has(measured) && items.has(aggregate)) {
      if (hardware && items.get(measured).binding_status === 'ready') {
        aliases.set(aggregate, measured);
      } else {
        aliases.set(measured, aggregate);
      }
    }
  }
  return aliases;
}

function localInputValue(date) {
  const pad = value => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function setDataRange(range, fromDate, toDate) {
  const now = toDate || new Date();
  let from = fromDate;
  if (!from) {
    if (range === '15m') from = new Date(now.getTime() - 15 * 60_000);
    else if (range === '6h') from = new Date(now.getTime() - 6 * 3600_000);
    else if (range === 'today') {
      from = new Date(now);
      from.setHours(0, 0, 0, 0);
    } else {
      range = '1h';
      from = new Date(now.getTime() - 3600_000);
    }
  }
  dataActiveRange = range;
  $('dataFrom').value = localInputValue(from);
  $('dataTo').value = localInputValue(now);
  document.querySelectorAll('[data-data-range]').forEach(button => {
    button.classList.toggle('active', button.dataset.dataRange === range);
  });
}

function dataQueryRange() {
  const from = new Date($('dataFrom').value);
  const to = new Date($('dataTo').value);
  if (Number.isFinite(from.getTime()) && Number.isFinite(to.getTime()) && from < to) return {from, to};
  const fallbackTo = new Date();
  return {from: new Date(fallbackTo.getTime() - 3600_000), to: fallbackTo};
}

async function loadDataCatalog() {
  const segment = $('dataSegment').value;
  const params = new URLSearchParams();
  if (segment) params.set('segment_id', segment);
  const nextCatalog = await api('/catalog' + (segment ? '?' + params : ''));
  if ($('dataSegment').value !== segment) return false;
  const previous = (dataCatalog?.groups || []).flatMap(group => group.series)
    .filter(item => dataSelection.has(item.key) && item.sensor_id);
  const available = nextCatalog.groups.flatMap(group => group.series);
  dataSelection = new Set(available.filter(item => dataSelection.has(item.key) ||
    previous.some(prior => prior.sensor_id === item.sensor_id && prior.measurement === item.measurement)
  ).map(item => item.key));
  dataCatalog = nextCatalog;
  dataCatalogSegment = segment;
  if (nextCatalog.source) $('dataSource').value = nextCatalog.source;
  if (!dataSelection.size) {
    const co2Defaults = co2Series.map(([measured, aggregate]) => nextCatalog.source === 'hardware' &&
      available.some(item => item.key === measured && item.binding_status === 'ready')
      ? measured : aggregate);
    const defaults = new Set([
      'sensor:DEV_19:temperature:DEV_19',
      'sensor:DEV_19:humidity:DEV_19',
      ...co2Defaults,
      'energy:lab.illuminance_lux',
      'energy:pv.power_w',
      'energy:battery.soc_pct',
      'energy:battery.power_w',
      'energy:bike.power_w',
      'energy:loads.ac_power_w',
      'energy:loads.other_it_power_w',
    ]);
    let matched = 0;
    for (const group of dataCatalog.groups) {
      for (const item of group.series) {
        if (defaults.has(item.key)) {
          dataSelection.add(item.key);
          matched += 1;
        }
      }
    }
    if (!matched) {
      for (const group of dataCatalog.groups.slice(0, 2)) {
        group.series.slice(0, 4).forEach(item => dataSelection.add(item.key));
      }
    }
  }
  renderDataGroups();
  return true;
}

function renderDataGroups() {
  const search = $('dataSearch').value.trim().toLowerCase();
  const host = $('dataGroups');
  if (!dataCatalog) {
    host.innerHTML = '<p class="muted">正在加载测点目录…</p>';
    return;
  }
  const aliases = co2SeriesAliases();
  dataSelection = new Set([...dataSelection].map(key => aliases.get(key) || key));
  host.innerHTML = dataCatalog.groups.map(group => {
    const items = group.series.filter(item =>
      !aliases.has(item.key) &&
      (!search || `${item.label} ${item.key} ${item.unit} ${item.slave_id ?? ''}`.toLowerCase().includes(search))
    ).sort((a, b) =>
      Number(b.measurement === 'co2' && b.binding_status === 'ready') -
      Number(a.measurement === 'co2' && a.binding_status === 'ready')
    );
    if (!items.length) return '';
    return `<section><h3>${esc(group.label)}</h3>${items.map(item => {
      const identity = item.slave_id == null ? '' :
        `${item.sensor_id} · 地址 ${item.slave_id}${item.channel ? ' · CH' + item.channel : ''}`;
      const pending = item.binding_status === 'protocol_pending' ? ' · 协议待补充' : '';
      return `
      <label class="data-series-item">
        <input type="checkbox" data-series-key="${esc(item.key)}" ${dataSelection.has(item.key) ? 'checked' : ''}>
        <span>${esc(item.label)}${identity ? `<br><small>${esc(identity + pending)}</small>` : ''}</span>
        <span class="unit">${esc(item.unit)}</span>
      </label>`;
    }).join('')}</section>`;
  }).join('');
}

function destroyDataCharts() {
  for (const chart of dataChartInstances) chart.dispose();
  dataChartInstances = [];
}

function formatDataValue(value, unit) {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return '—';
  const numeric = Number(value);
  return `${numeric.toLocaleString('zh-CN', {maximumFractionDigits: 2})}${unit ? ` ${unit}` : ''}`;
}

function renderDataCharts(result) {
  destroyDataCharts();
  const host = $('dataCharts');
  host.innerHTML = '';
  const groups = new Map();
  for (const item of result.series) {
    const unit = item.unit || '数值';
    if (!groups.has(unit)) groups.set(unit, []);
    groups.get(unit).push(item);
  }
  if (!groups.size) {
    host.innerHTML = '<p class="data-chart-empty">请选择左侧测点后查看曲线。</p>';
    return;
  }
  for (const [unit, series] of groups) {
    const card = document.createElement('section');
    card.className = 'data-chart-card';
    const title = document.createElement('h3');
    title.textContent = unit;
    const element = document.createElement('div');
    element.className = 'data-chart';
    card.append(title, element);
    host.append(card);
    const chart = window.echarts.init(element);
    dataChartInstances.push(chart);
    const quality = new Map(series.map(item => {
      const map = new Map();
      item.points.forEach(point => map.set(point.t, point.q));
      return [item.label, map];
    }));
    chart.setOption({
      animation: false,
      color: dataPalette,
      grid: {left: 58, right: 18, top: 38, bottom: 30},
      legend: {top: 0, type: 'scroll', textStyle: {color: '#c6e4ea', fontSize: 11}},
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#0b1a24',
        borderColor: '#2a3b48',
        textStyle: {color: '#edf4fa'},
        formatter: params => {
          if (!params.length) return '';
          const time = new Date(params[0].value[0]).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false});
          return `${time}<br>${params.map(param => {
            const q = quality.get(param.seriesName)?.get(param.value[0]);
            return `${param.marker}${esc(param.seriesName)}: ${esc(formatDataValue(param.value[1], unit))}${q ? ` · ${esc(q)}` : ''}`;
          }).join('<br>')}`;
        },
      },
      xAxis: {
        type: 'time',
        axisLine: {lineStyle: {color: '#2a3b48'}},
        axisLabel: {color: '#91a5b6'},
        splitLine: {show: false},
      },
      yAxis: {
        type: 'value',
        name: unit,
        scale: true,
        axisLabel: {color: '#91a5b6'},
        nameTextStyle: {color: '#91a5b6'},
        splitLine: {lineStyle: {color: '#1e303d'}},
      },
      dataZoom: [{type: 'inside', filterMode: 'none'}],
      series: series.map((item, index) => {
        const color = dataPalette[index % dataPalette.length];
        const rgb = color.replace('#', '').match(/../g).map(part => parseInt(part, 16)).join(',');
        return {
          name: item.label,
          type: 'line',
          smooth: true,
          showSymbol: false,
          connectNulls: false,
          sampling: 'lttb',
          data: item.points.map(point => [point.t, point.v]),
          lineStyle: {width: 2, color},
          itemStyle: {color},
          areaStyle: {
            color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
              {offset: 0, color: `rgba(${rgb},0.34)`},
              {offset: 1, color: `rgba(${rgb},0)`},
            ]),
          },
          emphasis: {focus: 'series'},
        };
      }),
    });
  }
}

function renderDataTable(result) {
  const rows = [];
  for (const item of result.series) {
    for (const point of item.points) {
      rows.push({time: point.t, label: item.label, value: point.v, unit: item.unit, quality: point.q});
    }
  }
  rows.sort((a, b) => b.time - a.time);
  const recent = rows.slice(0, 200);
  $('dataTable').innerHTML = '<thead><tr><th>时间</th><th>测点</th><th>数值</th><th>单位</th><th>质量</th></tr></thead><tbody>' +
    recent.map(row => `<tr><td>${esc(new Date(row.time).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false}))}</td><td>${esc(row.label)}</td><td>${esc(formatDataValue(row.value, ''))}</td><td>${esc(row.unit)}</td><td>${esc(row.quality || '')}</td></tr>`).join('') +
    '</tbody>';
}

async function refreshData() {
  const request = ++dataRequestId;
  if ((!dataCatalog || dataCatalogSegment !== $('dataSegment').value) && !await loadDataCatalog()) return;
  if (request !== dataRequestId) return;
  if (dataActiveRange !== 'custom') setDataRange(dataActiveRange);
  const aliases = co2SeriesAliases();
  const keys = [...new Set([...dataSelection].map(key => aliases.get(key) || key))];
  if (!keys.length) {
    destroyDataCharts();
    $('dataCharts').innerHTML = '<p class="data-chart-empty">请选择左侧测点。</p>';
    $('dataTable').innerHTML = '';
    $('dataStatus').textContent = '未选择测点';
    return;
  }
  const {from, to} = dataQueryRange();
  const query = new URLSearchParams({from: from.toISOString(), to: to.toISOString(), series: keys.join(',')});
  query.set('source', $('dataSource').value);
  if ($('dataSegment').value) query.set('segment_id', $('dataSegment').value);
  $('dataStatus').textContent = '正在查询数据库…';
  try {
    const result = await api('/series?' + query);
    if (request !== dataRequestId) return;
    dataLastResponse = result;
    renderDataCharts(result);
    renderDataTable(result);
    const count = result.series.reduce((sum, item) => sum + item.points.length, 0);
    $('dataStatus').textContent = count ? `显示 ${result.series.length} 条曲线，${count} 个数据点` : '当前范围没有采样记录';
    $('dataUpdated').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN', {hour12: false})}`;
  } catch (error) {
    if (request !== dataRequestId) return;
    $('dataStatus').textContent = `查询失败：${error.message}`;
  }
}

async function openDataPage() {
  await refreshSegments();
  if (!$('dataFrom').value || !$('dataTo').value) setDataRange('1h');
  await refreshData();
}

async function navigateToData() {
  document.querySelectorAll('.page').forEach(p => p.hidden = p.id !== 'data');
  document.querySelectorAll('nav button').forEach(b => b.classList.toggle('active', b.dataset.page === 'data'));
  $('pageTitle').textContent = titles.data;
}

async function showPointHistory(point) {
  if (!point) return;
  const key = dataKey(point);
  await navigateToData();
  await refreshSegments();
  $('dataSegment').value = '';
  if ((!dataCatalog || dataCatalogSegment !== '') && !await loadDataCatalog()) return;
  const source = point.fallback ? dataCatalog.source : point.source;
  if (source) $('dataSource').value = source;
  const exists = dataCatalog.groups.some(group => group.series.some(item => item.key === key));
  if (!exists) {
    notice('该测点暂无历史数据接口');
    return;
    return;
  }
  dataSelection = new Set([key]);
  renderDataGroups();
  setDataRange('1h');
  await refreshData();
}
$('deviceRows').addEventListener('click', event => {
  const button = event.target.closest('[data-point-history]');
  if (button) guarded(() => showPointHistory(state.points[Number(button.dataset.pointHistory)]))();
});
window.addEventListener('sensor:history', event => guarded(() => showPointHistory(event.detail))());

document.querySelectorAll('[data-data-range]').forEach(button => {
  button.addEventListener('click', guarded(async () => {
    setDataRange(button.dataset.dataRange);
    await refreshData();
  }));
});
$('dataFrom').addEventListener('change', () => {
  dataActiveRange = 'custom';
  document.querySelectorAll('[data-data-range]').forEach(button => button.classList.remove('active'));
});
$('dataTo').addEventListener('change', () => {
  dataActiveRange = 'custom';
  document.querySelectorAll('[data-data-range]').forEach(button => button.classList.remove('active'));
});
$('dataApply').onclick = guarded(refreshData);
$('dataRefresh').onclick = guarded(refreshData);
$('dataSource').addEventListener('change', guarded(async () => {
  renderDataGroups();
  await refreshData();
}));
$('dataSegment').addEventListener('change', guarded(async () => {
  ++dataRequestId;
  if (!await loadDataCatalog()) return;
  const segment = dataCatalog.segment;
  if (segment?.started_at) {
    setDataRange('custom', new Date(segment.started_at), segment.ended_at ? new Date(segment.ended_at) : new Date());
  } else {
    setDataRange('1h');
  }
  await refreshData();
}));
$('dataSearch').addEventListener('input', renderDataGroups);
$('dataGroups').addEventListener('change', event => {
  const input = event.target.closest('[data-series-key]');
  if (!input) return;
  if (input.checked) dataSelection.add(input.dataset.seriesKey);
  else dataSelection.delete(input.dataset.seriesKey);
});
$('dataLive').addEventListener('change', () => {
  if (dataLiveTimer) clearInterval(dataLiveTimer);
  dataLiveTimer = null;
  if ($('dataLive').checked) {
    dataLiveTimer = setInterval(() => {
      if (!$('data').hidden) refreshData();
    }, 5000);
  }
});
$('dataExport').onclick = guarded(async () => {
  await refreshData();
  if (!dataLastResponse) return;
  const rows = [];
  for (const item of dataLastResponse.series) {
    for (const point of item.points) {
      rows.push({
        timestamp: new Date(point.t).toISOString(),
        series: item.label,
        key: item.key,
        value: point.v == null ? '' : point.v,
        unit: item.unit,
        quality: point.q || '',
        source: dataLastResponse.source || '',
      });
    }
  }
  const columns = ['timestamp', 'series', 'key', 'value', 'unit', 'quality', 'source'];
  const csv = [columns.join(',')].concat(rows.map(row =>
    columns.map(column => `"${String(row[column] ?? '').replaceAll('"', '""')}"`).join(',')
  )).join('\n');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8'}));
  link.download = `runtime-data-${new Date().toISOString().slice(0, 19).replaceAll(':', '-')}.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
});

window.addEventListener('resize', () => {
  if (state && !$('monitor').hidden) renderLiveChart(state);
});

let statusPollTimer;
let statusPollSeconds;
let statusPollPending = false;

function setStatusPolling(seconds) {
  if (statusPollSeconds === seconds) return;
  if (statusPollTimer !== undefined) clearInterval(statusPollTimer);
  statusPollSeconds = seconds;
  statusPollTimer = setInterval(async () => {
    if (!csrf || $('shell').hidden || statusPollPending) return;
    statusPollPending = true;
    try {
      await poll();
    } finally {
      statusPollPending = false;
    }
  }, seconds * 1000);
}

setStatusPolling(2);

$('loginSubmit').disabled = false;

$('loginScriptStatus').hidden = true;
start().catch(error => {
  if (error.status !== 401) $('loginError').textContent = error.message;
});


// CX-IR001: explicit button clicks only; polling never touches the serial port.
let cxBusy = false;
let cxNextTemperatureAt = 0;

function renderCx(s) {
  const cx = s.cx_ir001 || {},
    enabled = cx.enabled === true;
  const useCxPanel = s.ac_mode === 'cx_ir001' || enabled || s.control_enabled === false;
  const panel = $('cxControl');
  panel.hidden = !useCxPanel;
  $('manualForm').hidden = useCxPanel;

  const strategyRange = $('strategyActionRange');
  if (strategyRange) strategyRange.hidden = s.ac_mode !== 'cx_ir001';

  if (strategyRange && !strategyRange.hidden) {
    const fanLabels = {
      strong: '强劲',
      auto: '自动',
      quiet: '静音',
    };

    const temperatures = s.actions.temperatures.join('、');
    const fans = s.actions.fans
      .map(fan => fanLabels[fan] || (/^[1-5]$/.test(fan) ? `${fan} 档` : fan))
      .join('、');

    strategyRange.textContent = `策略可用温度 ${temperatures} °C；风速 ${fans}`;
  }
  // const hint = $('manualControlHint');
  // const message = enabled
  //   ? '设备指令控制已启用。'
  //   : useCxPanel
  //     ? '设备指令控制未启用，需确认控制器的串口、波特率和站号后才能启用。'
  //     : '停用自动调度，指令仍须通过独立安全检查。';
  // if (hint.textContent !== message) hint.textContent = message;
  // if (!enabled && s.control_enabled === false && s.ac_mode !== 'cx_ir001') {
  //   $('controlStatus').textContent = '实测监测模式 · 空调控制已禁用';
  // }
  if (!panel.hidden && !$('cxTemp').options.length) {
    options('cxTemp', cx.temperatures || s.actions.temperatures, 24);
  }
  if (!enabled || s.ac_mode === 'cx_ir001') {
    if (enabled && cx.last_command && !cxBusy) showCxResult(cx.last_command);
    return;
  }
  $('controlStatus').innerHTML = `
  <dd class="control-status-message">
    真实空调：仅手动按钮控制。自动策略未接入。
  </dd>
`;
  $('cxTarget').textContent = ``;
  if (cx.last_command && !cxBusy) showCxResult(cx.last_command);
}

function showCxResult(r) {
  const steps = r.steps || [];
  const fanStep = steps.find(step => step.command === 'fan');
  let message;
  if (r.command === 'fan' && r.communication_success) {
    message = `风速指令及温度恢复指令已应答，目标温度 ${r.restore_temperature}℃；请观察空调实际效果`;
  } else if (r.command === 'fan' && fanStep?.communication_success) {
    message = `风速指令已应答，但恢复 ${r.restore_temperature}℃ 失败，请重新设置温度。${r.error || ''}`;
  } else {
    message = r.communication_success ? '控制器已应答；请观察空调实际效果' : '执行状态不确定：' + (r.error || '未收到有效应答');
  }
  const details = steps.length ? steps.map(step => `命令：${step.command} = ${step.value}` + `\n结果：${step.communication_success ? '已应答' : '未确认'}` + `\nTX: ${step.tx || ''}\nRX: ${step.rx || ''}`).join('\n\n') : `命令：${r.command} = ${r.value}\nTX: ${r.tx}\nRX: ${r.rx}`;
  $('cxResult').textContent = message + '\n\n' + details;
}
function showCxTemperatureQueue(message = '') {
  const status = $('cxTemperatureQueueStatus');
  if (!status) return;
  status.textContent = message || (cxTemperatureQueue.length
    ? `排队中的调温指令：${cxTemperatureQueue.length} 条`
    : '');
  status.hidden = !status.textContent;
}

async function sendCxCommand(command, value) {
  $('cxResult').textContent = command === 'temp' ? `正在发送 ${value} °C…` : '正在发送，请勿重复操作…';
  try {
    const r = await api('/ac/manual', {
      command,
      value
    });
    showCxResult(r);
    notice(r.communication_success ? '控制器已应答，请观察实际效果' : r.error || '执行状态不确定', !r.communication_success);
  } catch (e) {
    $('cxResult').textContent = '请求未完成：' + e.message + '；若已发送，请先检查空调状态，不要立即重试。';
    throw e;
  } finally {
    const interval = state?.cx_ir001?.min_action_interval;
    cxNextTemperatureAt = performance.now() + 1000 * (Number.isFinite(interval) ? interval : 3);
  }
}

async function drainCxTemperatureQueue() {
  if (cxBusy || !cxTemperatureQueue.length) return;
  cxBusy = true;
  try {
    while (cxTemperatureQueue.length) {
      const wait = cxNextTemperatureAt - performance.now();
      if (wait > 0) await new Promise(resolve => setTimeout(resolve, Math.ceil(wait)));
      if (!cxTemperatureQueue.length) break;
      if (!currentUser || state?.cx_ir001?.enabled !== true) {
        cxTemperatureQueue.length = 0;
        showCxTemperatureQueue('登录或控制状态已变化，待发送指令已取消。');
        return;
      }
      const value = cxTemperatureQueue.shift();
      showCxTemperatureQueue();
      await sendCxCommand('temp', value);
    }
  } catch (error) {
    if (cxTemperatureQueue.length) {
      cxTemperatureQueue.length = 0;
      showCxTemperatureQueue('请求中断，剩余调温指令已取消。');
    }
    throw error;
  } finally {
    cxBusy = false;
  }
}

for (const button of document.querySelectorAll('[data-cx]')) button.onclick = guarded(async () => {
  if (state?.cx_ir001?.enabled !== true) {
    $('cxResult').textContent = state
      ? '设备指令控制未启用，确认控制器的串口、波特率和站号后才能发送指令。'
      : '正在读取空调控制状态，请稍后再试。';
    return;
  }
  const command = button.dataset.cx;
  if (command === 'temp') {
    cxTemperatureQueue.push(Number($('cxTemp').value));
    showCxTemperatureQueue();
    await drainCxTemperatureQueue();
    return;
  }
  if (cxBusy) return;
  const ids = {fan: 'cxFan', mode: 'cxMode', light: 'cxLight'};
  const value = command === 'power' ? button.dataset.value : $(ids[command]).value;
  cxBusy = true;
  try {
    await sendCxCommand(command, value);
  } catch (error) {
    if (cxTemperatureQueue.length) {
      cxTemperatureQueue.length = 0;
      showCxTemperatureQueue('请求中断，待发送的调温指令已取消。');
    }
    throw error;
  } finally {
    cxBusy = false;
  }
  await drainCxTemperatureQueue();
});


// 同步更新侧边栏按钮图标

const sidebarToggle = $('sidebarToggle');
const sidebar = $('sidebar');

sidebarToggle.addEventListener('click', () => {
  const collapsed = $('shell').classList.toggle('sidebar-collapsed');
  const label = collapsed ? '展开侧边栏' : '收起侧边栏';

  sidebar.inert = collapsed;
  // sidebarToggle.textContent = collapsed ? '☰' : '×';
  sidebarToggle.setAttribute('aria-expanded', String(!collapsed));
  sidebarToggle.setAttribute('aria-label', label);
  sidebarToggle.title = label;

  requestAnimationFrame(() => {
    window.dispatchEvent(new Event('resize'));
    dataChartInstances.forEach(chart => chart.resize());
  });
});
