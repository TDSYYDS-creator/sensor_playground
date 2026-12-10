import * as THREE from 'three';

import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

import { createSensorOverlay } from './sensor-overlay.js';


const host = document.getElementById('twinViewport');
const status = document.getElementById('twinStatus');
const devices = [
    ['Building', 'ROOM_01', '机房'],
    ['Rack_01', 'RACK_01', '机柜'],
    ['Server_01', 'SERVER_01', '服务器'],
    ['Air_Conditioner_01', 'AC_01', '空调'],
    ['Solar_Panel_01', 'PV_01', '光伏板 1'],
    ['Solar_Panel_02', 'PV_02', '光伏板 2'],
    ['Solar_Panel_03', 'PV_03', '光伏板 3'],
    ['Generator_Bike_01', 'BIKE_01', '动感单车 1'],
    ['Generator_Bike_02', 'BIKE_02', '动感单车 2'],
    ['Generator_Bike_03', 'BIKE_03', '动感单车 3'],
    ['Battery_01', 'BATTERY_01', '蓄电池']
];
const deviceLabels = new Map(devices.map(([, id, label]) => [id, label]));

let started = false;

new ResizeObserver(() => {
    if (host.clientWidth && host.clientHeight && !started) {
        started = true;
        init();
    }
}).observe(host);


