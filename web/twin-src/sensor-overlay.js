// 标签采用覆盖显示，不会被玻璃或机柜遮挡，便于从外面查看测点

import * as THREE from 'three';
import { sensorMap } from './sensor-map.js';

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

  const items = [];
  let attachedModel = null;
  let mapSignature = null;
  const projected = new THREE.Vector3();

  let selectedObject = null;
  let activePointId = null;
  let markerClosed = false;

  // 按实际采样周期调整，例如每秒采样可暂用 15 秒。
  const STALE_MS = 15_000;

  function isVisible(object) {
    for (let p = object; p; p = p.parent) {
      if (!p.visible) return false;
    }
    return true;
  }

  function belongsTo(object, ancestor) {
    if (!ancestor) return false;

    for (let p = object; p; p = p.parent) {
      if (p === ancestor) return true;
    }
    return false;
  }

  function readRawPoint(point, spec, staleSeconds) {
    if (!point) {
      return { ...spec, value: null, message: '没有对应测点' };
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

  function updateReadings() {
    const mapping = sensorMap(window.twinTelemetry?.data);
    const signature = JSON.stringify(mapping);
    if (attachedModel && signature !== mapSignature) {
      mapSignature = signature;
      attach(attachedModel);
      return;
    }
    for (const item of items) {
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
            : `${reading.value.toFixed(2)} ${reading.unit}`
        );
        if (reading.value == null && reading.message) {
          line.title = reading.message;
        }
        return line;
      }));

      const source = window.twinTelemetry?.data?.sensor_mode === 'simulation' ? '模拟数据' : '实测数据';
      const messages = [...new Set(readings.map(r => r.message).filter(Boolean))];
      item.meta.textContent = `${source} · ${messages.join(' / ')}${item.config.confirmed ? '' : ' · 位置待确认'}`;

      const unavailable = readings.every(r => r.value == null);
      item.element.classList.toggle('is-unavailable', unavailable);
      item.card.classList.toggle('is-unavailable', unavailable);
    }
  }

  function attach(model) {
    attachedModel = model;
    // 允许重新加载模型时重新建立标签。
    items.length = 0;
    overview.replaceChildren();
    layer.replaceChildren(overview);

    model.updateWorldMatrix(true, true);

    for (const config of sensorMap(window.twinTelemetry?.data)) {
      const object = model.getObjectByName(config.objectName);

      if (!object) {
        console.warn('找不到测点所属对象：', config.objectName);
        continue;
      }

      const bounds = new THREE.Box3().setFromObject(object);
      if (bounds.isEmpty()) continue;

      const size = bounds.getSize(new THREE.Vector3());

      // 先计算世界坐标，再转为对象局部坐标。
      // 对象之后移动或旋转，标签仍可跟随。
      const localPosition = new THREE.Vector3(
        bounds.min.x + size.x * config.position[0],
        bounds.min.y + size.y * config.position[1],
        bounds.min.z + size.z * config.position[2]
      );
      object.worldToLocal(localPosition);

      const element = document.createElement('div');
      element.className = 'twin-sensor';
      element.dataset.measurement = config.measurement;

      const marker = document.createElement('button');
      marker.type = 'button';
      marker.className = 'twin-sensor-marker';
      marker.title = config.label;
      marker.setAttribute('aria-label', `查看${config.label}`);
      marker.setAttribute('aria-expanded', 'false');

      const card = document.createElement('div');
      card.className = 'twin-sensor-card';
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
      // 只允许拖“悬浮卡片”，列表里的卡片不拖
      if (item.card.parentElement !== item.element) return;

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
    activePointId = null;
    markerClosed = false;
  });

  // “场景显示”里的总开关：默认关闭，打开后按当前显示方式展示测点。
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

    // 多卡片采用可滚动列表，避免同一设备上的标签互相遮挡。
    const useList = mode === 'all' || (mode === 'selected' && !activePointId);
    const markerDismissed = markerClosed && mode === 'selected';
    let anyCardVisible = false;

    for (const item of items) {
      const cardHost = useList ? overview : item.element;
      // if (item.card.parentElement !== cardHost) cardHost.append(item.card);
      // 切换卡片宿主时重置拖动偏移
      // 点击圆点 → 卡片浮出 → 可以拖；
      // 切到“全部开启”或点其他设备 → 卡片回到列表 → 偏移清零；
      // 再点圆点 → 从原位置重新浮出。
      if (item.card.parentElement !== cardHost) {
        cardHost.append(item.card);

        // 卡片进入左侧列表时，清掉之前的拖动偏移
        if (cardHost === overview) {
          item.dragX = 0;
          item.dragY = 0;
          applyDrag(item);
        }
      }

      const matchesType =
        type === 'all' ||
        (item.config.measurements ?? [item.config.measurement]).includes(type);

      if (mode === 'none' || !matchesType || !isVisible(item.object)) {
        item.element.hidden = true;
        item.card.hidden = true;
        continue;
      }

      projected.copy(item.localPosition);
      item.object.localToWorld(projected);
      projected.project(camera);

      // 隐藏摄像机视野之外的测点。
      const inView =
        Number.isFinite(projected.x) &&
        Number.isFinite(projected.y) &&
        projected.z >= -1 &&
        projected.z <= 1 &&
        Math.abs(projected.x) <= 1 &&
        Math.abs(projected.y) <= 1;

      item.element.hidden = !inView;
      if (!inView) { item.card.hidden = true; continue; }

      item.element.style.left =
        `${(projected.x * 0.5 + 0.5) * width}px`;
      item.element.style.top =
        `${(-projected.y * 0.5 + 0.5) * height}px`;

      // 点击玻璃/墙面的子网格时，也要匹配绑定在父组或房间对象上的测点。
      const selected = activePointId
        ? activePointId === item.config.id
        : belongsTo(item.object, selectedObject) ||
          belongsTo(selectedObject, item.object);

      const showCard =
        mode === 'all' ||
        (mode === 'selected' && !markerClosed && selected);

      if (showCard) anyCardVisible = true;
      item.card.hidden = !showCard;
      item.marker.setAttribute('aria-expanded', String(showCard));

      // 靠近窗口顶部时把卡片放到测点下方。
      item.element.classList.toggle(
        'card-below',
        (-projected.y * 0.5 + 0.5) * height < 110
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
