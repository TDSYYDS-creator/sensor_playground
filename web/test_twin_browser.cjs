// Isolated UI fixture: no production login, accounts or device connections.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || '../.tools/twin-build/node_modules/playwright');
const fs=require('node:fs'),http=require('node:http'),path=require('node:path'),assert=require('node:assert/strict');
const {contentSecurityPolicy}=require('./security');
(async()=>{
 const server=http.createServer((req,res)=>{let name=req.url.split('?')[0];if(name==='/')name='/index.html';const p=path.join(__dirname,'public',name);if(!fs.existsSync(p)){res.writeHead(404);return res.end();}let data=fs.readFileSync(p);if(name==='/index.html')data=data.toString().replace('id="shell" hidden','id="shell"').replace('id="login" class="login"','id="login" class="login" hidden').replace(/<script src="\.\/(bootstrap|urls|app)\.js[^<]*<\/script>/g,'');res.writeHead(200,{'Content-Type':name.endsWith('.js')?'application/javascript':name.endsWith('.css')?'text/css':name.endsWith('.glb')?'model/gltf-binary':'text/html','Content-Security-Policy':contentSecurityPolicy({})});res.end(data);});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
 browser=await chromium.launch({channel:'msedge',headless:true,args:['--enable-unsafe-swiftshader']});const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:'+server.address().port);await page.locator('#twinStatus').filter({hasText:'\u6a21\u578b\u5df2\u52a0\u8f7d'}).waitFor({timeout:30000});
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
   if(url.pathname.endsWith('/history'))return route.fulfill({json:{rows:[{ReadTimestamp:new Date().toISOString(),Value:'10.8',Quality:'ok',SimulationMode:'simulated'}]}});
   return route.fulfill({json:{}});
  });
  await page.addScriptTag({url:'/urls.js'});
  await page.addScriptTag({url:'/app.js'});
  await page.evaluate(s=>renderStatus(s),snapshot);
  assert.equal(await page.locator('#deviceRows tr').count(),51);
  assert.doesNotMatch(await page.locator('#deviceRows').textContent(),/通道待绑定/);
  assert.match(await page.locator('#connection').textContent(),/模拟数据/);
  await page.locator('#twinReadingMode').selectOption('all');
  await page.waitForTimeout(200);
  assert.equal(await page.locator('.twin-sensor').count(),5);
  assert.match(await page.locator('.twin-sensor-meta').first().textContent(),/模拟数据.*位置待确认/);
  await page.locator('#twinReadingMode').selectOption('none');
  await page.waitForTimeout(100);
  assert.equal(await page.locator('.twin-sensor:visible').count(),0);
  await page.locator('#twinReadingMode').selectOption('all');
  // A real zero remains visible; an expired sample must disappear from the card.
  await page.evaluate(()=>{const p=window.twinTelemetry.data.points.find(p=>p.sensor_id==='DEV_08');p.value=0;p.read_at=new Date().toISOString();window.dispatchEvent(new Event('twin:telemetry'));});
  assert.match(await page.locator('.twin-sensor-value').first().textContent(),/0.00/);
  await page.evaluate(()=>{window.twinTelemetry.data.points.find(p=>p.sensor_id==='DEV_08').read_at='2000-01-01T00:00:00Z';window.dispatchEvent(new Event('twin:telemetry'));});
  assert.match(await page.locator('.twin-sensor-meta').first().textContent(),/采样已过期/);
  await page.evaluate(s=>renderStatus(s),snapshot);
  await page.locator('.twin-sensor-card button').first().click({force:true});
  await page.locator('#historyTable').getByText('10.80 m/s').waitFor();
  assert(requests.some(u=>u.searchParams.get('sensor_id')==='DEV_08' && u.searchParams.get('measurement')==='velocity' && u.searchParams.get('column')==='DEV_08'));
  await page.locator('nav button[data-page="monitor"]').click();
  console.log('PASS site inventory, source labels, preset channels, zero/stale readings, hide-all and point history');
 }
 await page.locator('.twin-panel').screenshot({path:'outputs/twin-browser.png'});
 await page.setViewportSize({width:390,height:844});await page.waitForTimeout(300);assert((await page.locator('.twin-panel').boundingBox()).width<=390);
 assert.deepEqual(errors,[]);console.log('PASS GLB loads under strict CSP; view buttons, visibility, desktop and mobile layout; no page errors');
 }finally{if(browser)await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1});
