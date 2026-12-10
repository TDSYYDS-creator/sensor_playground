// Isolated UI fixture: no production login, accounts or device connections.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || '../.tools/twin-build/node_modules/playwright');
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),assert=require('node:assert/strict');
const {contentSecurityPolicy}=require('./security');
(async()=>{
 const server=http.createServer((req,res)=>{let name=req.url.split('?')[0];if(name==='/')name='/index.html';const p=path.join(__dirname,'public',name);if(!fs.existsSync(p)){res.writeHead(404);return res.end();}let data=fs.readFileSync(p);if(name==='/index.html')data=data.toString().replace('id="shell" hidden','id="shell"').replace('id="login" class="login"','id="login" class="login" hidden').replace(/<script src="\.\/(bootstrap|urls|app)\.js[^<]*<\/script>/g,'');res.writeHead(200,{'Content-Type':name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':name.endsWith('.glb')?'model/gltf-binary':'text/html','Content-Security-Policy':contentSecurityPolicy({})});res.end(data);});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
 browser=await chromium.launch({channel:process.env.PLAYWRIGHT_CHANNEL || 'msedge',headless:true,args:['--enable-unsafe-swiftshader']});const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:'+server.address().port);await page.locator('#twinStatus').filter({hasText:'\u6a21\u578b\u5df2\u52a0\u8f7d'}).waitFor({timeout:30000});
 const threePath = '../.tools/twin-build/node_modules/three';
 const {Box3, PerspectiveCamera, Vector3} = await import(threePath + '/build/three.module.js');
 const {GLTFLoader} = await import(threePath + '/examples/jsm/loaders/GLTFLoader.js');
 const asset = fs.readFileSync(path.join(__dirname, 'public/models/data_center_lab.glb'));
 const {scene: deviceModel} = await new GLTFLoader().parseAsync(
  asset.buffer.slice(asset.byteOffset, asset.byteOffset + asset.byteLength), ''
 );
 deviceModel.updateMatrixWorld(true);
 const devicePicker = page.locator('#twinDevice');
 for (const name of ['Solar_Panel_02', 'Solar_Panel_03', 'Generator_Bike_02', 'Generator_Bike_03', 'Building']) {
  const device = deviceModel.getObjectByName(name);
  const part = name === 'Building' ? device.getObjectByName('Roof_glass')
   : device.children.find(obj => /^(Anodized.PV.module.frame|Generator.enclosure)/.test(obj.name));
  await page.locator('[data-twin-view="top"]').click();
  await devicePicker.selectOption(name);
  await page.locator('#twinFocus').click();
  await devicePicker.selectOption('');
  const viewport = await page.locator('#twinViewport canvas').boundingBox();
  const camera = new PerspectiveCamera(40, viewport.width / viewport.height, .01, 200);
  const box = new Box3().setFromObject(device);
  const center = box.getCenter(new Vector3());
  const distance = box.getSize(new Vector3()).length() * 1.2 / (2 * Math.tan(Math.PI / 9) * Math.min(1, camera.aspect));
  camera.position.copy(center).addScaledVector(new Vector3(0, 2.2, .001).normalize(), distance);
  camera.lookAt(center);
  camera.updateMatrixWorld(true);
  const partBox = new Box3().setFromObject(part);
  const partCenter = partBox.getCenter(new Vector3());
  if (name === 'Building') partCenter.x = partBox.min.x + .2 * (partBox.max.x - partBox.min.x);
  const projected = partCenter.project(camera);
  await page.mouse.click(viewport.x + (projected.x + 1) * viewport.width / 2,
   viewport.y + (1 - projected.y) * viewport.height / 2);
  assert.equal(await devicePicker.inputValue(), name);
  if (name === 'Building') assert.equal(await devicePicker.locator('option:checked').textContent(), '机房');
 }
 const bounds=await page.locator('#twinViewport').boundingBox();assert(bounds.width>500);await page.locator('[data-twin-view="rear"]').click();await page.locator('[data-twin-layer="Building"]').uncheck();await page.waitForTimeout(500);
 const canvas=page.locator('#twinViewport canvas');const cb=await canvas.boundingBox();
 await page.mouse.click(cb.x+cb.width*.475,cb.y+cb.height*.60);
 assert.notEqual(await page.locator('#twinSelection').textContent(),'点击模型中的设备');
 await page.mouse.move(cb.x+cb.width/2,cb.y+cb.height/2);await page.mouse.wheel(0,-250);
 await page.mouse.down({button:'right'});await page.mouse.move(cb.x+cb.width/2+35,cb.y+cb.height/2+15,{steps:5});await page.mouse.up({button:'right'});
 await page.locator('#twinDevice').selectOption('Server_01');
 assert.match(await page.locator('#twinSelection').textContent(),/SERVER_01/);
 await page.locator('#twinFocus').click();
 await page.locator('[data-twin-layer="Equipment"]').uncheck();
 assert(await page.locator('#twinFocus').isDisabled());
 await page.locator('#twinDevice').selectOption('Air_Conditioner_01');
 assert(await page.locator('[data-twin-layer="Equipment"]').isChecked());
 await page.locator('#twinFocus').click();
 assert.match(await page.locator('#twinSelection').textContent(),/AC_01/);
 if(process.argv.includes('--site')) {
  const snapshot=JSON.parse(fs.readFileSync(path.join(__dirname,'../runtime/site_status_fixture.json'),'utf8'));
  snapshot.points.forEach(p=>{if(p.read_at)p.read_at=new Date().toISOString();});
  const requests=[];
  await page.route('**/api/**',route=>{
   const url=new URL(route.request().url());requests.push(url);
   if(url.pathname.endsWith('/session'))return route.fulfill({json:{username:'Fixture',role:'member',csrf:'fixture'}});
   if(url.pathname.endsWith('/status'))return route.fulfill({json:snapshot});
   if(url.pathname.endsWith('/policies'))return route.fulfill({json:{policies:[],template:''}});
   if(url.pathname.endsWith('/runs'))return route.fulfill({json:{runs:[snapshot.run]}});
   const catalog={groups:[{key:'environment',label:'环境',series:[{key:'sensor:DEV_19:temperature:DEV_19',label:'实验室温度',unit:'°C',group:'environment'}]},{key:'ac',label:'空调测点',series:[{key:'sensor:DEV_08:velocity:DEV_08',label:'空调出风风速',unit:'m/s',group:'ac'}]}]};
   if(url.pathname.endsWith('/catalog'))return route.fulfill({json:catalog});
   if(url.pathname.endsWith('/series')){
    const keys=(url.searchParams.get('series')||'').split(',').filter(Boolean);
    return route.fulfill({json:{from:new Date(Date.now()-3600000).toISOString(),to:new Date().toISOString(),bucket_ms:10000,series:keys.map(key=>({key,label:key.includes('DEV_08')?'空调出风风速':'实验室温度',unit:key.includes('velocity')?'m/s':'°C',group:key.includes('DEV_08')?'ac':'environment',points:[{t:Date.now()-60000,v:key.includes('DEV_08')?10.8:28.1,q:'ok'},{t:Date.now(),v:key.includes('DEV_08')?10.9:28.4,q:'ok'}]}))}});
   }
   if(url.pathname.endsWith('/history'))return route.fulfill({json:{rows:[{ReadTimestamp:new Date().toISOString(),Value:'10.8',Quality:'ok',SimulationMode:'simulated'}]}});
   return route.fulfill({json:{}});
  });
  await page.addScriptTag({url:'/urls.js'});
  await page.addScriptTag({url:'/app.js'});
  await page.evaluate(s=>renderStatus(s),snapshot);
  assert.equal(await page.locator('#energyQuality').textContent(),'模拟数据');
  assert.notEqual(await page.locator('#energyLabTemp').textContent(),'—');
  assert.match(await page.locator('#energyPvToday').textContent(),/\d/);
  assert.equal(await page.locator('#energyDevices .energy-device').count(),4);
  assert.equal(await page.locator('.twin-sensor[data-category="server"]').count(),6);
  assert.equal(await page.locator('.twin-sensor[data-category="ac"]').count(),2);
  assert.equal(await page.locator('.twin-sensor[data-category="glass"]').count(),6);
  assert.equal(await page.locator('.twin-sensor[data-category="battery"]').count(),1);
  assert.equal(await page.locator('.twin-sensor[data-category="pv"]').count(),1);
  assert.equal(await page.locator('.twin-sensor[data-category="bike"]').count(),1);
  assert.equal(await page.locator('#deviceRows tr').count(),57);
  assert.doesNotMatch(await page.locator('#deviceRows').textContent(),/通道待绑定/);
  assert.match(await page.locator('#connection').textContent(),/观测正常/);
  const allCards = page.locator('#twinAllCards');
  const openCards = page.locator('.twin-sensor-card:not([hidden])');
  const movedCards = page.locator('.twin-sensor-layer > .twin-sensor-card');
  assert(await page.locator('#twinSensors').isChecked());
  assert(await allCards.isChecked());
  await page.locator('.twin-sensor-list.is-floating .twin-sensor-card').first().waitFor();
  assert.equal(await openCards.count(),25);
  const title = await page.locator('.twin-sensor-list.is-floating .twin-sensor-title').first().boundingBox();
  await page.mouse.move(title.x + 10, title.y + 5);
  await page.mouse.down();
  await page.mouse.move(title.x + 240, title.y + 45, {steps:5});
  await page.mouse.up();
  assert.equal(await movedCards.count(),1);
  assert.equal(await openCards.count(),25);
  await allCards.uncheck();
  await page.locator('.twin-sensor-card:visible').first().waitFor({state:'hidden'});
  assert.equal(await openCards.count(),0);
  assert((await page.locator('.twin-sensor-marker:visible').count())>0);
  await allCards.check();
  await page.locator('.twin-sensor-list.is-floating .twin-sensor-card').first().waitFor();
  assert.equal(await openCards.count(),25);
  await page.locator('#twinReadingMode').selectOption('all');
  await page.waitForTimeout(200);
  assert.equal(await page.locator('.twin-sensor').count(),25);
  assert.match(await page.locator('.twin-sensor-meta').first().textContent(),/模拟数据.*位置待确认/);
  const roomRight = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'房间右'});
  assert.equal(await roomRight.count(),1);
  assert.match(await roomRight.textContent(),/温度/);
  assert.match(await roomRight.textContent(),/湿度/);
  assert.match(await roomRight.textContent(),/%RH/);
  assert.deepEqual(await roomRight.locator('button').allTextContents(),['温度历史','湿度历史']);

  const roomCenter = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'房间中'});
  assert.equal(await roomCenter.count(),1);
  assert.match(await roomCenter.textContent(),/温度/);
  assert.match(await roomCenter.textContent(),/湿度/);
  assert.match(await roomCenter.textContent(),/CO2/);
  assert.match(await roomCenter.textContent(),/ppm/);
  assert.deepEqual(await roomCenter.locator('button').allTextContents(),['温度历史','湿度历史']);

  const batteryCard = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'蓄电池电量'});
  assert.equal(await batteryCard.count(),1);
  assert.match(await batteryCard.textContent(),/电量/);
  assert.match(await batteryCard.textContent(),/%/);
  assert.match(await batteryCard.textContent(),/W/);

  const pvCard = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'光伏板光照'});
  assert.equal(await pvCard.count(),1);
  assert.match(await pvCard.textContent(),/光照/);
  assert.match(await pvCard.textContent(),/发电/);
  assert.match(await pvCard.textContent(),/lx/);

  const bikeCard = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'动感单车功率'});
  assert.equal(await bikeCard.count(),1);
  assert.match(await bikeCard.textContent(),/功率/);
  assert.match(await bikeCard.textContent(),/运动/);

  const serverOutlet = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'服务器出风左温度'});
  assert.equal(await serverOutlet.count(),1);
  assert.match(await serverOutlet.textContent(),/温度/);
  assert.match(await serverOutlet.textContent(),/风速/);
  assert.deepEqual(await serverOutlet.locator('button').allTextContents(),['温度历史','风速历史']);

  const acOutlet = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'空调出风'});
  assert.equal(await acOutlet.count(),1);
  assert.match(await acOutlet.textContent(),/左温度/);
  assert.match(await acOutlet.textContent(),/右温度/);
  assert.match(await acOutlet.textContent(),/风速/);
  assert.deepEqual(await acOutlet.locator('button').allTextContents(),['左温度历史','右温度历史','风速历史']);

  const acReturn = page.locator('.twin-sensor-list .twin-sensor-card').filter({hasText:'空调回风'});
  assert.equal(await acReturn.count(),1);
  assert.match(await acReturn.textContent(),/左温度/);
  assert.match(await acReturn.textContent(),/右温度/);
  assert.deepEqual(await acReturn.locator('button').allTextContents(),['左温度历史','右温度历史']);

  await page.locator('#twinReadingMode').selectOption('none');
  await page.waitForTimeout(100);
  assert.equal(await page.locator('.twin-sensor-marker:visible').count(),0);
  await page.locator('#twinReadingMode').selectOption('all');
  await page.waitForTimeout(200);
  // A real zero remains visible; an expired sample must disappear from the card.
  await page.evaluate(()=>{const p=window.twinTelemetry.data.points.find(p=>p.sensor_id==='DEV_08');p.value=0;p.read_at=new Date().toISOString();window.dispatchEvent(new Event('twin:telemetry'));});
  assert.match(await acOutlet.textContent(),/0\.00 m\/s/);
  await page.evaluate(()=>{window.twinTelemetry.data.points.find(p=>p.sensor_id==='DEV_08').read_at='2000-01-01T00:00:00Z';window.dispatchEvent(new Event('twin:telemetry'));});
  assert.match(await acOutlet.locator('.twin-sensor-meta').textContent(),/采样已过期/);
  await page.evaluate(s=>renderStatus(s),snapshot);
  await acOutlet.getByRole('button',{name:'风速历史'}).click({force:true});
  await page.locator('.data-chart canvas').first().waitFor();
  assert(requests.some(u=>u.pathname.endsWith('/series') && (u.searchParams.get('series')||'').includes('sensor:DEV_08:velocity:DEV_08')));
  await page.locator('nav button[data-page="monitor"]').click();
  await page.locator('#twinReadingMode').selectOption('selected');
  await page.waitForTimeout(100);
  const marker = page.locator('.twin-sensor-marker:visible').first();
  const floatingCard = page.locator('.twin-sensor > .twin-sensor-card:not([hidden])');
  await marker.click();
  await page.waitForTimeout(150);
  assert.equal(await floatingCard.count(),1);
  await marker.click();
  await page.waitForTimeout(150);
  assert.equal(await floatingCard.count(),0);
  await marker.click();
  await page.waitForTimeout(150);
  assert.equal(await floatingCard.count(),1);
  const twinCanvas = page.locator('#twinViewport canvas');
  const twinBox = await twinCanvas.boundingBox();
  await page.mouse.click(twinBox.x + twinBox.width - 12, twinBox.y + twinBox.height - 12);
  await page.waitForTimeout(200);
  assert.equal(await floatingCard.count(),0);
  await page.locator('#twinReadingMode').selectOption('selected');
  await page.locator('#twinDevice').selectOption('Server_01');
  await page.waitForTimeout(120);
  assert.equal(await page.locator('.twin-sensor-card:not([hidden])').count(),0);
  await page.locator('#twinDevice').selectOption('Air_Conditioner_01');
  await page.waitForTimeout(120);
  assert.equal(await page.locator('.twin-sensor-card:not([hidden])').count(),0);
  await page.locator('#twinSensors').uncheck();
  await page.waitForTimeout(150);
  assert.equal(await page.locator('.twin-sensor-marker:visible').count(),0);
  await page.locator('#twinSensors').check();
  await page.waitForTimeout(150);
  assert((await page.locator('.twin-sensor-marker:visible').count())>0);
  await page.locator('#twinReadingMode').selectOption('all');
  await page.locator('nav button[data-page="data"]').click();
  await page.waitForTimeout(900);
  assert.equal(await page.locator('.data-chart canvas').count(),1);
  assert.match(await page.locator('#dataStatus').textContent(),/数据点/);
  assert((await page.locator('#dataTable tr').count())>1);
  await page.locator('nav button[data-page="monitor"]').click();
  await page.waitForTimeout(200);
  console.log('PASS site inventory, source labels, grouped temp/wind cards, sensor master toggle, marker toggle/blank close, database data page, zero/stale readings, hide-all and point history');
 }
 await page.locator('.twin-panel').screenshot({path:'outputs/twin-browser.png'});
 await page.setViewportSize({width:390,height:844});await page.waitForTimeout(300);assert((await page.locator('.twin-panel').boundingBox()).width<=390);
 assert.deepEqual(errors,[]);console.log('PASS GLB loads under strict CSP; view buttons, visibility, desktop and mobile layout; no page errors');
 }finally{if(browser)await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1});
