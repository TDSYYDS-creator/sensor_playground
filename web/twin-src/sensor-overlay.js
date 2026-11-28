// 标签采用覆盖显示，不会被玻璃或机柜遮挡，便于从外面查看测点

import * as THREE from 'three';
import { SENSOR_MAP } from './sensor-map.js';

export function createSensorOverlay({ host, camera }) {
  const layer = document.createElement('div');
  layer.className = 'twin-sensor-layer';
  host.append(layer);

  const modeInput = document.getElementById('twinReadingMode');
  const typeInput = document.getElementById('twinReadingType');

  const items = [];
  const projected = new THREE.Vector3();

  let selectedObject = null;
  let activePointId = null;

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

  function readValue(config) {
    const snapshot = window.twinTelemetry;
    const data = snapshot?.data;

    if (!data) {
      return { value: null, message: '等待数据' };
    }

    // 即使接口停止更新，也不能一直展示旧数值。
    if (Date.now() - snapshot.receivedAt > STALE_MS) {
      return { value: null, message: '连接数据已过期' };
    }

    let point;

    if (config.source === 'fan_speed') {
      if (!data.fan_speed?.enabled) {
        return { value: null, message: '未启用' };
      }

      point = {
        ...data.fan_speed,
        read_at: data.fan_speed.timestamp,
      };
    } else {
      if (!config.sensorId) {
        return { value: null, message: '未绑定传感器' };
      }

      const channel = config.channel ?? 1;
      const column = config.column ?? (
        channel === 1
          ? config.sensorId
          : `${config.sensorId}_CH${channel}`
      );

      point = (data.points ?? []).find(p =>
        p.sensor_id === config.sensorId &&
        p.measurement === config.measurement &&
        p.column === column
      );
    }

    if (!point) {
      return { value: null, message: '没有对应测点' };
    }

    if (point.quality !== 'ok') {
      return {
        value: null,
        message: `数据不可用：${point.quality ?? 'unknown'}`,
      };
    }

    if (
      point.value == null ||
      String(point.value).trim() === '' ||
      !Number.isFinite(Number(point.value))
    ) {
      return { value: null, message: '无有效数值' };
    }

    const sampleTime = Date.parse(point.read_at);

    // 不将时间未知的读数当作“当前值”。
    if (!Number.isFinite(sampleTime)) {
      return { value: null, message: '采样时间未知' };
    }

    if (Date.now() - sampleTime > STALE_MS) {
      return { value: null, message: '采样已过期' };
    }

    return {
      value: Number(point.value),
      message: new Date(sampleTime).toLocaleTimeString('zh-CN'),
    };
  }

  function updateReadings() {
    for (const item of items) {
      const reading = readValue(item.config);

      item.value.textContent = reading.value == null
        ? `— ${item.config.unit}`
        : `${reading.value.toFixed(2)} ${item.config.unit}`;

      item.meta.textContent = reading.message;
      item.element.classList.toggle(
        'is-unavailable',
        reading.value == null
      );
    }
  }

  function attach(model) {
    // 允许重新加载模型时重新建立标签。
    items.length = 0;
    layer.replaceChildren();

    model.updateWorldMatrix(true, true);

    for (const config of SENSOR_MAP) {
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

      const value = document.createElement('strong');
      value.className = 'twin-sensor-value';

      const meta = document.createElement('small');
      meta.className = 'twin-sensor-meta';

      card.append(title, value, meta);
      element.append(marker, card);
      layer.append(element);

      marker.addEventListener('click', event => {
        event.stopPropagation();
        activePointId = config.id;
        modeInput.value = 'selected';
      });

      items.push({
        config,
        object,
        localPosition,
        element,
        marker,
        card,
        value,
        meta,
      });
    }

    updateReadings();
  }

  function setSelected(object) {
    const next = object ?? null;
    if (next === selectedObject) return;

    selectedObject = next;
    activePointId = null;
  }

  modeInput.addEventListener('change', () => {
    activePointId = null;
  });

  function update() {
    const width = host.clientWidth;
    const height = host.clientHeight;
    const mode = modeInput.value;
    const type = typeInput.value;

    for (const item of items) {
      const matchesType =
        type === 'all' || item.config.measurement === type;

      if (!matchesType || !isVisible(item.object)) {
        item.element.hidden = true;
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
      if (!inView) continue;

      item.element.style.left =
        `${(projected.x * 0.5 + 0.5) * width}px`;
      item.element.style.top =
        `${(-projected.y * 0.5 + 0.5) * height}px`;

      const selected = activePointId
        ? activePointId === item.config.id
        : belongsTo(item.object, selectedObject);

      const showCard =
        mode === 'all' || (mode === 'selected' && selected);

      item.card.hidden = !showCard;
      item.marker.setAttribute('aria-expanded', String(showCard));

      // 靠近窗口顶部时把卡片放到测点下方。
      item.element.classList.toggle(
        'card-below',
        (-projected.y * 0.5 + 0.5) * height < 110
      );
    }
  }

  window.addEventListener('twin:telemetry', updateReadings);

  // 检查数据是否过期，不进行额外网络请求。
  const timer = window.setInterval(updateReadings, 1000);

  return {
    attach,
    setSelected,
    update,
    dispose() {
      clearInterval(timer);
      window.removeEventListener('twin:telemetry', updateReadings);
      layer.remove();
    },
  };
}