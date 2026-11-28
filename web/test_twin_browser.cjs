// Isolated UI fixture: no production login, accounts or device connections.
const {chromium}=require('../.tools/twin-build/node_modules/playwright');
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
 await page.locator('.twin-panel').screenshot({path:'outputs/twin-browser.png'});
 await page.setViewportSize({width:390,height:844});await page.waitForTimeout(300);assert((await page.locator('.twin-panel').boundingBox()).width<=390);
 assert.deepEqual(errors,[]);console.log('PASS GLB loads under strict CSP; view buttons, visibility, desktop and mobile layout; no page errors');
 }finally{if(browser)await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1});
