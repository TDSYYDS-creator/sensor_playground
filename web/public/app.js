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

async function api(route, data, options = {}) {
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, options.timeout ?? 20000);
  const abortFromCaller = () => controller.abort();
  if (options.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener('abort', abortFromCaller, {once: true});
  }
  let r;
  try {
    r = await fetch(window.playgroundAppUrl('api' + route), {
      method: data === undefined ? 'GET' : 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': csrf
      },
      body: data === undefined ? undefined : JSON.stringify(data),
      signal: controller.signal
    });
  } catch (error) {
    if (timedOut) {
      const timeoutError = Error(options.timeoutMessage || '请求超时，请稍后重试。');
      timeoutError.code = 'TIMEOUT';
      throw timeoutError;
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
    options.signal?.removeEventListener('abort', abortFromCaller);
  }
  if (!(r.headers.get('Content-Type') || '').includes('application/json')) throw Error('登录或数据请求未返回有效响应，请确认学校VPN仍已登录，再刷新页面。');
  const result = await r.json();
  if (!r.ok) {
    if (r.status === 401 && !['/login', '/guest-login', '/change-password', '/users/reset-password'].includes(route)) resetSessionView();
    const error = Error(result.error || '请求失败');
    error.status = r.status;
    throw error;
  }
  return result;
}

function can(permission) {
  return currentUser?.permissions?.[permission] === true;
}

function sessionUserLabel(user) {
  if (!user) return '';
  if (user.role === 'guest') return '访客 · 仅查看数据';
  return user.username + ' · ' + (user.role === 'admin' ? '管理员' : '成员 · 可控制和部署');
}

function applyRoleUi() {
  const guest = currentUser?.role === 'guest';
  $('currentUserLabel').textContent = sessionUserLabel(currentUser);
  $('changePasswordFromShell').hidden = guest;
  $('userAdminButton').hidden = !can('manage_users');
  $('guestReadonlyNotice').hidden = !guest;
  for (const el of document.querySelectorAll('[data-requires]')) {
    const locked = !can(el.dataset.requires);
    if (el.matches('button')) {
      el.disabled = locked;
      if (el.id === 'dataExport') el.title = locked ? '访客不可导出或下载数据' : '按原始采样频率导出当前范围全部记录（不聚合）';
      if (el.id === 'openPolicyImport') el.title = locked ? '访客不可导入或部署策略' : '';
    } else {
      if (locked && el.tagName === 'DIALOG' && el.open) el.close();
      el.classList.toggle('permission-locked', locked);
      el.inert = locked;
    }
  }
  updateControlButtons();
}

function resetSessionView() {
  csrf = '';
  currentUser = null;
  dataAbortController?.abort();
  controlStatusOnline = false;
  controlLogRequest++;
  controlLogSegment = null;
  controlTraceRequest++;
  controlTrace = null;
  nextControlTraceAt = 0;
  if ($('policyDrawer').open) $('policyDrawer').close();
  if ($('dataChartDialog').open) $('dataChartDialog').close();
  setPolicyTemplateLinks();
  cxTemperatureQueue.length = 0;
  showCxTemperatureQueue();
  if ($('cxResponseDialog').open) $('cxResponseDialog').close();
  cxResponseIsCurrent = false;
  $('cxResultDetails').hidden = true;
  $('cxResult').textContent = '';
  $('cxLastOperation').textContent = '—';
  $('cxFeedback').textContent = '暂无设备应答记录';
  $('openCxResponse').disabled = true;
  $('login').hidden = false;
  $('shell').hidden = true;
  applyRoleUi();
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

function serverPercentValue(value, digits = 2) {
  if (!Number.isFinite(value)) return '—';
  if (value > 0 && value < 0.01) return '<0.01 %';
  return `${Number(value).toFixed(digits)} %`;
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
      <div class="server-chip-label"><span>利用率</span><strong>${kind === 'cpu' ? serverPercentValue(usage) : serverValue(usage, '%', 1)}</strong></div>
      ${Number.isFinite(usage) ? `<progress max="100" value="${usage}" aria-label="利用率" title="${usage.toFixed(3)} %"></progress>` : ''}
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
    const { value, alert, percentage, label = item.id || '—', title } = describe(item);
    return `<div class="server-peripheral-row">
      ${id === 'serverStorage' && item.id === '/'
        ? ''
        : `<strong${title ? ` title="${esc(title)}"` : ''}>${esc(label)}</strong>`}
      <span class="${alert ? 'server-chip-alert' : 'server-meta'}">${esc(value)}</span>
      ${Number.isFinite(percentage) ? `<progress max="100" value="${percentage}" aria-label="存储占用率"></progress>` : ''}
    </div>`;
  }).join('') : '<p class="server-meta">未采集</p>';
}

