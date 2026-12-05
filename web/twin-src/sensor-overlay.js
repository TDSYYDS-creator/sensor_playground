// 标签采用覆盖显示，不会被玻璃或机柜遮挡，便于从外面查看测点

import * as THREE from 'three';
import { sensorMap } from './sensor-map.js';

const SERVER_ALARM_ID = 'server:thermal';
const LEVEL_RANK = { normal: 0, fault: 1, warning: 2, critical: 3 };
const LEVEL_TEXT = { normal: '正常', fault: '无数据', warning: '预警', critical: '告警' };

export function createSensorOverlay({ host, camera }) {
  const layer = document.createElement('div');
  layer.className = 'twin-sensor-layer';
  host.append(layer);
  const overview = document.createElement('div');
  overview.className = 'twin-sensor-list';
  layer.append(overview);

  const modeInput = document.getElementById('twinReadingMode');
  const typeInput = document.getElementById('twinReadingType');
  const sensorsInput = document.getElementById('twinSensors');
  const allCardsInput = document.getElementById('twinAllCards');

  const items = [];
  let attachedModel = null;
  let mapSignature = null;
  const projected = new THREE.Vector3();

  let selectedObject = null;
  let activePointId = null;
  let markerClosed = false;
  let cardStack = 2;
  let serverItem = null;

  // 按实际采样周期调整，例如每秒采样可暂用 15 秒。
  const STALE_MS = 15_000;

  function isVisible(object) {
    for (let p = object; p; p = p.parent) {
      if (!p.visible) return false;
    }
    return true;
  }

  function readRawPoint(point, spec, staleSeconds) {
    if (!point) {
      return { ...spec, value: null, message: '没有对应测点' };
    }
    if (point.fallback && Number.isFinite(point.value)) {
      return { ...spec, value: point.value, message: '模拟补位', fallback: true };
    }

    if (point.quality !== 'ok') {
      const labels = {channel_pending:'通道待绑定',protocol_pending:'协议待补充',not_installed:'安装待确认',waiting:'等待采样',disabled:'已停用',sensor_fault:'探头断线或故障',stale:'采样已过期'};
      return {
        ...spec,
        value: null,
        message: labels[point.quality] ?? `数据不可用：${point.quality ?? 'unknown'}`,
      };
    }

    if (
      point.value == null ||
      String(point.value).trim() === '' ||
      !Number.isFinite(Number(point.value))
    ) {
      return { ...spec, value: null, message: '无有效数值' };
    }

    const sampleTime = Date.parse(point.read_at);

    // 不将时间未知的读数当作“当前值”。
    if (!Number.isFinite(sampleTime)) {
      return { ...spec, value: null, message: '采样时间未知' };
    }

    if (Date.now() - sampleTime > (staleSeconds ?? 15) * 1000) {
      return { ...spec, value: null, message: '采样已过期' };
    }

    return {
      ...spec,
      value: Number(point.value),
      message: new Date(sampleTime).toLocaleTimeString('zh-CN'),
    };
  }

  function readPoint(data, config, spec) {
    const sensorId = spec.sensorId ?? config.sensorId;
    if (!sensorId) {
      return { ...spec, value: null, message: '未绑定传感器' };
    }

    const channel = spec.channel ?? 1;
    const column = spec.column ?? (
      channel === 1
        ? sensorId
        : `${sensorId}_CH${channel}`
    );

    const point = (data.points ?? []).find(p =>
      p.sensor_id === sensorId &&
      p.measurement === spec.measurement &&
      p.column === column
    );

    return readRawPoint(point, spec, data.stale_seconds);
  }

  function readValues(config) {
    const snapshot = window.twinTelemetry;
    const data = snapshot?.data;
    const specs = config.points?.length
      ? config.points
      : [{
          measurement: config.measurement,
          channel: config.channel,
          column: config.column,
          unit: config.unit,
        }];

    if (!data) {
      return specs.map(spec => ({ ...spec, value: null, message: '等待数据' }));
    }

    // 即使接口停止更新，也不能一直展示旧数值。
    if (Date.now() - snapshot.receivedAt > STALE_MS) {
      return specs.map(spec => ({ ...spec, value: null, message: '连接数据已过期' }));
    }

    if (config.source === 'fan_speed') {
      if (!data.fan_speed?.enabled) {
        return specs.map(spec => ({ ...spec, value: null, message: '未启用' }));
      }

      return [readRawPoint({
        ...data.fan_speed,
        read_at: data.fan_speed.timestamp,
      }, specs[0], data.stale_seconds)];
    }

    return specs.map(spec => readPoint(data, config, spec));
  }

  function thermalAlarms() {
    return window.twinTelemetry?.data?.thermal_alarms ?? null;
  }

  function alarmLevelForItem(item, alarms) {
    if (!alarms?.items?.length) return 'normal';

    const specs = item.config.points?.length
      ? item.config.points
      : [{ sensorId: item.config.sensorId }];
    const ids = new Set(specs.map(spec => spec.sensorId).filter(Boolean));
    if (!ids.size) return 'normal';

    let level = 'normal';
    for (const alarm of alarms.items) {
      if (!alarm || alarm.level === 'normal') continue;
      const hit = (alarm.alert_sensor_ids?.length
        ? alarm.alert_sensor_ids
        : alarm.sensor_ids) || [];
      if (!hit.some(id => ids.has(id))) continue;
      if ((LEVEL_RANK[alarm.level] ?? 0) > (LEVEL_RANK[level] ?? 0)) {
        level = alarm.level;
      }
    }
    return level;
  }

  function applyAlarmClasses(item, alarms) {
    const level = alarmLevelForItem(item, alarms);
    for (const name of ['warning', 'critical', 'fault']) {
      item.element.classList.toggle(`is-${name}`, level === name);
    }
  }

  function renderServerAlarmRow(alarm) {
    const row = document.createElement('div');
    row.className = `twin-server-row is-${alarm.level || 'normal'}`;

    const head = document.createElement('div');
    head.className = 'twin-server-row-head';

    const label = document.createElement('span');
    label.className = 'twin-server-label';
    label.textContent = alarm.label || alarm.key || '—';

    const value = document.createElement('strong');
    value.className = 'twin-server-value';
    value.textContent = alarm.value == null
      ? '—'
      : `${Number(alarm.value).toFixed(1)}${alarm.unit || '°C'}`;

    const tag = document.createElement('span');
    tag.className = 'twin-server-tag';
    tag.textContent = LEVEL_TEXT[alarm.level] || alarm.level || '';

    head.append(label, value, tag);

    const detail = document.createElement('small');
    detail.className = 'twin-server-detail';
    detail.textContent = [
      alarm.detail,
      alarm.level === 'normal' ? '' : alarm.threshold,
    ].filter(Boolean).join(' · ');
    row.title = detail.textContent;
    row.append(head, detail);
    return row;
  }

  function serverHistoryButtons(items) {
    const buttons = [];
    for (const alarm of items) {
      if (!alarm.history) continue;

      const button = document.createElement('button');
      button.type = 'button';

      if (alarm.history.kind === 'server') {
        button.textContent = alarm.key === 'cpu' ? 'CPU 历史'
          : alarm.key === 'gpu' ? 'GPU 历史' : '服务器历史';
        button.addEventListener('click', event => {
          event.stopPropagation();
          window.serverHistoryPreset = alarm.history.metric || '';
          document.getElementById('serverOpenHistory')?.click();
        });
      } else {
        button.textContent = `${alarm.label}历史`;
        button.addEventListener('click', event => {
          event.stopPropagation();
          window.dispatchEvent(new CustomEvent('sensor:history', {
            detail: alarm.history,
          }));
        });
      }
      buttons.push(button);
    }
    return buttons;
  }

  function updateServerStatus(item, alarms) {
    if (!item?.server) return;

    const rows = Array.isArray(alarms?.items) ? alarms.items : [];
    const level = alarms?.level || 'normal';
    const counts = alarms?.counts || {};
    const activeCount = (counts.critical || 0) + (counts.warning || 0) + (counts.fault || 0);

    for (const name of ['normal', 'warning', 'critical', 'fault']) {
      item.element.classList.toggle(`is-${name}`, level === name);
    }
    item.card.dataset.level = level;
    item.marker.title = `服务器热状态：${LEVEL_TEXT[level] || level}`;
    item.marker.setAttribute(
      'aria-label',
      `服务器热状态：${LEVEL_TEXT[level] || level}${activeCount > 1 ? `，${activeCount} 项异常` : ''}`,
    );

    const count = item.marker.querySelector('.twin-alarm-count');
    if (count) {
      count.hidden = activeCount <= 1;
      count.textContent = String(activeCount);
    }

    const bang = item.marker.querySelector('.twin-alarm-svg text');
    if (bang) bang.textContent = level === 'fault' ? '?' : '!';

    item.values.replaceChildren(...rows.map(renderServerAlarmRow));
    if (!rows.length) {
      const empty = document.createElement('p');
      empty.className = 'twin-server-empty';
      empty.textContent = '等待服务器热状态数据';
      item.values.append(empty);
    }

    const data = window.twinTelemetry?.data;
    const server = data?.server_telemetry;
    const source = server?.quality === 'simulated' || data?.sensor_mode === 'simulation'
      ? '模拟数据' : '实测数据';
    const updated = Number.isFinite(server?.timestamp)
      ? new Date(server.timestamp).toLocaleTimeString('zh-CN') : '';
    item.meta.textContent = rows.length
      ? `${source}${updated ? ` · ${updated}` : ''}`
      : '等待告警数据';

    const buttons = serverHistoryButtons(rows);
    item.actions.replaceChildren(...buttons);
    item.actions.hidden = buttons.length === 0;
  }

  function createServerItem(model) {
    const rack = model.getObjectByName('Rack_01') || model.getObjectByName('Server_01');
    if (!rack) return null;

    model.updateWorldMatrix(true, true);
    const bounds = new THREE.Box3().setFromObject(rack);
    if (bounds.isEmpty()) return null;

    const center = bounds.getCenter(new THREE.Vector3());
    const world = new THREE.Vector3(center.x, bounds.max.y + 0.02, center.z);
    const localPosition = rack.worldToLocal(world.clone());

    const element = document.createElement('div');
    element.className = 'twin-sensor twin-server-status is-normal';
    element.dataset.measurement = 'temperature';

    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'twin-alarm-marker';
    marker.title = '服务器热状态';
    marker.setAttribute('aria-label', '服务器热状态：正常');
    marker.setAttribute('aria-expanded', 'false');
    marker.innerHTML = `
      <span class="twin-alarm-dot" aria-hidden="true"></span>
      <svg class="twin-alarm-svg" viewBox="0 0 32 40" aria-hidden="true" focusable="false">
        <path d="M16 2 L30 27 Q31 29 28.5 29 L18.5 29 L16 38 L13.5 29 L3.5 29 Q1 29 2 27 Z"></path>
        <text x="16" y="24" text-anchor="middle">!</text>
      </svg>
      <span class="twin-alarm-count" hidden></span>`;

    const card = document.createElement('div');
    card.className = 'twin-sensor-card twin-server-card';
    card.hidden = true;
    card.dataset.level = 'normal';

    const title = document.createElement('div');
    title.className = 'twin-sensor-title';
    title.textContent = '服务器热状态';

    const values = document.createElement('div');
    values.className = 'twin-server-rows';

    const meta = document.createElement('small');
    meta.className = 'twin-sensor-meta twin-server-meta';

    const actions = document.createElement('div');
    actions.className = 'twin-server-actions';

    card.append(title, values, meta, actions);
    element.append(marker, card);
    layer.append(element);

    const item = {
      server: true,
      config: {
        id: SERVER_ALARM_ID,
        label: '服务器热状态',
        measurements: ['temperature'],
        points: [],
        confirmed: true,
      },
      object: rack,
      localPosition,
      element,
      marker,
      card,
      values,
      meta,
      actions,
      dragX: 0,
      dragY: 0,
    };

    marker.addEventListener('click', event => {
      event.stopPropagation();

      if (modeInput.value === 'floating') {
        if (card.parentElement === overview) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        else card.style.zIndex = ++cardStack;
        return;
      }

      if (activePointId === item.config.id) {
        activePointId = null;
        markerClosed = true;
      } else {
        activePointId = item.config.id;
        markerClosed = false;
      }
      modeInput.value = 'selected';
    });

    updateServerStatus(item, thermalAlarms());
    return item;
  }

  function energyNumber(value, digits = 0) {
    if (value == null || value === '') return '—';
    const numeric = Number(value);
    return Number.isFinite(numeric)
      ? numeric.toLocaleString('zh-CN', {
          minimumFractionDigits: digits,
          maximumFractionDigits: digits,
        })
      : '—';
  }

  function energyLine(label, value, unit, message) {
    const line = document.createElement('strong');
    line.className = 'twin-sensor-value';

    if (label) {
      const tag = document.createElement('small');
      tag.textContent = label;
      line.append(tag);
    }

    line.append(value == null ? `— ${unit || ''}` : `${value}${unit ? ` ${unit}` : ''}`);
    if (value == null && message) line.title = message;
    return line;
  }

  function updateEnergyItem(item) {
    const data = window.twinTelemetry?.data;
    const energy = data?.energy;
    const lines = [];
    let available = Boolean(energy);

    if (!energy) {
      lines.push(energyLine('', null, '', '等待能源数据'));
    } else if (item.energyKey === 'battery') {
      const battery = energy.battery || {};
      const power = battery.power_w == null ? null : Number(battery.power_w);
      const state = power == null ? '未接入'
        : power > 5 ? '充电' : power < -5 ? '放电' : '待机';
      lines.push(energyLine(energy.sources?.['battery.soc_pct'] === 'simulated' ? '电量（模拟）' : '电量', energyNumber(battery.soc_pct, 1), '%'));
      lines.push(energyLine(energy.sources?.['battery.power_w'] === 'simulated' ? `${state}（模拟）` : state,
        power == null ? null : `${power > 0 ? '+' : ''}${energyNumber(power, 0)}`, 'W'));
      available = battery.soc_pct != null || battery.power_w != null;
    } else if (item.energyKey === 'pv') {
      const pv = energy.pv || {};
      lines.push(energyLine(energy.sources?.['lab.illuminance_lux'] === 'simulated' ? '光照（模拟）' : '光照', energyNumber(energy.lab?.illuminance_lux, 0), 'lx'));
      lines.push(energyLine(energy.sources?.['pv.power_w'] === 'simulated' ? '发电（模拟）' : '发电', energyNumber(pv.power_w, 0), 'W'));
      available = pv.power_w != null || energy.lab?.illuminance_lux != null;
    } else {
      const bike = energy.bike || {};
      const power = bike.power_w == null ? null : Number(bike.power_w);
      const moving = power == null ? '未接入' : power > 0 ? '有人在运动' : '无人运动';
      lines.push(energyLine(energy.sources?.['bike.power_w'] === 'simulated' ? '功率（模拟）' : '功率', energyNumber(power, 0), 'W'));
      lines.push(energyLine('状态', moving, ''));
      available = power != null;
    }

    item.values.replaceChildren(...lines);
    const source = energy?.quality === 'simulated' || data?.sensor_mode === 'simulation'
      ? '模拟数据' : energy?.quality === 'mixed' ? '按项标注来源' : '实测数据';
    item.meta.textContent = available ? source : '等待能源数据';
    item.element.classList.toggle('is-unavailable', !available);
    item.card.classList.toggle('is-unavailable', !available);
  }

  function createEnergyItem(model, definition) {
    const object = model.getObjectByName(definition.objectName);
    if (!object) return null;

    model.updateWorldMatrix(true, true);
    const bounds = new THREE.Box3().setFromObject(object);
    if (bounds.isEmpty()) return null;

    const center = bounds.getCenter(new THREE.Vector3());
    const world = new THREE.Vector3(center.x, bounds.max.y + 0.02, center.z);
    const localPosition = object.worldToLocal(world.clone());

    const element = document.createElement('div');
    element.className = `twin-sensor twin-energy ${definition.className}`;
    element.dataset.measurement = 'energy';
    element.dataset.category = definition.key;

    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'twin-sensor-marker';
    marker.title = definition.label;
    marker.setAttribute('aria-label', `查看${definition.label}`);
    marker.setAttribute('aria-expanded', 'false');

    const card = document.createElement('div');
    card.className = 'twin-sensor-card';
    card.dataset.energy = definition.key;
    card.dataset.category = definition.key;
    card.hidden = true;

    const title = document.createElement('div');
    title.className = 'twin-sensor-title';
    title.textContent = definition.label;

    const values = document.createElement('div');
    values.className = 'twin-sensor-values';

    const meta = document.createElement('small');
    meta.className = 'twin-sensor-meta';

    card.append(title, values, meta);
    element.append(marker, card);
    layer.append(element);

    const item = {
      energy: true,
      energyKey: definition.key,
      config: {
        id: `energy:${definition.key}`,
        label: definition.label,
        measurements: ['energy'],
        points: [],
        confirmed: true,
      },
      object,
      localPosition,
      element,
      marker,
      card,
      values,
      meta,
      dragX: 0,
      dragY: 0,
    };

    marker.addEventListener('click', event => {
      event.stopPropagation();

      if (modeInput.value === 'floating') {
        if (card.parentElement === overview) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        else card.style.zIndex = ++cardStack;
        return;
      }

      if (activePointId === item.config.id) {
        activePointId = null;
        markerClosed = true;
      } else {
        activePointId = item.config.id;
        markerClosed = false;
      }
      modeInput.value = 'selected';
    });

    return item;
  }

  function createEnergyItems(model) {
    return [
      { key: 'battery', objectName: 'Battery_01', label: '蓄电池', className: 'twin-energy-battery' },
      { key: 'pv', objectName: 'Solar_Panel_01', label: '光伏板', className: 'twin-energy-pv' },
      { key: 'bike', objectName: 'Generator_Bike_01', label: '动感单车', className: 'twin-energy-bike' },
    ].map(definition => createEnergyItem(model, definition)).filter(Boolean);
  }

  function pointCategory(config) {
    const objectName = config.objectName || '';
    const group = config.group || '';
    if (objectName === 'Air_Conditioner_01' || group === 'ac_outlet' || group === 'ac_return') {
      return 'ac';
    }
    if (objectName === 'Server_01' || group.startsWith('server_')) {
      return 'server';
    }
    if (objectName === 'Glass_Wall_Left'
      || objectName === 'Glass_Wall_Right'
      || objectName === 'Roof_glass') {
      return 'glass';
    }
    return 'room';
  }

  function updateReadings() {
    const mapping = sensorMap(window.twinTelemetry?.data);
    const signature = JSON.stringify(mapping);
    if (attachedModel && signature !== mapSignature) {
      mapSignature = signature;
      attach(attachedModel);
      return;
    }
    const alarms = thermalAlarms();
    for (const item of items) {
      if (item.server) {
        updateServerStatus(item, alarms);
        continue;
      }

      if (item.energy) {
        updateEnergyItem(item);
        continue;
      }

      const readings = readValues(item.config);

      item.values.replaceChildren(...readings.map(reading => {
        const line = document.createElement('strong');
        line.className = 'twin-sensor-value';

        // 温湿度合并时显示“温度/湿度”标签；单值卡片保持原样。
        if (readings.length > 1 && reading.label) {
          const label = document.createElement('small');
          label.textContent = reading.label;
          line.append(label);
        }

        line.append(
          reading.value == null
            ? `— ${reading.unit}`
            : `${reading.value.toFixed(2)} ${reading.unit}${reading.fallback ? ' · 模拟' : ''}`
        );
        if (reading.value == null && reading.message) {
          line.title = reading.message;
        }
        return line;
      }));

      const source = window.twinTelemetry?.data?.sensor_mode === 'simulation' ? '模拟数据'
        : readings.some(r => r.fallback) ? '含模拟补位' : '实测数据';
      const messages = [...new Set(readings.map(r => r.message).filter(Boolean))];
      item.meta.textContent = `${source} · ${messages.join(' / ')}${item.config.confirmed ? '' : ' · 位置待确认'}`;

      const unavailable = readings.every(r => r.value == null);
      item.element.classList.toggle('is-unavailable', unavailable);
      item.card.classList.toggle('is-unavailable', unavailable);
      applyAlarmClasses(item, alarms);
    }
  }

  function attach(model) {
    attachedModel = model;
    // 允许重新加载模型时重新建立标签。
    items.length = 0;
    serverItem = null;
    overview.replaceChildren();
    layer.replaceChildren(overview);

    model.updateWorldMatrix(true, true);

    for (const config of sensorMap(window.twinTelemetry?.data)) {
      const object = model.getObjectByName(config.objectName);

      if (!object) {
        console.warn('找不到测点所属对象：', config.objectName);
        continue;
      }

      const anchor = object.getObjectByName(`SensorAnchor__${config.group || config.sensorId}`);
      const localPosition = new THREE.Vector3();
      if (anchor) {
        anchor.getWorldPosition(localPosition);
      } else {
        // 兼容未带测点锚点的旧版模型。
        const bounds = new THREE.Box3().setFromObject(object);
        if (bounds.isEmpty()) continue;
        const size = bounds.getSize(new THREE.Vector3()).multiply(new THREE.Vector3(...config.position));
        localPosition.copy(bounds.min).add(size);
      }
      object.worldToLocal(localPosition);

      const category = pointCategory(config);
      const element = document.createElement('div');
      element.className = 'twin-sensor';
      element.dataset.measurement = config.measurement;
      element.dataset.category = category;

      const marker = document.createElement('button');
      marker.type = 'button';
      marker.className = 'twin-sensor-marker';
      marker.title = config.label;
      marker.setAttribute('aria-label', `查看${config.label}`);
      marker.setAttribute('aria-expanded', 'false');

      const card = document.createElement('div');
      card.className = 'twin-sensor-card';
      card.dataset.category = category;
      card.hidden = true;

      const title = document.createElement('div');
      title.className = 'twin-sensor-title';
      title.textContent = config.label;

      const values = document.createElement('div');
      values.className = 'twin-sensor-values';

      const meta = document.createElement('small');
      meta.className = 'twin-sensor-meta';

      const specs = config.points?.length
        ? config.points
        : [{
            measurement: config.measurement,
            channel: config.channel,
            column: config.column,
            unit: config.unit,
          }];

      const historyRow = document.createElement('div');
      historyRow.className = 'twin-sensor-history';

      for (const spec of specs) {
        // CO2 等协议待补充的测量量暂时没有历史文件，不生成历史按钮。
        if (spec.history === false) continue;

        const history = document.createElement('button');
        history.type = 'button';
        history.textContent = specs.length > 1 && spec.label
          ? `${spec.label}历史`
          : '查看历史';
        history.addEventListener('click', event => {
          event.stopPropagation();
          window.dispatchEvent(new CustomEvent('sensor:history', {
            detail: {
              ...config,
              sensorId: spec.sensorId ?? config.sensorId,
              measurement: spec.measurement,
              column: spec.column,
              unit: spec.unit,
            },
          }));
        });
        historyRow.append(history);
      }

      card.append(title, values, meta, historyRow);
      element.append(marker, card);
      layer.append(element);

      marker.addEventListener('click', event => {
        event.stopPropagation();

        if (modeInput.value === 'floating') {
          if (card.parentElement === overview) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
          else card.style.zIndex = ++cardStack;
          return;
        }

        if (activePointId === config.id) {
          // 再次点击同一个圆点：关闭卡片
          activePointId = null;
          markerClosed = true;
        } else {
          // 点击其他圆点：打开对应卡片
          activePointId = config.id;
          markerClosed = false;
        }

        modeInput.value = 'selected';
      });

      const item = {
        config,
        object,
        localPosition,
        element,
        marker,
        card,
        values,
        meta,
        dragX: 0,
        dragY: 0,
      };
      items.push(item);
      makeDraggable(item);
    }

    serverItem = createServerItem(model);
    if (serverItem) {
      items.push(serverItem);
      makeDraggable(serverItem);
    }

    for (const item of createEnergyItems(model)) {
      items.push(item);
      makeDraggable(item);
    }

    updateReadings();
  }

  function setSelected(object) {
    const next = object ?? null;
    if (next === selectedObject) return;

    selectedObject = next;
    activePointId = null;
    markerClosed = false;
  }

  function clearPoint() {
    selectedObject = null;
    activePointId = null;
    markerClosed = true;
  }

  // 支持单张卡片可拖拽
  function applyDrag(item) {
    item.card.style.setProperty('--drag-x', `${item.dragX}px`);
    item.card.style.setProperty('--drag-y', `${item.dragY}px`);
  }

  function clampDrag(item) {
    const hostRect = host.getBoundingClientRect();
    const cardRect = item.card.getBoundingClientRect();
    const margin = 8;
    let dx = 0;
    let dy = 0;

    if (cardRect.left < hostRect.left + margin) {
      dx = hostRect.left + margin - cardRect.left;
    } else if (cardRect.right > hostRect.right - margin) {
      dx = hostRect.right - margin - cardRect.right;
    }

    if (cardRect.top < hostRect.top + margin) {
      dy = hostRect.top + margin - cardRect.top;
    } else if (cardRect.bottom > hostRect.bottom - margin) {
      dy = hostRect.bottom - margin - cardRect.bottom;
    }

    if (dx || dy) {
      item.dragX += dx;
      item.dragY += dy;
      applyDrag(item);
    }
  }

  function makeDraggable(item) {
    let drag = null;

    item.card.addEventListener('pointerdown', event => {
      // 按钮不触发拖拽，保证历史按钮可点
      if (event.target.closest('button')) return;
      const inGrid = modeInput.value === 'floating' && item.card.parentElement === overview;
      if (inGrid) {
        // 触屏可从标题拖出卡片，卡片其余区域仍可上下滚动。
        if (event.pointerType === 'touch' && !event.target.closest('.twin-sensor-title')) return;
        const hostRect = host.getBoundingClientRect();
        const cardRect = item.card.getBoundingClientRect();
        item.card.style.left = `${cardRect.left - hostRect.left}px`;
        item.card.style.top = `${cardRect.top - hostRect.top}px`;
        item.card.style.width = `${cardRect.width}px`;
        layer.append(item.card);
      } else if (item.card.parentElement !== item.element && item.card.parentElement !== layer) {
        return;
      }
      item.card.style.zIndex = ++cardStack;

      drag = {
        id: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        ox: item.dragX,
        oy: item.dragY,
      };

      item.card.setPointerCapture(event.pointerId);
      item.card.classList.add('is-dragging');
      event.preventDefault();
      event.stopPropagation();
    });

    item.card.addEventListener('pointermove', event => {
      if (!drag || event.pointerId !== drag.id) return;

      item.dragX = drag.ox + event.clientX - drag.x;
      item.dragY = drag.oy + event.clientY - drag.y;

      applyDrag(item);
      clampDrag(item);
    });

    const end = event => {
      if (!drag || event.pointerId !== drag.id) return;
      drag = null;
      item.card.classList.remove('is-dragging');
    };

    item.card.addEventListener('pointerup', end);
    item.card.addEventListener('pointercancel', end);
  }

  modeInput.addEventListener('change', () => {
    if (allCardsInput) allCardsInput.checked = modeInput.value === 'floating';
    activePointId = null;
    markerClosed = false;
  });

  allCardsInput?.addEventListener('change', () => {
    modeInput.value = allCardsInput.checked ? 'floating' : 'selected';
    activePointId = null;
    markerClosed = !allCardsInput.checked;
  });

  // 圆点开关同时控制测点层，重新开启时沿用卡片模式。
  sensorsInput?.addEventListener('change', () => {
    if (!sensorsInput.checked) {
      activePointId = null;
      markerClosed = true;
    } else {
      markerClosed = false;
    }
  });

  function update() {
    const width = host.clientWidth;
    const height = host.clientHeight;
    const mode = modeInput.value;
    const type = typeInput.value;
    const floating = mode === 'floating';

    // “场景显示”里的总开关关闭时，不显示任何测点标记和卡片。
    if (!(sensorsInput?.checked ?? true)) {
      overview.hidden = true;
      for (const item of items) {
        item.element.hidden = true;
        item.card.hidden = true;
        item.marker.setAttribute('aria-expanded', 'false');
      }
      return;
    }

    const useList = floating || mode === 'all' || (mode === 'selected' && !activePointId);
    const markerDismissed = markerClosed && mode === 'selected';
    let anyCardVisible = false;
    overview.classList.toggle('is-floating', floating);

    for (const item of items) {
      const moved = floating && item.card.parentElement === layer;
      const cardHost = moved ? layer : useList ? overview : item.element;
      if (item.card.parentElement !== cardHost) {
        cardHost.append(item.card);
        item.card.style.left = '';
        item.card.style.top = '';
        item.card.style.width = '';
        item.card.style.zIndex = '';
        item.dragX = 0;
        item.dragY = 0;
        applyDrag(item);
      }

      const matchesType =
        type === 'all' ||
        (item.config.measurements ?? [item.config.measurement]).includes(type);

      const objectVisible = isVisible(item.object);
      if (mode === 'none' || !matchesType || (!floating && !objectVisible)) {
        item.element.hidden = true;
        item.card.hidden = true;
        item.marker.setAttribute('aria-expanded', 'false');
        continue;
      }

      projected.copy(item.localPosition);
      item.object.localToWorld(projected);
      projected.project(camera);

      // 隐藏摄像机视野之外的测点。
      const inView =
        objectVisible &&
        Number.isFinite(projected.x) &&
        Number.isFinite(projected.y) &&
        projected.z >= -1 &&
        projected.z <= 1 &&
        Math.abs(projected.x) <= 1 &&
        Math.abs(projected.y) <= 1;

      item.element.hidden = !inView;
      if (inView) {
        item.element.style.left = `${(projected.x * 0.5 + 0.5) * width}px`;
        item.element.style.top = `${(-projected.y * 0.5 + 0.5) * height}px`;
      }

      // 点击玻璃/墙面的子网格时，也要匹配绑定在父组或房间对象上的测点。
      // 只有点击测点圆点才显示对应卡片；点击玻璃房/服务器/空调等模型对象
      // 只保留对象高亮，不再展开该类全部测点。
      const selected = Boolean(activePointId) && activePointId === item.config.id;

      const showCard =
        floating || (inView && (mode === 'all' ||
        (mode === 'selected' && !markerClosed && selected)));

      if (showCard && cardHost === overview) anyCardVisible = true;
      item.card.hidden = !showCard;
      item.marker.setAttribute('aria-expanded', String(showCard));

      // 靠近窗口顶部，或卡片本身较高时，把卡片放到测点下方。
      const anchorY = (-projected.y * 0.5 + 0.5) * height;
      const cardHeight = item.card.hidden ? 0 : item.card.offsetHeight;
      item.element.classList.toggle(
        'card-below',
        anchorY < Math.max(110, cardHeight + 20)
      );
    }

    // 列表里没有任何可见卡片时隐藏列表，避免空白区域挡住画布点击。
    overview.hidden = !useList || markerDismissed || !anyCardVisible;
  }

  window.addEventListener('twin:telemetry', updateReadings);

  // 检查数据是否过期，不进行额外网络请求。
  const timer = window.setInterval(updateReadings, 1000);

  return {
    attach,
    setSelected,
    clearPoint,
    update,
    dispose() {
      clearInterval(timer);
      window.removeEventListener('twin:telemetry', updateReadings);
      layer.remove();
    },
  };
}