function init() {

    let renderer;

    try {
        renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch (e) {
        status.textContent = '无法启动 WebGL，请开启浏览器硬件加速后刷新。';
        return;
    }

    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.setClearColor(0x101c27);

    host.appendChild(renderer.domElement);

    renderer.domElement.setAttribute(
        'aria-label',
        '机房三维模型，拖动旋转，右键平移，滚轮缩放'
    );


    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, .01, 200);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    const sensorOverlay = createSensorOverlay({
        host,
        camera,
    });

    // Lighting
    scene.add(new THREE.HemisphereLight(0xc9e8ff, 0x536777, 3));

    const light = new THREE.DirectionalLight(0xffffff, 3);

    light.position.set(4, 7, 5);
    scene.add(light);

    const fill = new THREE.DirectionalLight(0xa8d5ff, 2);

    fill.position.set(-4, 3, -5);
    scene.add(fill);


    // Model and selection
    let model, labBounds, roomBounds, selection, selected;
    let restoreLabWalls = false;

    const ray = new THREE.Raycaster();

    let down;

    const info = document.getElementById('twinSelection');
    const picker = document.getElementById('twinDevice');
    const focus = document.getElementById('twinFocus');
    const details = document.getElementById('twinDetails');
    const serverDetails = document.getElementById('twinServerDetails');


    function clear() {

        if (selection) {
            scene.remove(selection);
            selection.geometry.dispose();
            selection.material.dispose();
            selection = null;
        }

        selected = null;
        focus.disabled = true;
        picker.value = '';
        info.textContent = '点击模型或选择设备';
        details.textContent = '';
        if (serverDetails) serverDetails.hidden = true;

        // 点击空白区域或清除选择时，关闭当前浮出的测点卡片。
        sensorOverlay?.clearPoint();

    }


    function select(obj) {

        clear();

        selected = obj;

        selection = new THREE.BoxHelper(obj, 0x6ae5c1);
        scene.add(selection);

        info.textContent =
            (deviceLabels.get(obj.userData.device_id) || obj.name || '模型部件') +
            (obj.userData.device_id ? ' · ' + obj.userData.device_id : '');

        picker.value = obj.name;
        focus.disabled = false;
        if (serverDetails) serverDetails.hidden = obj.userData.device_id !== 'SERVER_01';

        const size = new THREE.Box3()
            .setFromObject(obj)
            .getSize(new THREE.Vector3());

        // details.textContent =
        //     `模型包围尺寸：${size.x.toFixed(2)} × ${size.z.toFixed(2)} × ${size.y.toFixed(2)} m（X / Y / Z，含附属零件）`;

    }


    // Camera views
    function markView(kind) {

        document.querySelectorAll('[data-twin-view]').forEach(b => {
            b.setAttribute(
                'aria-pressed',
                String(b.dataset.twinView === kind)
            );
        });

    }


    function view(kind) {

        if (!model) return;

        const walls = model.getObjectByName('Lab_Walls');
        const wallToggle = document.querySelector('[data-twin-layer="Lab_Walls"]');
        // Clear the outer wall for a direct view from behind the glass room.
        if (walls && wallToggle && kind === 'rear' && walls.visible) {
            restoreLabWalls = true;
            walls.visible = wallToggle.checked = false;
        } else if (walls && wallToggle && kind !== 'rear' && restoreLabWalls) {
            restoreLabWalls = false;
            walls.visible = wallToggle.checked = true;
        }

        const offsets = {
            overview: [.8, 1.8, 2.15],
            front: [0, .2, 2],
            rear: [0, .2, -2],
            top: [0, 2.2, .001]
        };

        const v = offsets[kind] || offsets.overview;
        const bounds = kind === 'overview' ? labBounds : roomBounds;
        const center = bounds.getCenter(new THREE.Vector3());
        const radius = Math.max(...bounds.getSize(new THREE.Vector3()).toArray()) * .6;

        camera.position.copy(center).add(
            new THREE.Vector3(...v).multiplyScalar(radius / Math.min(1, camera.aspect))
        );

        controls.target.copy(center);
        controls.update();

        markView(kind);

    }


    controls.addEventListener('start', () => markView(''));


    // Device picker
    picker.addEventListener('change', () => {

        const obj = model?.getObjectByName(picker.value);

        if (!obj) {
            clear();
            return;
        }

        for (let p = obj; p && p !== model; p = p.parent) {
            p.visible = true;
        }

        document.querySelectorAll('[data-twin-layer]').forEach(b => {
            b.checked =
                model.getObjectByName(b.dataset.twinLayer)?.visible ?? false;
        });

        select(obj);

    });


    // Focus selected device
    focus.addEventListener('click', () => {

        if (!selected) return;

        const b = new THREE.Box3().setFromObject(selected);
        const c = b.getCenter(new THREE.Vector3());
        const size = b.getSize(new THREE.Vector3());

        const dist =
            size.length() /
            (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) *
            1.2 /
            Math.min(1, camera.aspect);

        const direction = camera.position
            .clone()
            .sub(controls.target)
            .normalize();

        controls.target.copy(c);

        camera.position.copy(c).addScaledVector(direction, dist);

        controls.update();

        markView('');

    });


    // Viewport resize
    function resize() {

        const w = host.clientWidth;
        const h = host.clientHeight;

        if (!w || !h) return;

        renderer.setSize(w, h);

        camera.aspect = w / h;
        camera.updateProjectionMatrix();

    }


    new ResizeObserver(resize).observe(host);

    resize();


    // View buttons
    document.querySelectorAll('[data-twin-view]').forEach(b => {
        b.addEventListener('click', () => view(b.dataset.twinView));
    });


    // Layer visibility
    document.querySelectorAll('[data-twin-layer]').forEach(b => {

        b.addEventListener('change', () => {

            if (!model) return;

            const o = model.getObjectByName(b.dataset.twinLayer);

            if (o) o.visible = b.checked;
            if (b.dataset.twinLayer === 'Lab_Walls') restoreLabWalls = false;

            clear();

        });

    });


    // Load GLB model
    const loader = new GLTFLoader();

    loader.load(
        './models/data_center_lab.glb?v=energy-devices',

        g => {

            model = g.scene;

            for (const [name, id] of devices) {
                const object = model.getObjectByName(name);
                if (object) object.userData.device_id = id;
            }
            scene.add(model);
            sensorOverlay.attach(model);

            labBounds = new THREE.Box3().setFromObject(model);
            roomBounds = new THREE.Box3().setFromObject(model.getObjectByName('Building') || model);
            const radius = Math.max(...labBounds.getSize(new THREE.Vector3()).toArray()) * .6;


            if (!Number.isFinite(radius) || radius <= 0) {
                status.textContent = '模型尺寸无效';
                return;
            }


            controls.minDistance = Math.max(.1, roomBounds.getSize(new THREE.Vector3()).length() * .035);
            controls.maxDistance = radius * 6;

            camera.far = radius * 30;
            camera.updateProjectionMatrix();

            view('overview');


            // Initialize layer controls
            document.querySelectorAll('[data-twin-layer]').forEach(b => {
                b.disabled =
                    !model.getObjectByName(b.dataset.twinLayer);
            });


            // Initialize device selector
            for (const [name, , label] of devices) {

                if (model.getObjectByName(name)) {

                    const option = document.createElement('option');

                    option.value = name;
                    option.textContent = label;

                    picker.append(option);

                }

            }

            picker.disabled = false;

            status.textContent =
                '模型已加载 · 左键旋转 / 右键平移 / 滚轮缩放';

        },


        // Loading progress
        e => {

            status.textContent = e.total
                ? `正在加载模型 · ${Math.round(e.loaded / e.total * 100)}%`
                : '正在加载模型…';

        },


        // Loading error
        e => {

            status.textContent =
                '模型加载失败，请检查 GLB 文件后刷新页面。';

            console.error('GLB load', e);

        }

    );


    // Mouse interaction
    renderer.domElement.addEventListener('pointerdown', e => {

        down = {
            x: e.clientX,
            y: e.clientY,
            button: e.button
        };

    });


    renderer.domElement.addEventListener('pointerup', e => {

        if (
            !model ||
            !down ||
            down.button !== 0 ||
            Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5
        ) {
            return;
        }

        const rect = renderer.domElement.getBoundingClientRect();

        ray.setFromCamera(
            new THREE.Vector2(
                (e.clientX - rect.left) / rect.width * 2 - 1,
                1 - (e.clientY - rect.top) / rect.height * 2
            ),
            camera
        );


        const hits = ray.intersectObject(model, true).filter(h => {

            for (let p = h.object; p; p = p.parent) {
                if (!p.visible) return false;
            }

            return true;

        });


        if (!hits.length) {
            clear();
            return;
        }


        let obj = hits[0].object;

        for (const hit of hits) {
            let device = hit.object;
            while (device && !device.userData.device_id) device = device.parent;
            const material = Array.isArray(hit.object.material)
                ? hit.object.material[hit.face?.materialIndex]
                : hit.object.material;
            const seeThrough = material?.transparent && material.opacity < .3;
            if (device) {
                obj = device;
                if (device.userData.device_id !== 'ROOM_01' || !seeThrough) break;
            }
            if (!seeThrough) break;
        }

        select(obj);

    });


    // WebGL context loss
    renderer.domElement.addEventListener('webglcontextlost', e => {

        e.preventDefault();

        status.textContent =
            '图形上下文已丢失，请刷新页面恢复。';

    });


    // Animation loop
    renderer.setAnimationLoop(() => {
        if (!host.clientWidth || !host.clientHeight || document.hidden) 
        {
            return;
        }

        controls.update();
        renderer.render(scene, camera);

        // 使用现有设备点击、下拉选择的 selected 对象。
        sensorOverlay.setSelected(selected);

        // 随相机旋转、缩放更新标签位置。
        sensorOverlay.update();
    });

}
