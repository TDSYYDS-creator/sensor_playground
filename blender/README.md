# 实验室三维模型

实时监测页使用 `scenes/data_center_lab_energy.blend` 导出的模型。全景包含玻璃房、实验室外墙、光伏板、动感单车和蓄电池。测点锚点按实际网格位置生成，均在玻璃房内。

使用 Blender 5.3 从项目根目录重新导出网页模型：

```powershell
blender --background blender/scenes/data_center_lab_energy.blend --python-exit-code 1 --python blender/scripts/export_energy_scene.py
```

导出会替换 `web/public/models/data_center_lab.glb`，原始 Blender 场景作为输入使用。调整测点建模位置可修改导出脚本中的 `anchor_locations()`。网页优先使用导出的 `SensorAnchor__*` 锚点，同一位置的多个测量项继续由注册表分组。

## Phase I — 照片约束的参数化重建

按 docs/agent_real2sim.md 执行。照片为本次聊天附件，未假定已保存为本地文件。

1. **信息提取**：`config/scene.json` 保存标注尺寸，单位全部为米。房间 1.52 × 3.93 × 2.50；长侧玻璃四格，各净宽 0.81、高 2.35；门 0.95 × 2.44；机柜 0.60 × 0.95 × 2.05；空调 0.805 × 0.28 × 0.30。
2. **坐标**：入口左侧地面为原点，X 向右，Y 向内，Z 向上。围护尺寸暂按外轮廓标注基准使用，厚度不确定，因此不宣称净空尺寸已验证。glTF 导出自动变换为 `(x,z,-y)`，网页不要再次旋转模型。
3. **结构**：Building、Equipment、Sensor_Anchors、Energy_System_Anchors 分层；机柜下含 Server_01。传感器和能源系统为空锚点，原点位置不代表实际安装位置。
4. **自动化**：运行 `blender --background --python blender/scripts/build_scene.py`。本项目也可用 `.venv/Scripts/python.exe` 配合 `PYTHONPATH=.tools/blender-python` 运行。使用 bpy 5.0.1；库单独安装，不写入平台依赖。
5. **旧版检查和导出**：旧版脚本生成 `scenes/data_center_lab.blend`、同一路径的网页 GLB 及 `renders` 下的预览图。更新网页场景时运行上方的能源场景导出命令。
6. **网页预览**：平台静态目录中的 `digital-twin.html`；或在 `web/public` 启动 Python HTTP 服务后打开该页面。Three.js 使用固定版本 CDN，需要网络；网页交互尚须浏览器验收。

## 测量解释与限制

- 机柜距门 143 暂按 cm，取入口平面至机柜前面；机柜距右壁 61.5 cm 是背面照片视角，暂映射至工程左壁。因此机柜 X 范围为 0.615–1.215 m，Y 为 1.43–2.38 m。
- 机柜 205 cm 暂含 8 cm 轮高。空调 211 cm 暂指机身底边，其顶边为 2.41 m。空调纵向位置为估计。
- 服务器标注 7.5 cm、离地 66 cm 原样保留；图片中橙线可能跨越多块设备，未凭外观改成标准 U 数。
- 门的 244 cm 暂解释为门扇外框高度；玻璃厚度和金属框深为估计。长墙剩余宽度分配至五个框柱，为建模推导而非测量。
- 本版只重建主要设备；照片中其他服务器、仪表、线缆及外部办公家具未作为已测设备加入。透明玻璃为可读性近似材质，不用于光学或热学计算。

需要补测的优先项：确认距门/侧壁的测量端点、机柜高度是否包含轮子、空调底边高度及距入口位置、框架截面和玻璃厚度。
