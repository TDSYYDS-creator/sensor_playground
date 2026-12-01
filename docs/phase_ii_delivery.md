# Phase II 网页集成

实时监控页顺序：机房运行概览标题 → 3D 数字孪生 → 原有指标卡片与图表。

已实现本地 Three.js、GLTFLoader、OrbitControls 打包；左键旋转、右键平移、滚轮缩放；全景、入口、背面、俯视；围护和设备显隐；点击对象显示名称及设备 ID，并显示选中边框。隐藏页面暂停渲染，登录后视图获得尺寸才初始化。

使用 `web/public/models/data_center_lab.glb`，不读取 blend。服务器通过明确的资源白名单提供 CSS、JS 和 GLB，保持现有 CSP，所有地址为相对路径。已增加注册表驱动的测点标签和历史跳转；PT100 通道已按表格顺序预分配，现场位置和实际接线仍待核实，详见 `SENSOR_REGISTRY.md`。导出 GLB 未带设备 ID 时，按 Server_01、Rack_01、Air_Conditioner_01 名称映射。

## 使用与更新

按项目原有方式重启平台，然后登录实时监控页。首次集成必须重启 Node 服务，才能加载新增路由。此任务未重启正在运行的采集或控制进程。

以后只需覆盖 `web/public/models/data_center_lab.glb` 并刷新网页；模型响应使用 no-store，通常不需重启服务。保持 Building、Equipment、Server_01、Rack_01、Air_Conditioner_01 层级名称稳定。保存 blend 不会自动导出 GLB。

## 开发与验证

依赖工具安装在被忽略的 `.tools/twin-build`：three@0.170.0、esbuild@0.24.2；测试使用 playwright@1.51.1。运行 `node web/twin-src/build.cjs` 重新生成提交到前端的 bundle，部署不需要 npm 安装。bundle 附带的 LICENSE 文件保留第三方许可。

- `node web/test_twin_browser.cjs`：本机 Edge 无头测试，隔离页面 fixture，严格 CSP，实际加载 GLB，检查视角、显隐、点击、缩放、平移、窄屏和脚本错误。不使用真实账号或设备。
- `node web/test_web_proxy.js`：60 项本地代理、资源路径、登录、权限与会话检查；不代表真实学校 WebVPN 已验收。
- `node --test web/test_auth.js`：9 项账号回归。

截图：`outputs/twin-browser.png`。旧 `digital-twin.html` 是先前独立 CDN 原型，平台正式入口为监控首页内嵌查看器。