function serverNetworkNames(network) {
  const groups = new Map();
  for (const {id} of serverList(network)) {
    const type = /^wl|^wi-?fi/i.test(id) ? '无线网络'
      : /^(en|eth|em[0-9])/i.test(id) ? '有线网络'
      : id === 'lo' ? '本机回环' : '网络接口';
    if (!groups.has(type)) groups.set(type, new Set());
    groups.get(type).add(id);
  }
  const labels = new Map();
  for (const [type, ids] of groups) {
    [...ids].sort().forEach((id, index) => {
      labels.set(id, ids.size === 1 ? type : `${type} ${index + 1}`);
    });
  }
  return labels;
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

function renderServerTelemetry(telemetry = {}, meterPower) {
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
    // collectionStatus, 
    `开关机状态： ${serverStatusText[powerState] || '未知'}`,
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
  $('serverPower').textContent = serverValue(meterPower, 'W', 1);
  const memory = sample.memory || {};
  const metrics = [
    ['整机 CPU 利用率', serverPercentValue(sample.cpu?.usage_percent), sample.cpu?.usage_percent],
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
  const networkNames = serverNetworkNames(sample.network);
  serverPeripheral('serverNetwork', serverList(sample.network), nic => ({
    label: networkNames.get(nic.id),
    title: nic.id,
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

function energySet(id, value, digits) {
  const element = $(id);
  if (element) element.textContent = energyText(value, digits);
}

function renderEnergy(energy) {
  const badge = $('energyQuality');
  const updated = $('energyUpdated');
  const devices = $('energyDevices');
  if (!energy) {
    badge.hidden = false;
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

  energySet('energyLabTemp', lab.temperature_c, 1);
  energySet('energyLabHumidity', lab.humidity_pct, 1);
  energySet('energyCo2', lab.co2_ppm, 0);
  energySet('energyOutdoorCo2', lab.co2_outdoor_ppm, 0);
  energySet('energyLight', lab.illuminance_lux, 0);
  energySet('energyPvPower', pv.power_w, 0);
  energySet('energyBikePower', bike.power_w, 0);
  energySet('energyBatterySoc', battery.soc_pct, 1);
  energySet('energyAcPower', loads.ac_power_w, 0);
  energySet('energyItPower', loads.other_it_power_w, 0);
  energySet('energyServerMeterPower', loads.server_power_w, 0);
  $('energyServerMeter').hidden = loads.server_power_w == null;

  const batteryBar = $('energyBatteryBar');
  const soc = Number(battery.soc_pct);
  batteryBar.value = Number.isFinite(soc) ? Math.max(0, Math.min(100, soc)) : 0;
  const batteryState = $('energyBatteryState');
  if (batteryState) {
    batteryState.textContent = battery.state === 'charging' ? '充电'
      : battery.state === 'discharging' ? '放电'
      : battery.state === 'idle' ? '待机' : '运行';
  }

  const quality = energy.quality || 'not_connected';
  badge.hidden = quality === 'mixed';
  badge.textContent = badge.hidden ? '' : energyQualityText[quality] || quality;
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
  const networkNames = serverNetworkNames(latestServerSample.network);
  for (const [id, name] of networkNames) {
    for (const [label, key] of [['接收', 'rx_mbps'], ['发送', 'tx_mbps']]) {
      metrics.push([`${name} ${label} (Mbps)`, sample => serverList(sample.network).find(nic => nic.id === id)?.[key]]);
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
  const firstStatus = !state;
  if (Number.isFinite(s.intervals.web_poll_interval)) {
    setStatusPolling(s.intervals.web_poll_interval);
  }
  const controlInterval = $('controlInterval');
  if (!state || Number(controlInterval.value) === state.intervals.control_interval) {
    controlInterval.value = s.intervals.control_interval;
  }
  controlInterval.min = s.sensor_mode === 'simulation' ? '0.1' : '300';
  state = s;
  const serverMeter = s.points.find(point =>
    point.sensor_id === 'DEV_10' && point.measurement === 'power'
    && point.source === 'hardware' && point.quality === 'ok');
  renderServerTelemetry(s.server_telemetry, serverMeter?.value);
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
  
  const o = s.observation;

  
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
  const faultQualities = new Set([
    'sensor_fault', 'timeout', 'connection_error', 'parse_error', 'modbus_exception',
  ]);
  const faultedPoints = s.points.filter(p => faultQualities.has(p.quality));

  const connection = $('connection');
  const doorStatus = $('doorStatus');
  const pointFaultText = faultedPoints.length
    ? ` · ${faultedPoints.length} 个测点故障`
    : '';
  const observationText = o.healthy
    ? `● 观测正常${pointFaultText}`
    : '● 观测异常';
  connection.textContent = hasWorkerErrors
    ? `${observationText} · 部分模块故障`
    : observationText;
  connection.className =
    hasWorkerErrors || !o.healthy ? 'status error' : 'status';
  doorStatus.hidden = !doorIsOpen;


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
  const measurementText = new Map([
    ['temperature', '温度'],
    ['humidity', '湿度'],
    ['velocity', '风速'],
    ['co2', '二氧化碳浓度'],
    ['door', '门磁开关'],
    ['voltage', '电压'],
    ['current', '电流'],
    ['power', '功率'],
    ['power_factor', '功率因数'],
    ['frequency', '频率'],
    ['illuminance', '光照强度'],
    ['battery_voltage', '电池电压'],
    ['pv_voltage', 'PV 光伏电压'],
    ['charge_current', '充电电流'],
    ['discharge_current', '放电电流'],
    ['pv_energy_total', '累计发电量'],
    ['discharge_energy_total', '累计放电量'],
    ['machine_temperature', '机器温度'],
    ['fault_code', '故障代码'],
    ['battery_temperature', '电池温度'],
    ['battery_soc', '电池电量'],
    ['battery_strings', '电池串数'],
    ['charge_stage', '充电状态'],
    ['discharge_stage', '放电状态'],
    ['device_type', '设备类型'],
    ['software_version', '软件版本'],
    ['max_discharge_current', '最大放电电流'],
    ['fan_voltage', '风机电压'],
    ['fan_charge_current', '风机充电电流'],
    ['fan_charge_status', '风机充电状态'],
    ['load_duty', '卸荷占空比'],
    ['battery_alarm', '电池报警'],
    ['unknown', '未知'],
  ]);
  $('deviceRows').innerHTML = s.points.map((p,i) => {
    const measurement = p.measurement === 'power' && p.protocol === 'site_power_meter'
      ? '有功功率'
      : measurementText.get(p.measurement) ?? p.measurement;
    return `<tr><td>${esc(p.sensor_name || p.sensor_id)}<br><small>${esc(p.sensor_id)} / ${p.slave_id}${p.channel ? ' · CH'+p.channel : ''}</small></td><td>${esc(measurement)}</td><td>${esc(p.location)}${p.twin ? p.twin.confirmed ? '' : '' : ''}</td><td>${number(p.value,2)} ${esc(p.unit)}<br><small>${p.source === 'hardware' ? '' : '模拟'}${p.installed === false ? ' · 安装待确认' : ''}</small></td><td class="${p.quality === 'ok' ? 'ok' : 'bad'}">${esc(qualityText[p.quality] || p.quality)}</td><td>${p.read_at ? new Date(p.read_at).toLocaleTimeString() : '—'} <button type="button" data-point-history="${i}">历史</button></td></tr>`;
  }).join('');
  if (!$('setpoint').options.length) {
    options('setpoint', s.actions.temperatures, 24);
    options('fan', s.actions.fans, 'Medium');
  }
  if (isBuiltinPid(selectedControlPolicy()) && !$('pidFan').options.length) loadControlParameters(true);
  if (firstStatus && isBuiltinRbc(selectedControlPolicy())) loadControlParameters(true);
  renderLiveChart(s);
  renderCx(s);
  renderControlCenter(s);
}

const builtinControlNames = {
  RBC: 'Rule-based',
  PID: 'PID',
  MPC: 'MPC',
  DRL: 'RL'
};
const pendingControlAdapters = new Set(['MPC', 'DRL']);
let controlRequestPending = false;
let controlStatusOnline = false;
let controlLogRequest = 0;
let controlLogSegment = null;
let nextControlLogAt = 0;
let controlTrace = null;
let controlTraceRequest = 0;
let nextControlTraceAt = 0;
let controlTraceChart;

function readyPolicy(policy) {
  return Boolean(policy?.deployed && !pendingControlAdapters.has(policy.name));
}

function selectedControlPolicy() {
  return catalog?.policies.find(policy => policy.name === $('controlPolicy').value);
}

function policySource(policy) {
  return Object.hasOwn(builtinControlNames, policy.name) && !policy.versions?.some(version => version.version === policy.version)
    ? '内置' : '导入';
}

function shortPolicyVersion(version) {
  return version ? version.slice(0, 12) : '—';
}

function showControlFacts(id, values) {
  $(id).innerHTML = Object.entries(values).map(([key, value]) =>
    '<dt>' + esc(key) + '</dt><dd>' + esc(value ?? '—') + '</dd>'
  ).join('');
}

function automaticAvailable(s = state) {
  if (!s || s.control_enabled === false) return false;
  if (s.ac_mode === 'cx_ir001') return s.cx_ir001?.automatic_supported === true;
  return s.cx_ir001?.enabled !== true;
}

function updateControlButtons() {
  const allowed = can('control');
  const online = controlStatusOnline && Boolean(state);
  const running = online && state.control.automatic === true;
  const unavailable = !online || !automaticAvailable();
  $('startAutomatic').textContent = running ? '切换或应用策略' : '启动策略';
  $('startAutomatic').disabled = !allowed || unavailable || controlRequestPending || !readyPolicy(selectedControlPolicy());
  $('automaticAvailability').textContent = !allowed ? '访客仅可查看数据，不能操作空调。'
    : !online ? '正在等待实时控制状态。'
    : unavailable ? '当前设备未启用自动策略控制。' : '';
  $('deactivatePolicy').disabled = !allowed || !running || controlRequestPending;
  const manualBlocked = !allowed || !online || running || controlRequestPending;
  $('cxControl').disabled = manualBlocked || state?.cx_ir001?.enabled !== true;
  $('manualForm').inert = manualBlocked;
  $('manualModeHint').textContent = !allowed ? '访客仅可查看数据，控制操作已锁定。'
    : running ? '请先停止自动控制，再发送设备指令。' : '';
  $('manualModeHint').hidden = allowed && !running;
}

function showControlMode(manual) {
  $('automaticControls').hidden = manual;
  $('manualControls').hidden = !manual;
  for (const [id, active] of [['showAutoControls', !manual], ['showManualControls', manual]]) {
    $(id).setAttribute('aria-pressed', String(active));
    $(id).classList.toggle('secondary', !active);
  }
}

function displayControlAction(action) {
  if (action?.ac_on === false) return '关机';
  return action?.T_set == null ? '—' : `${action.T_set} °C / ${action.fan_level ?? '—'}`;
}

function controlResult(record) {
  const labels = {
    held: '保持上次指令',
    rejected: '已拦截',
    uncertain: '执行状态不确定',
    assumed_executed: '控制器已应答，设备状态未确认',
    simulated_verified: '仿真已确认执行'
  };
  const label = labels[record.execution_status] || record.execution_status || '—';
  return record.error ? `${label} · ${record.error}` : label;
}

function controlTime(timestamp) {
  return timestamp ? new Date(timestamp).toLocaleTimeString('zh-CN', {
    timeZone: 'Asia/Shanghai', hour12: false
  }) : '—';
}

function renderControlCenter(s) {
  const c = s.control;
  const cx = s.cx_ir001 || {};
  const manualAvailable = automaticAvailable(s) || cx.enabled === true;
  const environment = s.ac_mode === 'simulation' ? '仿真' : s.control_enabled !== false || cx.enabled ? '实机' : '仅监测';
  const mode = c.automatic ? '自动运行中' : c.manual_override ? '手动接管' : manualAvailable ? '指令控制' : '仅监测';
  const inlet = s.thermal_alarms?.items?.find(item => item.key === 'inlet')?.value;
  const powers = (s.observation.server_powers || []).filter(value => Number.isFinite(value));
  $('hvacMode').textContent = mode;
  // $('hvacTarget').textContent = `运行环境 · ${environment}${cx.enabled || s.ac_mode === 'cx_ir001' ? ' · CX-IR001' : ''}`;
  $('hvacInlet').textContent = inlet == null ? '—' : `${number(inlet)} °C`;
  $('hvacPower').textContent = powers.length ? `${number(powers.reduce((sum, value) => sum + value, 0) / 1000, 2)} kW` : '—';
  $('hvacSetpointLabel').textContent = environment === '实机' ? '最近记录的设定温度' : '空调设定温度';
  renderControlSetpoint(s);
  const observationStatus = s.observation.healthy ? '正常' : '系统运行异常';
  showControlFacts('controlStatus', {
    '当前策略': c.policy === 'Manual' ? '指令' : `${c.policy} · ${shortPolicyVersion(c.version)}`,
    '控制权': c.automatic ? '自动策略' : manualAvailable ? '指令控制' : '未启用',
    '控制周期': c.automatic ? `${s.intervals.control_interval} 秒` : `—`,
    '运行状态': observationStatus
  });
  updateControlButtons();
  if (!$('hvac').hidden) {
    drawControlTemperature(s);
    if (Date.now() >= nextControlTraceAt) updateControlTrace(s);
    if (s.segment_id !== controlLogSegment || Date.now() >= nextControlLogAt) updateControlLog(s);
  }
}

function controlTraceSource(s) {
  return s.ac_mode === 'cx_ir001' || s.cx_ir001?.enabled === true ? 'cx'
    : s.sensor_mode === 'simulation' ? 'simulated' : 'hardware';
}

function renderControlSetpoint(s) {
  const {action, uncertain} = s.control;
  const time = Date.parse(s.observation.timestamp);
  const operations = controlTrace?.source === controlTraceSource(s) ? controlTrace.operations : [];
  const historySetpoint = traceActionSeries(operations, time, time).latestSetpoint;
  const steps = s.cx_ir001?.last_command?.steps || [];
  const cxSetpoint = steps.reduce((value, step) => step.communication_success === true
    ? setpointAfterStep(value, step) : value, historySetpoint);
  const setpoint = uncertain || action?.ac_on === false ? null : action?.T_set ?? cxSetpoint;
  $('hvacSetpoint').textContent = setpoint == null ? '—' : `${setpoint} °C`;
}

async function updateControlTrace(s) {
  const source = controlTraceSource(s);
  const request = ++controlTraceRequest;
  nextControlTraceAt = Date.now() + 15000;
  const query = new URLSearchParams({
    file: source === 'cx' ? 'control_events.csv' : 'actions.csv',
    limit: '1000'
  });
  try {
    const {rows} = await api('/history?' + query);
    if (request !== controlTraceRequest || !currentUser) return;
    controlTrace = {source, operations: traceOperations(rows, source)};
    if (source === 'cx' && state && controlTraceSource(state) === 'cx'
        && !state.cx_ir001?.last_command && !cxResponseIsCurrent && !cxBusy) {
      for (const row of [...rows].reverse()) {
        if (row.event !== 'cx_ir001_manual' || !Number.isFinite(Date.parse(row.timestamp))) continue;
        const result = readControlEvent(row);
        if (!result?.command) continue;
        showCxResult(result, row.timestamp);
        break;
      }
    }
    $('hvacTraceStatus').hidden = true;
    if (state && !$('hvac').hidden) {
      renderControlSetpoint(state);
      drawControlTemperature(state);
    }
  } catch (error) {
    if (request !== controlTraceRequest || !currentUser) return;
    $('hvacTraceStatus').textContent = '控制记录刷新失败 · ' + error.message;
    $('hvacTraceStatus').hidden = false;
  }
}

function readControlEvent(row) {
  try {
    return typeof row.details === 'string' ? JSON.parse(row.details) : row.details;
  } catch {
    return null;
  }
}

function traceOperations(rows, source) {
  const operations = [];
  let lastPower, lastFan;
  for (const row of rows) {
    if (source === 'cx') {
      if (!['cx_ir001_manual', 'cx_ir001_strategy'].includes(row.event)) continue;
      const time = Date.parse(row.timestamp);
      if (!Number.isFinite(time)) continue;
      const details = readControlEvent(row);
      const steps = details?.steps?.filter(step => step.communication_success === true) || [];
      if (steps.length) operations.push({time, steps});
      continue;
    }
    if (row.simulation_mode !== source || row.communication_success !== true) continue;
    const time = Date.parse(row.acknowledged_timestamp || row.sent_timestamp || row.requested_timestamp);
    if (!Number.isFinite(time)) continue;
    const steps = [];
    if (typeof row.ac_on === 'boolean' && row.ac_on !== lastPower) steps.push({command: 'power', value: row.ac_on});
    if (row.ac_on === true) {
      if (row.fan_level && row.fan_level !== lastFan) steps.push({command: 'fan', value: row.fan_level});
      if (Number.isFinite(row.T_set)) steps.push({command: 'temp', value: row.T_set});
    }
    if (steps.length) operations.push({time, steps});
    lastPower = row.ac_on;
    lastFan = row.ac_on === false ? undefined : row.fan_level;
  }
  return operations.sort((left, right) => left.time - right.time);
}

function setpointAfterStep(previous, {command, value}) {
  if (command === 'temp' && Number.isFinite(value)) return value;
  if (command === 'fan' || (command === 'power' && (value === 'off' || value === false))) return null;
  return previous;
}

function traceActionSeries(operations, start, end) {
  const setpoints = [];
  const markers = [];
  let setpoint = null;
  let seeded = false;
  for (const {time, steps} of operations) {
    if (time > end) break;
    if (!seeded && time >= start) {
      if (setpoint !== null && time > start) setpoints.push([start, setpoint]);
      seeded = true;
    }
    const previous = setpoint;
    for (const step of steps) {
      const {command, value} = step;
      setpoint = setpointAfterStep(setpoint, step);
      if (command === 'fan') {
        if (time >= start) markers.push({value: [time, '风档'], name: `风档 ${value}`});
      } else if (command === 'power') {
        const on = value === 'on' || value === true;
        if (time >= start) markers.push({value: [time, '开关机'], name: on ? '开机' : '关机'});
      }
    }
    if (time >= start && setpoint !== previous) {
      if (setpoint === null && previous !== null) setpoints.push([time, previous]);
      setpoints.push([time, setpoint]);
    }
  }
  if (!seeded && setpoint !== null) setpoints.push([start, setpoint]);
  if (setpoint !== null && setpoints.at(-1)?.[0] !== end) setpoints.push([end, setpoint]);
  return {setpoints, markers, latestSetpoint: setpoint};
}

function drawControlTemperature(s) {
  const end = Date.parse(s.observation.timestamp);
  if (!window.echarts || !Number.isFinite(end)) return;
  const minutes = Number($('hvacTraceRange').value);
  const start = end - minutes * 60000;
  const enabled = new Set(Array.from($('hvacTraceMetrics').querySelectorAll('input:checked'), input => input.value));
  const showOperations = enabled.has('operations');
  const rows = (s.history || []).filter(row => {
    const time = Date.parse(row.timestamp);
    return time >= start && time <= end;
  });
  const measurements = field => rows.map(row => [Date.parse(row.timestamp), row[field] ?? null]);
  const operations = controlTrace?.source === controlTraceSource(s) ? controlTrace.operations : [];
  const {setpoints, markers} = traceActionSeries(operations, start, end);
  if (!controlTraceChart) controlTraceChart = window.echarts.init($('hvacTemperatureChart'));
  const lines = [
    {key: 'room', name: '机房平均气温', data: measurements('air_temperature'), color: '#6ae5c1'},
    {key: 'setpoint', name: '空调设定温度（应答记录）', data: setpoints, color: '#ffc27b', step: 'end'},
    {key: 'supply', name: '出风温度', data: measurements('supply_temperature'), color: '#82b8ff'}
  ].filter(line => enabled.has(line.key));
  const series = lines.map(({key, name, data, color, step}) => ({
    id: key, name, data, step, type: 'line', showSymbol: false,
    lineStyle: {width: 2, color}, itemStyle: {color}, tooltip: {valueFormatter: value => value == null ? '—' : `${number(value)} °C`}
  }));
  if (showOperations) series.push({
    id: 'operations', name: '设备操作', type: 'scatter', xAxisIndex: 1, yAxisIndex: 1,
    symbol: 'diamond', symbolSize: 10, itemStyle: {color: '#bba4ff'}, data: markers,
    tooltip: {trigger: 'item', formatter: point => `${controlTime(point.value[0])}  ${point.name}`}
  });
  const timeAxis = {type: 'time', min: start, max: end, splitNumber: 5, axisLine: {lineStyle: {color: '#3a5362'}}};
  const timeLabels = {color: '#91a5b6', formatter: value => controlTime(value)};
  controlTraceChart.setOption({
    grid: [
      {left: 68, right: 24, top: 24, bottom: showOperations ? 102 : 44},
      {left: 68, right: 24, height: 40, bottom: 44}
    ],
    tooltip: {trigger: 'axis', renderMode: 'richText'},
    xAxis: [
      {...timeAxis, gridIndex: 0, show: lines.length > 0, axisLabel: {...timeLabels, show: !showOperations}},
      {...timeAxis, gridIndex: 1, show: showOperations, axisLabel: timeLabels}
    ],
    yAxis: [
      {type: 'value', gridIndex: 0, show: lines.length > 0, scale: true, axisLabel: {color: '#91a5b6', formatter: '{value} °C'},
        splitLine: {lineStyle: {color: '#2a3b48'}}},
      {type: 'category', gridIndex: 1, show: showOperations, data: ['开关机', '风档'], axisLabel: {color: '#91a5b6'},
        axisTick: {show: false}, axisLine: {show: false}}
    ],
    series
  }, {replaceMerge: ['series']});
}

for (const id of ['hvacTraceRange', 'hvacTraceMetrics']) {
  $(id).onchange = () => {
    if (state) drawControlTemperature(state);
  };
}

async function updateControlLog(s) {
  const request = ++controlLogRequest;
  controlLogSegment = s.segment_id;
  nextControlLogAt = Date.now() + 15000;
  if (!s.segment_id) {
    $('controlLog').replaceChildren();
    $('controlLogStatus').textContent = '等待控制段。';
    return;
  }
  const query = new URLSearchParams({file: 'actions.csv', run: s.segment_id, limit: '12'});
  try {
    const result = await api('/history?' + query);
    if (request !== controlLogRequest || !currentUser) return;
    const sources = {algorithm: '自动策略', web_manual: '网页手动', local_manual: '本地手动',
      safety_protection: '安全保护', fault_fallback: '故障回退'};
    $('controlLog').innerHTML = [...result.rows].reverse().map(row => {
      const values = [controlTime(row.requested_timestamp), sources[row.control_source] || row.control_source,
        displayControlAction(row), controlResult(row)];
      return '<tr>' + values.map(value => '<td>' + esc(value) + '</td>').join('') + '</tr>';
    }).join('');
    $('controlLogStatus').textContent = result.rows.length ? '' : '当前控制段暂无动作记录。';
  } catch (error) {
    if (request !== controlLogRequest || !currentUser) return;
    $('controlLog').replaceChildren();
    $('controlLogStatus').textContent = '读取控制记录失败 · ' + error.message;
  }
}

async function refreshPolicies() {
  const previous = selectedControlPolicy();
  const previousVersion = $('versionSelect').value;
  const previousTemplate = catalog?.template;
  catalog = await api('/policies');
  const policies = catalog.policies;
  if (catalog.template !== previousTemplate || !$('viewPolicyTemplate').hasAttribute('href')) {
    setPolicyTemplateLinks(catalog.template);
  }
  options('controlPolicy', policies.filter(readyPolicy).map(p => ({
    value: p.name,
    label: `${p.name}`
  })), previous?.name ?? state?.control.policy);
  const current = selectedControlPolicy();
  if (!previous || previous.name !== current?.name || previous.version !== current?.version) {
    loadControlParameters(!previous);
  }
  const imported = policies.filter(p => p.versions?.length);
  options('editPolicy', imported.map(p => p.name));
  $('policySavedVersions').hidden = !imported.length;
  refreshVersions(previousVersion);
  updateControlButtons();
}

function setPolicyTemplateLinks(template) {
  const preview = $('viewPolicyTemplate');
  if (preview.hasAttribute('href')) URL.revokeObjectURL(preview.href);
  const url = template ? URL.createObjectURL(new Blob([template], {type: 'text/plain;charset=utf-8'})) : '';
  for (const link of [preview, $('downloadPolicyTemplate')]) {
    if (url) link.href = url;
    else link.removeAttribute('href');
  }
  $('policyTemplateActions').hidden = !url;
}

function selectedLibraryPolicy() {
  return catalog?.policies.find(policy => policy.name === $('editPolicy').value);
}

function refreshVersions(previousVersion) {
  const policy = selectedLibraryPolicy();
  options('versionSelect', (policy?.versions || []).map(v => ({
    value: v.version,
    label: `${v.created_at} · ${shortPolicyVersion(v.version)}`
  })), previousVersion || policy?.version || '');
  renderPolicyVersion();
}

function renderPolicyVersion() {
  const policy = selectedLibraryPolicy();
  const version = policy?.versions?.find(item => item.version === $('versionSelect').value);
  $('confirmDeploy').checked = false;
  $('confirmDeploy').disabled = !version;
  $('deployPolicy').disabled = true;
  $('useControlPolicy').disabled = !readyPolicy(policy);
  $('policyVersionReport').textContent = version
    ? `${version.validation_cases.length} 个工况通过 · 仿真试跑 ${version.closed_loop_validation.duration_seconds} 秒`
    : policy ? '当前无保存的导入版本。' : '暂无策略。';
}

function parseControlParameters(text) {
  const data = JSON.parse(text);
  if (data === null || Array.isArray(data) || typeof data !== 'object') throw Error('参数必须是 JSON 对象。');
  return data;
}

const parameterLabels = {
  target: '目标温度 °C', deadband: '温度死区 °C', kp: '比例增益',
  ki: '积分增益', kd: '微分增益', bias: '基准设定温度 °C', integral_limit: '积分限幅',
  hot_temperature: '偏高时空调设定温度 °C', hot_fan_level: '偏高时风档',
  cold_temperature: '偏低时空调设定温度 °C', cold_fan_level: '偏低时风档'
};
const defaultPidParameters = {kp: 1.2, ki: 0.006, kd: 0, integral_limit: 300};
const defaultRbcParameters = {
  target: 26, deadband: 0.5, hot_temperature: 21, hot_fan_level: 'High',
  cold_temperature: 27, cold_fan_level: 'Low'
};

function isBuiltinPid(policy) {
  return policy?.name === 'PID' && policy.version === 'builtin-1';
}

function isBuiltinRbc(policy) {
  return policy?.name === 'RBC' && policy.version === 'builtin-1';
}

function policyFanLabel(fan) {
  const labels = {Low: '低档', Medium: '中档', High: '高档', Auto: '自动', strong: '强劲', auto: '自动', quiet: '静音'};
  return labels[fan] || (/^[1-5]$/.test(fan) ? `${fan} 档` : fan);
}

function defaultControlParameters(policy) {
  const deployed = policy?.versions?.find(item => item.version === policy.version);
  if (isBuiltinPid(policy)) return defaultPidParameters;
  if (isBuiltinRbc(policy)) return defaultRbcParameters;
  return deployed?.parameters ?? (policy ? {target: 26, deadband: 0.5} : {});
}

function setControlParameters(policy, values) {
  const parameters = {...values};
  renderControlParameterFields(isBuiltinPid(policy) ? {} : parameters);
  $('controlParams').value = JSON.stringify(parameters, null, 2);
}

function loadControlParameters(useRunning = false) {
  const policy = selectedControlPolicy();
  const current = useRunning && policy && policy.name === state?.control.policy && state.control.version === policy.version
    ? state.control.parameters : {};
  const pid = isBuiltinPid(policy);
  const rbc = isBuiltinRbc(policy);
  $('pidTargetField').hidden = !pid;
  $('pidFanField').hidden = !pid;
  $('pidTarget').disabled = !pid;
  $('pidFan').disabled = !pid;
  $('controlAdvanced').hidden = rbc;
  $('resetRbcParams').hidden = !rbc;
  $('resetControlParams').disabled = !policy;
  const defaults = defaultControlParameters(policy);
  if (pid) {
    const temperatures = state?.actions.temperatures || [];
    const fans = state?.actions.fans || [];
    const preferredFan = fans.includes('Medium') ? 'Medium' : fans.includes('3') ? '3' : fans[0];
    const target = $('pidTarget');
    target.value = current.target ?? 26;
    if (temperatures.length) {
      target.min = Math.min(...temperatures);
      target.max = Math.max(...temperatures);
    }
    options('pidFan', fans.map(fan => ({value: fan, label: policyFanLabel(fan)})),
      fans.includes(current.fan_level) ? current.fan_level : preferredFan);
    setControlParameters(policy, Object.fromEntries(
      Object.entries(defaults).map(([key, value]) => [key, current[key] ?? value])
    ));
  } else {
    setControlParameters(policy, rbc ? {...defaults, ...current} : Object.keys(current).length ? current : defaults);
  }
  showControlFacts('controlPolicyInfo', {
    '算法': policy ? Object.hasOwn(builtinControlNames, policy.name) ? builtinControlNames[policy.name] : '规则脚本' : '—',
    '来源': policy ? policySource(policy) : '—',
    // '版本': shortPolicyVersion(policy?.version)
  });
}

function readControlParameters(policy) {
  const parameters = parseControlParameters($('controlParams').value);
  if (!isBuiltinPid(policy)) return parameters;
  for (const [key, value] of Object.entries(parameters)) {
    if (!Object.hasOwn(defaultPidParameters, key)) {
      throw Error(`PID 高级参数不支持 ${key}。设定温度和风档请在上方修改。`);
    }
    if (!Number.isFinite(value) || (key === 'integral_limit' && value < 0)) {
      throw Error(`PID 参数 ${key} 无效。`);
    }
  }
  return {
    ...defaultPidParameters,
    ...parameters,
    target: $('pidTarget').valueAsNumber,
    fan_level: $('pidFan').value
  };
}

function renderControlParameterFields(values) {
  const container = $('controlParameterFields');
  const rbc = isBuiltinRbc(selectedControlPolicy());
  const actionSpace = state?.actions;
  container.replaceChildren();
  for (const [key, value] of Object.entries(values)) {
    if (!['string', 'number', 'boolean'].includes(typeof value)) continue;
    const label = document.createElement('label');
    label.textContent = parameterLabels[key] || key;
    const rbcTemperature = rbc && ['hot_temperature', 'cold_temperature'].includes(key);
    const rbcFan = rbc && ['hot_fan_level', 'cold_fan_level'].includes(key);
    if (rbcTemperature || rbcFan) {
      const select = document.createElement('select');
      select.required = true;
      const available = (rbcTemperature ? actionSpace?.temperatures : actionSpace?.fans) || [];
      for (const option of available) {
        select.add(new Option(rbcTemperature ? String(option) : policyFanLabel(option), option));
      }
      if (available.length) {
        const preferred = rbcTemperature
          ? available.reduce((best, option) => Math.abs(option - value) < Math.abs(best - value) ? option : best)
          : available.includes(value) ? value : actionSpace.fan_aliases?.[value];
        if (available.includes(preferred)) {
          select.value = preferred;
          values[key] = rbcTemperature ? Number(select.value) : select.value;
        } else {
          select.add(new Option('请选择风档', ''), 0);
          select.value = '';
        }
      }
      select.onchange = () => {
        values[key] = rbcTemperature ? Number(select.value) : select.value;
        $('controlParams').value = JSON.stringify(values, null, 2);
      };
      label.append(select);
      container.append(label);
      continue;
    }
    const input = document.createElement('input');
    input.type = typeof value === 'number' ? 'number' : typeof value === 'boolean' ? 'checkbox' : 'text';
    if (input.type === 'number') {
      input.step = 'any';
      input.required = true;
      if (rbc && key === 'deadband') input.min = '0';
    }
    if (input.type === 'checkbox') input.checked = value;
    else input.value = value;
    input.addEventListener('input', () => {
      if (input.type === 'number' && !Number.isFinite(input.valueAsNumber)) return;
      values[key] = input.type === 'checkbox' ? input.checked : input.type === 'number' ? input.valueAsNumber : input.value;
      $('controlParams').value = JSON.stringify(values, null, 2);
    });
    label.append(input);
    container.append(label);
  }
}

async function start() {
  const session = await api('/session');
  csrf = session.csrf;
  currentUser = session;
  applyRoleUi();
  $('login').hidden = true;
  $('shell').hidden = false;
  await poll();
  await refreshPolicies();
  $('policyCode').value = typeof catalog?.template === 'string' ? catalog.template : '';
}

async function poll() {
  try {
    const next = await api('/status');
    controlStatusOnline = true;
    renderStatus(next);
    $('connection').removeAttribute('title');
  } catch (e) {
    controlStatusOnline = false;
    $('hvacMode').textContent = '状态未连接';
    updateControlButtons();
    renderServerTelemetry({ quality: 'offline' });
    $('connection').textContent = e.status === 502 ? '数据服务未连接'
      : e.status === 401 ? '请重新登录'
      : e.status === 504 || e.code === 'TIMEOUT' ? '数据服务响应超时'
      : '网页连接中断';
    $('connection').title = e.message;
    $('connection').className = 'status error';
    $('doorStatus').hidden = true;
  }
}

$('loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  $('loginError').textContent = '';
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

$('guestLoginSubmit').addEventListener('click', async () => {
  if ($('guestLoginSubmit').disabled) return;
  $('loginError').textContent = '';
  $('guestLoginSubmit').disabled = true;
  try {
    const r = await api('/guest-login', {});
    csrf = r.csrf;
    $('password').value = '';
    await start();
  } catch (err) {
    $('loginError').textContent = err.message;
  } finally {
    $('guestLoginSubmit').disabled = false;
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
  if (b.dataset.page === 'hvac' && state) {
    renderControlCenter(state);
    controlTraceChart?.resize();
  }
  if (b.dataset.page === 'data') await openDataPage();
  if (b.dataset.page === 'monitor' && state) renderLiveChart(state);
}));

$('manualForm').onsubmit = guarded(async () => {
  if (!can('control')) throw Error('访客仅可查看数据，不能操作空调。');
  if (!controlStatusOnline || state.control.automatic) throw Error('请确认设备已连接且自动控制已停止。');
  await runControlRequest(async () => {
    const r = await api('/manual', {
      action: {
        T_set: Number($('setpoint').value),
        fan_level: $('fan').value,
        ac_on: $('acOn').checked,
        ac_mode: 'cool'
      }
    });
    notice(controlResult(r), ['rejected', 'uncertain'].includes(r.execution_status));
  });
});

async function runControlRequest(operation) {
  if (controlRequestPending || cxBusy || cxTemperatureQueue.length) {
    throw Error('已有控制请求在处理，请等待完成。');
  }
  controlRequestPending = true;
  updateControlButtons();
  try {
    await operation();
  } finally {
    await poll();
    controlRequestPending = false;
    updateControlButtons();
  }
}

$('showAutoControls').onclick = () => showControlMode(false);
$('showManualControls').onclick = () => showControlMode(true);
$('controlPolicy').onchange = () => {
  loadControlParameters();
  updateControlButtons();
};
$('controlParams').onchange = guarded(() => {
  if (!isBuiltinPid(selectedControlPolicy())) {
    renderControlParameterFields(parseControlParameters($('controlParams').value));
  }
});
$('resetControlParams').onclick = () => {
  const policy = selectedControlPolicy();
  setControlParameters(policy, defaultControlParameters(policy));
};
$('resetRbcParams').onclick = $('resetControlParams').onclick;
$('refreshControlLog').onclick = guarded(async () => {
  if (state) await Promise.all([updateControlLog(state), updateControlTrace(state)]);
});

$('controlForm').onsubmit = guarded(async () => {
  if (!can('control')) throw Error('访客仅可查看数据，不能操作空调。');
  if (!controlStatusOnline || !automaticAvailable()) throw Error('当前设备未启用自动策略控制。');
  const policy = selectedControlPolicy();
  if (!readyPolicy(policy)) throw Error('请选择可用策略。');
  const parameters = readControlParameters(policy);
  const controlInterval = $('controlInterval').valueAsNumber;
  if (state.ac_mode !== 'simulation' && !window.confirm(`确认在当前实机运行 ${policy.name} · ${shortPolicyVersion(policy.version)}？`)) return;
  await runControlRequest(async () => {
    const latest = await api('/policies');
    const active = latest.policies.find(item => item.name === policy.name);
    if (!readyPolicy(active) || active.version !== policy.version) {
      await refreshPolicies();
      throw Error('可用策略版本已变化，请重新确认。');
    }
    await api('/control', {policy: policy.name, parameters, automatic: true, control_interval: controlInterval});
    notice('已提交自动控制设置');
  });
});

$('disturbanceForm').onsubmit = guarded(async () => {
  if (!can('control')) throw Error('访客仅可查看数据，不能修改虚拟扰动。');
  await api('/disturbances', {
    server_powers: JSON.parse($('serverPowers').value),
    outdoor_temperature: Number($('outdoor').value),
    door_open: $('doorOpen').checked
  });
  notice('虚拟扰动已更新');
});

$('chartMetric').onchange = () => state && renderLiveChart(state);

function policyAction(operation) {
  return guarded(async event => {
    $('policyDrawerMessage').textContent = '';
    try {
      await operation(event);
    } catch (error) {
      $('policyDrawerMessage').textContent = error.message;
    }
  });
}

$('openPolicyImport').onclick = policyAction(async () => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能导入或部署策略。');
  const dialog = $('policyDrawer');
  if (!dialog.open) dialog.showModal();
  await refreshPolicies();
});
$('closePolicyDrawer').onclick = () => $('policyDrawer').close();
$('editPolicy').onchange = () => refreshVersions();
$('versionSelect').onchange = renderPolicyVersion;
$('confirmDeploy').onchange = () => {
  $('deployPolicy').disabled = !$('confirmDeploy').checked || !$('versionSelect').value;
};
$('useControlPolicy').onclick = () => {
  const policy = selectedLibraryPolicy();
  if (!readyPolicy(policy)) return;
  $('controlPolicy').value = policy.name;
  loadControlParameters();
  updateControlButtons();
  showControlMode(false);
  $('policyDrawer').close();
  $('controlPolicy').focus();
};

$('useTemplate').onclick = policyAction(() => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能编辑策略。');
  if (!catalog?.template) throw Error('接口示例尚未加载。');
  $('policyCode').value = catalog.template;
});

$('codeUpload').onchange = policyAction(async () => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能上传策略。');
  const f = $('codeUpload').files[0];
  if (!f) return;
  if (f.size > 16000) throw Error('策略文件超过 16KB');
  $('policyCode').value = await f.text();
  $('policyName').value = f.name.replace(/\.py$/, '').replace(/[^A-Za-z0-9_-]/g, '');
});

$('configUpload').onchange = policyAction(async () => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能上传策略参数。');
  const f = $('configUpload').files[0];
  if (!f) return;
  if (f.size > 8000) throw Error('参数文件超过 8KB');
  $('policyParams').value = JSON.stringify(parseControlParameters(await f.text()), null, 2);
});

$('savePolicy').onclick = policyAction(async () => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能保存策略。');
  const name = $('policyName');
  if (!name.value || !name.reportValidity()) throw Error('请输入有效策略名。');
  $('savePolicy').disabled = true;
  try {
    const v = await api('/policies/save', {
      name: name.value,
      source: $('policyCode').value,
      parameters: parseControlParameters($('policyParams').value)
    });
    $('validationReport').textContent = `版本 ${shortPolicyVersion(v.version)} 已验证并保存，等待部署。`;
    await refreshPolicies();
    $('editPolicy').value = v.name;
    refreshVersions(v.version);
    $('policySavedVersions').open = true;
  } finally {
    $('savePolicy').disabled = false;
  }
});

$('deployPolicy').onclick = policyAction(async () => {
  if (!can('deploy')) throw Error('访客仅可查看数据，不能部署策略。');
  if (!$('confirmDeploy').checked) throw Error('请检查验证结果并勾选人工确认');
  const name = $('editPolicy').value;
  const version = $('versionSelect').value;
  if (!version) throw Error('请选择已验证版本。');
  $('deployPolicy').disabled = true;
  $('confirmDeploy').disabled = true;
  try {
    await runControlRequest(async () => {
      const fresh = await api('/status');
      if (fresh.control.automatic && fresh.control.policy === name) {
        throw Error('该策略正在运行。请先停止自动控制或切换到另一策略，再部署此版本。');
      }
      await api('/policies/deploy', {name, version, confirmed: true});
      await refreshPolicies();
      $('policyDrawerMessage').textContent = '版本已部署，可带入自动控制。';
    });
  } finally {
    renderPolicyVersion();
  }
});

$('deactivatePolicy').onclick = guarded(async () => {
  if (!can('control')) throw Error('访客仅可查看数据，不能操作空调。');
  if (!controlStatusOnline || !state.control.automatic) return;
  await runControlRequest(async () => {
    await api('/policies/deactivate', {name: state.control.policy});
    notice('已停止自动控制');
  });
});

const dataPalette = ['#6ae5c1', '#5aa9ff', '#f5c85f', '#ff9d6e', '#b18cff', '#9ae66e', '#ef4444', '#18c4d8'];
const co2Series = [
  ['sensor:DEV_28:co2:DEV_28', 'energy:lab.co2_ppm'],
  ['sensor:DEV_29:co2:DEV_29', 'energy:lab.co2_outdoor_ppm'],
];
let dataCatalog = null;
let dataCards = null;
let nextDataCardId = 0;
const dataOpenGroups = new Set(["server", "ac"]);
const dataViews = new Map();
let dataExpandedView = null;
let dataChartInstances = [];
let dataLastResponse = null;
let dataRequestId = 0;
let dataAbortController = null;
let dataExporting = false;
let rawExportFrame = null;
let dataLiveTimer = null;
let dataActiveRange = '1h';
const DATA_SOURCE = 'hardware';

function dataKey(point) {
  return `sensor:${point.sensor_id || point.sensorId}:${point.measurement}:${point.column}`;
}

function co2SeriesAliases() {
  const items = new Map(dataCatalog.groups.flatMap(group => group.series.map(item => [item.key, item])));
  const hardware = DATA_SOURCE === 'hardware';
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

const defaultDataCards = [
  {title: '服务器进风温度', role: 'server_inlet_temperature'},
  {title: '服务器出风温度', role: 'server_outlet_temperature'},
  {title: '空调回风温度', role: 'return_temperature'},
  {title: '空调送风温度', role: 'supply_temperature'},
  {title: '空调设定温度', key: 'control:setpoint'}
];

function makeDataCard(primary, title) {
  return {id: ++nextDataCardId, primary, title, keys: new Set(primary ? [primary] : [])};
}

async function loadDataCatalog() {
  const nextCatalog = await api('/catalog');
  if (dataCatalog) return;
  dataCatalog = nextCatalog;
  const available = dataCatalog.groups.flatMap(group => group.series);
  const defaultKey = ({role, key, title}) => key || available.find(item =>
    item.measurement === 'temperature' && item.role === role && item.binding_status !== 'channel_pending'
  )?.key || available.find(item =>
    item.measurement === 'temperature' && (item.label.includes(title.replace('温度', '')) ||
      (role === 'return_temperature' && item.label.includes('空调进风')))
  )?.key || null;

  dataCards = defaultDataCards.map(spec => makeDataCard(defaultKey(spec), spec.title));
  renderDataGroups();
}

function dataGroupMarkup(search, selected, picker) {
  const aliases = co2SeriesAliases();
  return dataCatalog.groups.map(group => {
    const groupId = group.id || group.label;
    const items = group.series.filter(item => !aliases.has(item.key) &&
      (!search || `${item.label} ${item.key} ${item.unit} ${item.slave_id ?? ''}`.toLowerCase().includes(search)));
    if (search && !items.length) return '';
    return `<details class="data-series-group" data-group-id="${esc(groupId)}"
      ${search || (!picker && dataOpenGroups.has(groupId)) ? 'open' : ''}>
      <summary>${esc(group.label)}</summary>
      ${items.map(item => {
        const identity = item.slave_id == null ? '' :
          `${item.sensor_id} · 地址 ${item.slave_id}${item.channel ? ' · CH' + item.channel : ''}`;
        const pending = item.binding_status === 'protocol_pending' ? ' · 协议待补充' : '';
        return `<label class="data-series-item">
          <input type="checkbox" data-series-key="${esc(item.key)}" ${selected.has(item.key) ? 'checked' : ''}>
          <span>${esc(item.label)}${identity ? `<br><small>${esc(identity + pending)}</small>` : ''}</span>
          <span class="unit">${esc(item.unit)}</span>
        </label>`;
      }).join('') || '<p class="muted">暂无测点</p>'}</details>`;
  }).join('');
}

function renderDataGroups() {
  const search = $('dataSearch').value.trim().toLowerCase();
  if (!dataCatalog) {
    $('dataGroups').innerHTML = '<p class="muted">正在加载测点目录…</p>';
    return;
  }
  const aliases = co2SeriesAliases();
  for (const card of dataCards) {
    card.primary = aliases.get(card.primary) || card.primary;
    card.keys = new Set([...card.keys].map(key => aliases.get(key) || key));
  }
  $('dataGroups').innerHTML = dataGroupMarkup(search, new Set(dataCards.map(card => card.primary)), false);
}

function disposeDataView(view) {
  if (!view) return;
  if (view.chart) {
    view.chart.dispose();
    dataChartInstances = dataChartInstances.filter(chart => chart !== view.chart);
  }
  view.element.remove();
}

function makeDataView(card, expanded = false) {
  const element = document.createElement('section');
  element.className = expanded ? 'data-chart-expanded' : 'data-chart-card';
  element.innerHTML = `<div class="data-chart-heading">
    <h3${expanded ? ' id="dataChartDialogTitle"' : ''}></h3>
    <div class="data-chart-actions">
      <details class="data-chart-picker"><summary class="secondary">曲线设置</summary>
        <div class="data-chart-picker-body">
          <input type="search" placeholder="搜索测点" aria-label="搜索此图可用曲线">
          <div class="data-chart-picker-items"></div>
        </div>
      </details>
      <button type="button" class="secondary">${expanded ? '关闭' : '放大'}</button>
    </div>
  </div><div class="data-chart"></div>`;
  element.querySelector('h3').textContent = card.title;
  const picker = element.querySelector('details');
  const search = picker.querySelector('input');
  const list = picker.querySelector('.data-chart-picker-items');
  const showItems = () => {
    list.innerHTML = dataGroupMarkup(search.value.trim().toLowerCase(), card.keys, true);
    if (!search.value.trim()) {
      for (const input of list.querySelectorAll('input:checked')) input.closest('details').open = true;
    }
  };
  picker.addEventListener('toggle', () => {
    if (picker.open) showItems();
  });
  search.addEventListener('input', showItems);
  list.addEventListener('change', guarded(async event => {
    const input = event.target.closest('[data-series-key]');
    if (!input) return;
    if (input.checked) card.keys.add(input.dataset.seriesKey);
    else card.keys.delete(input.dataset.seriesKey);
    for (const view of [dataViews.get(card.id), dataExpandedView]) {
      if (view?.card === card) {
        for (const option of view.picker.querySelectorAll('[data-series-key]')) {
          option.checked = card.keys.has(option.dataset.seriesKey);
        }
      }
    }
    await refreshData();
  }));
  element.querySelector('button').onclick = expanded
    ? () => $('dataChartDialog').close() : () => openExpandedDataChart(card);
  return {card, element, picker, plot: element.querySelector('.data-chart'), chart: null};
}

function syncDataCards() {
  const host = $('dataCharts');
  for (const [id, view] of dataViews) {
    if (!dataCards.some(card => card.id === id)) {
      disposeDataView(view);
      dataViews.delete(id);
    }
  }
  for (const card of dataCards) {
    if (dataViews.has(card.id)) continue;
    const view = makeDataView(card);
    dataViews.set(card.id, view);
    host.append(view.element);
  }
  $('dataChartsEmpty').hidden = dataCards.length > 0;
}

function openExpandedDataChart(card) {
  const dialog = $('dataChartDialog');
  if (dialog.open) return;
  dataExpandedView = makeDataView(card, true);
  $('dataExpandedChart').append(dataExpandedView.element);
  dialog.showModal();
  renderDataView(dataExpandedView, dataLastResponse);
}

$('dataChartDialog').addEventListener('close', () => {
  disposeDataView(dataExpandedView);
  dataExpandedView = null;
});

function formatDataValue(value, unit) {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return '—';
  const numeric = Number(value);
  return `${numeric.toLocaleString('zh-CN', {maximumFractionDigits: 2})}${unit ? ` ${unit}` : ''}`;
}

function insertGapBreaks(points, bucketMs, intervalMs) {
  if (!Array.isArray(points)) return [];
  const deltas = [];
  for (let index = 1; index < points.length; index++) {
    const delta = points[index].t - points[index - 1].t;
    if (Number.isFinite(delta) && delta > 0) deltas.push(delta);
  }
  deltas.sort((a, b) => a - b);
  // 使用p90判断画图的间隔
  const sorted = deltas.slice().sort((a, b) => a - b);
  // const median = deltas.length ? deltas[Math.floor(deltas.length / 2)] : 0;
  const median = sorted.length ? sorted[Math.floor((sorted.length - 1) * 0.5)] : 0;
  const p90 = sorted.length ? sorted[Math.floor((sorted.length - 1) * 0.9)] : median;
  const baseline = bucketMs > 0 ? bucketMs : intervalMs > 0 ? intervalMs : median;
  const bucket = Number(bucketMs);
  const interval = Number(intervalMs);
  // const baseline = Number.isFinite(bucket) && bucket > 0 ? bucket
  //   : Number.isFinite(interval) && interval > 0 ? interval
  //   : median;
  if (!Number.isFinite(baseline) || baseline <= 0) {
    return points.map(point => [point.t, point.v]);
  }
  // Allow normal polling jitter, but break clearly longer gaps.
  // const typical = Math.min(median || baseline, baseline * 2);
  const typical = Math.min(Math.max(median, p90), baseline * 3);
  // const threshold = Math.max(baseline * 1.5, typical * 1.8);
  const threshold = Math.max(baseline * 1.5, typical * 2);
  const data = [];
  let previous = null;
  for (const point of points) {
    if (previous && point.t - previous.t > threshold) {
      data.push([previous.t + baseline, null]);
    }
    data.push([point.t, point.v]);
    previous = point;
  }
  return data;
}

function renderDataCharts(result) {
  for (const view of dataViews.values()) renderDataView(view, result);
  if (dataExpandedView) renderDataView(dataExpandedView, result);
}

function renderDataView(view, result) {
  if (!view.chart) {
    view.chart = window.echarts.init(view.plot);
    dataChartInstances.push(view.chart);
  }
  const items = new Map((result?.series || []).map(item => [item.key, item]));
  const metadata = new Map(dataCatalog.groups.flatMap(group => group.series.map(item => [item.key, item])));
  const series = [...view.card.keys].map(key => items.get(key) || (metadata.has(key) && {...metadata.get(key), points: []})).filter(Boolean);
  const units = [...new Set(series.map(item => item.unit || '数值'))].slice(0, 2);
  if (!units.length) units.push('数值');
  const quality = new Map(series.map(item => [item.key, new Map(item.points.map(point => [point.t, point.q]))]));
  const range = dataQueryRange();
  view.chart.setOption({
    animation: false,
    color: dataPalette,
    grid: {left: 65, right: units.length === 2 ? 65 : 26, top: 49, bottom: 35},
    legend: {top: 3, type: 'scroll', textStyle: {color: '#c6e4ea', fontSize: 11}},
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#0b1a24',
      borderColor: '#2a3b48',
      textStyle: {color: '#edf4fa'},
      formatter: params => {
        if (!params.length) return '';
        const time = new Date(params[0].value[0]).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false});
        return `${time}<br>${params.map(param => {
          const q = quality.get(param.seriesId)?.get(param.value[0]);
          const showQuality = q && q !== 'ok' && q !== 'acknowledged';
          // return `${param.marker}${esc(param.seriesName)}: ${esc(formatDataValue(param.value[1], items.get(param.seriesId)?.unit))}${q && q !== 'ok' ? ` · ${esc(q)}` : ''}`;
          return `${param.marker}${esc(param.seriesName)}: ${esc(formatDataValue(param.value[1], items.get(param.seriesId)?.unit))}${showQuality ? ` · ${esc(q)}` : ''}`;
        }).join('<br>')}`;
      },
    },
    xAxis: {type: 'time', min: range.from.getTime(), max: range.to.getTime(),
      axisLine: {lineStyle: {color: '#2a3b48'}}, axisLabel: {color: '#91a5b6'}},
    yAxis: units.map((unit, index) => ({
      type: 'value', name: unit, position: index === 0 ? 'left' : 'right', scale: true,
      axisLabel: {color: '#91a5b6', formatter: value => String(Number(Number(value).toPrecision(12)))},
      nameTextStyle: {color: '#91a5b6'},
      splitLine: {show: index === 0, lineStyle: {color: '#1e303d'}}
    })),
    dataZoom: [{type: 'inside', filterMode: 'none'}],
    graphic: [{
      type: 'text', left: 'center', top: 'middle', silent: true,
      style: {text: series.some(item => item.points.some(point => point.v != null)) ? ''
        : view.card.keys.size ? '当前范围暂无数据' : '请在曲线设置中选择测点', fill: '#91a5b6'}
    }],
    series: series.map((item, index) => {
      const color = dataPalette[index % dataPalette.length];
      const rgb = color.slice(1).match(/../g).map(part => parseInt(part, 16)).join(',');
      return {
        id: item.key, name: item.label, type: 'line', yAxisIndex: Math.max(0, units.indexOf(item.unit || '数值')),
        step: item.key === 'control:setpoint' ? 'end' : false,
        smooth: item.key !== 'control:setpoint', showSymbol: false, connectNulls: false,
        data: item.key === 'control:setpoint'
          ? item.points.map(point => [point.t, point.v])
          : insertGapBreaks(item.points, result?.bucket_ms, result?.interval_ms),
        lineStyle: {width: 2, color},
        itemStyle: {color},
        areaStyle: {
          origin: 'start',
          color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
            {offset: 0, color: `rgba(${rgb},0.34)`},
            {offset: 1, color: `rgba(${rgb},0)`}
          ])
        },
        emphasis: {focus: 'series'}
      };
    })
  }, {replaceMerge: ['yAxis', 'series']});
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

function selectedDataKeys() {
  if (!dataCatalog) return [];
  const available = new Set(dataCatalog.groups.flatMap(group => group.series.map(item => item.key)));
  return [...new Set(dataCards.flatMap(card => [...card.keys]))].filter(key => available.has(key));
}

async function refreshData() {
  const request = ++dataRequestId;
  dataAbortController?.abort();
  const controller = new AbortController();
  dataAbortController = controller;
  try {
    if (!dataCatalog) await loadDataCatalog();
    if (request !== dataRequestId) return;
    if (dataActiveRange !== 'custom') setDataRange(dataActiveRange);
    syncDataCards();
    const keys = selectedDataKeys();
    if (!keys.length) {
      dataLastResponse = null;
      renderDataCharts(null);
      $('dataTable').innerHTML = '';
      $('dataStatus').textContent = '未选择测点';
      return;
    }
    const {from, to} = dataQueryRange();
    const query = new URLSearchParams({from: from.toISOString(), to: to.toISOString(), series: keys.join(',')});
    query.set('source', DATA_SOURCE);
    $('dataStatus').textContent = '正在查询数据库…';
    try {
      const result = await api('/series?' + query, undefined, {
        signal: controller.signal,
        timeout: 120000,
        timeoutMessage: '历史数据查询超时，请缩小时间范围或减少测点后重试。'
      });
      if (request !== dataRequestId) return;
      dataLastResponse = result;
      renderDataCharts(result);
      renderDataTable(result);
      const count = result.series.reduce((sum, item) => sum + item.points.length, 0);
      $('dataStatus').textContent = count ? '' : '当前范围没有采样记录';
      $('dataUpdated').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN', {hour12: false})}`;
    } catch (error) {
      if (request !== dataRequestId || error.name === 'AbortError') return;
      dataLastResponse = null;
      $('dataStatus').textContent = `查询失败：${error.message}`;
    }
  } finally {
    if (dataAbortController === controller) dataAbortController = null;
  }
}

async function openDataPage() {
  if (!$('dataFrom').value || !$('dataTo').value) setDataRange('1h');
  await refreshData();
  dataChartInstances.forEach(chart => chart.resize());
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
  if (!dataCatalog) await loadDataCatalog();
  const exists = dataCatalog.groups.some(group => group.series.some(item => item.key === key));
  if (!exists) {
    notice('该测点暂无历史数据接口');
    return;
  }
  const item = dataCatalog.groups.flatMap(group => group.series).find(item => item.key === key);
  dataCards = [makeDataCard(key, item.label)];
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
$('dataSearch').addEventListener('input', renderDataGroups);
$('dataGroups').addEventListener('toggle', event => {
  const group = event.target;
  if ($('dataSearch').value.trim() || !group.dataset.groupId || !$('dataGroups').contains(group)) return;
  if (group.open) dataOpenGroups.add(group.dataset.groupId);
  else dataOpenGroups.delete(group.dataset.groupId);
}, true);
$('dataGroups').addEventListener('change', guarded(async event => {
  const input = event.target.closest('[data-series-key]');
  if (!input) return;
  const key = input.dataset.seriesKey;
  if (input.checked) {
    const item = dataCatalog.groups.flatMap(group => group.series).find(item => item.key === key);
    dataCards.push(makeDataCard(key, item.label));
  } else {
    dataCards = dataCards.filter(card => card.primary !== key);
  }
  await refreshData();
}));
$('dataLive').addEventListener('change', () => {
  if (dataLiveTimer) clearInterval(dataLiveTimer);
  dataLiveTimer = null;
  if ($('dataLive').checked) {
    dataLiveTimer = setInterval(() => {
      if (!$('data').hidden && !dataExporting) refreshData();
    }, 5000);
  }
});

function formatSampleInterval(ms) {
  const value = Number(ms);
  if (!Number.isFinite(value) || value <= 0) return '未知';
  return value >= 1000 ? `${Number((value / 1000).toFixed(1))} 秒` : `${value} 毫秒`;
}

function startRawExportDownload(url) {
  if (!rawExportFrame || !rawExportFrame.isConnected) {
    rawExportFrame = document.createElement('iframe');
    rawExportFrame.name = 'playgroundRawExport';
    rawExportFrame.tabIndex = -1;
    rawExportFrame.setAttribute('aria-hidden', 'true');
    rawExportFrame.style.cssText = 'position:absolute;width:0;height:0;border:0;visibility:hidden;';
    document.body.appendChild(rawExportFrame);
  }
  const link = document.createElement('a');
  link.setAttribute('href', url);
  link.target = rawExportFrame.name;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

$('dataExport').onclick = guarded(async () => {
  if (!can('download')) throw Error('访客仅可查看数据，不能导出或下载数据。');
  if (dataExporting) return;
  if (!dataCatalog) await loadDataCatalog();
  const keys = selectedDataKeys();
  if (!keys.length) throw Error('请先选择至少一个测点。');
  const {from, to} = dataQueryRange();
  const query = new URLSearchParams({
    from: from.toISOString(),
    to: to.toISOString(),
    series: keys.join(','),
    source: DATA_SOURCE
  });
  const button = $('dataExport');
  dataExporting = true;
  button.disabled = true;
  button.textContent = '正在准备…';
  $('dataStatus').textContent = '正在检查原始导出范围…';
  try {
    let meta;
    try {
      meta = await api('/export/meta?' + query);
    } catch (error) {
      $('dataStatus').textContent = `导出失败：${error.message}`;
      throw error;
    }
    startRawExportDownload(window.playgroundAppUrl('api/export?' + query));
    const rows = Math.max(0, Number(meta.estimated_rows) || 0).toLocaleString('zh-CN');
    $('dataStatus').textContent = `已开始下载原始采样 CSV：${meta.series} 个测点，采样间隔约 ${formatSampleInterval(meta.interval_ms)}，预计约 ${rows} 条记录。`;
    notice('已开始下载原始采样 CSV，请在浏览器下载栏查看进度');
  } finally {
    dataExporting = false;
    button.textContent = '导出原始 CSV';
    button.disabled = !can('download');
  }
});

window.addEventListener('resize', () => {
  if (state && !$('monitor').hidden) renderLiveChart(state);
  if (!$('hvac').hidden) controlTraceChart?.resize();
  if (!$('data').hidden) dataChartInstances.forEach(chart => chart.resize());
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
$('guestLoginSubmit').disabled = false;

$('loginScriptStatus').hidden = true;
start().catch(error => {
  if (error.status !== 401) $('loginError').textContent = error.message;
});


// CX-IR001: explicit button clicks only; polling never touches the serial port.
let cxBusy = false;
let cxNextTemperatureAt = 0;
let cxResponseIsCurrent = false;

$('openCxResponse').onclick = () => $('cxResponseDialog').showModal();

function renderCx(s) {
  const cx = s.cx_ir001 || {},
    enabled = cx.enabled === true;
  const useCxPanel = s.ac_mode === 'cx_ir001' || enabled || s.control_enabled === false;
  const panel = $('cxControl');
  panel.hidden = !useCxPanel;
  $('manualForm').hidden = useCxPanel;
  $('cxResultDetails').hidden = s.ac_mode !== 'cx_ir001' && !enabled;

  // $('cxTarget').textContent = enabled ? '目标设备 · CX-IR001' : 'CX-IR001 设备指令未启用。';
  if (useCxPanel && !$('cxTemp').options.length) {
    options('cxTemp', cx.temperatures || s.actions.temperatures, 24);
  }
  if (enabled && cx.last_command && !cxBusy) showCxResult(cx.last_command);
}

function showCxFeedback(command, value, message, details, recordedAt) {
  const labels = {power: '开关机', temp: '设置温度', fan: '设置风速', mode: '设置模式', light: '设置灯光'};
  const values = {on: '开启', off: '关闭', auto: '自动', strong: '强劲', quiet: '静音',
    cool: '制冷', dry: '除湿', fan: '送风', heat: '制热'};
  const displayValue = command === 'temp' ? `${value} °C`
    : command === 'fan' && /^[1-5]$/.test(value) ? `${value} 档` : values[value] || value;
  const timestamp = recordedAt ? new Date(recordedAt).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai', hour12: false
  }) : '';
  cxResponseIsCurrent = !recordedAt;
  const history = timestamp ? `历史记录 ${timestamp}` : '';
  $('cxLastOperation').textContent = [labels[command] || command, displayValue, history].filter(Boolean).join(' · ');
  $('cxFeedback').textContent = message;
  $('cxResult').textContent = [history, message, details].filter(Boolean).join('\n\n');
  $('cxResultDetails').hidden = false;
  $('openCxResponse').disabled = false;
}

function showCxResult(r, recordedAt) {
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
  const formatFrames = record => `TX: ${record.tx || '—'}\nRX: ${record.rx || '—'}`;
  const details = steps.length ? steps.map(step =>
    `命令：${step.command} = ${step.value}\n结果：${step.communication_success ? '已应答' : '未确认'}\n${formatFrames(step)}`
  ).join('\n\n') : `命令：${r.command} = ${r.value}\n${formatFrames(r)}`;
  showCxFeedback(r.command, r.value, message, details, recordedAt);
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
  const pendingDetails = `命令：${command} = ${value}\nTX: —\nRX: —`;
  showCxFeedback(command, value, '正在发送，请勿重复操作…', pendingDetails);
  try {
    const r = await api('/ac/manual', {
      command,
      value
    });
    showCxResult(r);
    if (state && !$('hvac').hidden) nextControlTraceAt = 0;
    notice(r.communication_success ? '控制器已应答，请观察实际效果' : r.error || '执行状态不确定', !r.communication_success);
  } catch (e) {
    showCxFeedback(command, value, '请求未完成：' + e.message + '；若已发送，请先检查空调状态，不要立即重试。', pendingDetails);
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
      if (!currentUser || !controlStatusOnline || state.control.automatic || state.cx_ir001?.enabled !== true) {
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
  if (!can('control')) throw Error('访客仅可查看数据，不能操作空调。');
  if (!controlStatusOnline || state.control.automatic || controlRequestPending) {
    throw Error('请确认设备已连接、自动控制已停止且没有正在处理的控制请求。');
  }
  if (state?.cx_ir001?.enabled !== true) {
    throw Error('设备指令控制未启用，确认控制器的串口、波特率和站号后才能发送指令。');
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
  });
});
