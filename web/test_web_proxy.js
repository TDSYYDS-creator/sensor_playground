'use strict';
// Loopback-only reverse-proxy regression: no school credentials or physical devices.
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {spawn} = require('node:child_process');
const {appUrl} = require('./public/urls');
const {contentSecurityPolicy} = require('./security');
const vm = require('node:vm');
const seeds = require('./users_seed.json');

const root = path.resolve(__dirname, '..');
const origin = 'https://sslvpn.xjtu.edu.cn';
const prefix = '/web/1/http/0/10.180.62.231:3000/';
const page = origin + prefix + '?';
const checks = [];
function check(name, condition) { assert.ok(condition, name); checks.push(name); console.log('PASS', name); }
function listen(server) { return new Promise((resolve,reject) => { server.once('error',reject); server.listen(0,'127.0.0.1',()=>resolve(server.address().port)); }); }
function close(server) { return new Promise(resolve => { server.closeAllConnections(); server.close(resolve); }); }

async function main() {
  const sourceFragment = '(function(root){ return SF_FUNC_GETATT(SF_FUNC_GETATT(root,0000+4),+7); })';
  assert.throws(()=>new vm.Script("'use strict';\n"+sourceFragment), /Octal/);
  new vm.Script(sourceFragment);
  check('Reported gateway octal error reproduced and non-strict parsing verified',true);
  const elements = new Map();
  function element(id) {if(!elements.has(id))elements.set(id,{hidden:false,disabled:true,value:'',options:[],addEventListener(){},textContent:'',innerHTML:''});return elements.get(id);}
  const browser = {location:{href:page},addEventListener(){}};
  const documentStub = {getElementById:element,querySelectorAll:()=>[]};
  const context = vm.createContext({window:browser,document:documentStub,URL,URLSearchParams,AbortController,AbortSignal,setInterval:()=>0,setTimeout:()=>0,clearTimeout(){},fetch:async()=>({ok:false,status:401,headers:{get:()=> 'application/json'},json:async()=>({error:'Sign in required'})}),SF_FUNC_GETATT:(obj,key)=>key===1?element:key===4?obj.location:obj.href});
  for (const file of ['bootstrap.js','urls.js','app.js']) {
    let code = fs.readFileSync(path.join(__dirname,'public',file),'utf8');
    code = code.replaceAll('document.getElementById(', 'SF_FUNC_GETATT(document,0000+1)(');
    new vm.Script(code,{filename:file}).runInContext(context);
  }
  await new Promise(resolve=>setImmediate(resolve));
  check('Gateway-rewritten browser scripts initialize login and guest buttons',element('loginSubmit').disabled===false&&element('guestLoginSubmit').disabled===false&&element('loginScriptStatus').hidden===true);
  check('Browser API URL avoids virtualized location and stays in proxy prefix',browser.playgroundAppUrl('api/login')==='./api/login'&&new URL(browser.playgroundAppUrl('api/login'),page).href===origin+prefix+'api/login');
  for (const badHash of ["'unsafe-inline'",'sha256-not-a-hash',"sha256-'+anything"]) assert.throws(()=>contentSecurityPolicy({trusted_proxy_origins:[origin],trusted_proxy_script_hashes:[badHash]}));
  check('Malformed fingerprints and CSP directive injection rejected',true);
  check('Default CSP remains strict when no proxy fingerprints configured',contentSecurityPolicy({}).includes("script-src 'self';"));
  const token=crypto.randomBytes(24).toString('hex'), password='admin';
  const upstreamPaths=[];
  const api=http.createServer((req,res)=>{
    upstreamPaths.push(req.method+' '+req.url.split('?')[0]);
    if(req.headers.authorization!=='Bearer '+token) {res.writeHead(401);res.end();return;}
    if(req.url.startsWith('/download')) {res.writeHead(200,{'Content-Type':'text/csv'});res.end('action_id,T_set\nsimulated,24\n');return;}
    if(req.url.startsWith('/export/meta')) {res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify({raw:true,series:1,interval_ms:30000,estimated_rows:10}));return;}
    if(req.url.startsWith('/export')) {res.writeHead(200,{'Content-Type':'text/csv; charset=utf-8','Content-Disposition':'attachment; filename="runtime-raw-test.csv"'});res.end('timestamp,series,key,value,unit,quality,source\n2026-12-01T00:00:00.000Z,测试,key,1,°C,ok,hardware\n');return;}
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify(req.url==='/status'?{points:[],simulation_mode:'simulated'}:req.url.split('?')[0]==='/policies'?{policies:[{name:'ExperimentPolicy',deployed:false,version:null,versions:[{version:'abc',created_at:'2026-01-01T00:00:00+00:00',source:'PRIVATE_SOURCE',validation_cases:[],closed_loop_validation:{duration_seconds:1}}]}],template:'PRIVATE_TEMPLATE'}:{ok:true}));
  });
  let child,proxy;
  const folder=fs.mkdtempSync(path.join(root,'runtime','proxy-test-'));
  const configFile=path.join(folder,'settings.json');
  try {
    const apiPort=await listen(api);
    const reservation=http.createServer(); const port=await listen(reservation); await close(reservation);
    const cfg=JSON.parse(fs.readFileSync(path.join(root,'configs/settings.json'),'utf8'));
    cfg.api={host:'127.0.0.1',port:apiPort};
    cfg.web={...cfg.web,host:'127.0.0.1',port,trusted_proxy_origins:[origin]};
    fs.writeFileSync(configFile,JSON.stringify(cfg));
    child=spawn(process.execPath,[path.join(__dirname,'server.js')],{cwd:root,env:{...process.env,PLAYGROUND_CONFIG:path.relative(root,configFile),PLAYGROUND_API_TOKEN:token,PLAYGROUND_USER_STORE:path.relative(root,path.join(folder,'users.json'))},windowsHide:true,stdio:'pipe'});
    let childLog='';child.stderr.on('data',b=>childLog+=b);
    for(let i=0;i<100;i++) {
      try {const r=await fetch(`http://127.0.0.1:${port}/`); if(r.ok)break;} catch {}
      if(child.exitCode!==null)throw Error(childLog);
      await new Promise(resolve=>setTimeout(resolve,50));
    }
    proxy=http.createServer((req,res)=>{
      if(!req.url.startsWith(prefix)) {res.writeHead(404);res.end('Outside application prefix');return;}
      const upstream=http.request({hostname:'127.0.0.1',port,path:'/'+req.url.slice(prefix.length),method:req.method,headers:{...req.headers,host:`127.0.0.1:${port}`}},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res);});
      upstream.on('error',()=>{if(!res.headersSent)res.writeHead(502);res.end();});req.pipe(upstream);
    });
    const proxyPort=await listen(proxy);
    let cookie='';
    async function request(resource,{data,csrf,requestOrigin=origin,sendCookie=true,headers={}}={}) {
      if(sendCookie&&cookie)headers.Cookie=cookie;
      if(data!==undefined){headers['Content-Type']='application/json';headers.Origin=requestOrigin;}
      if(csrf)headers['X-CSRF-Token']=csrf;
      const r=await fetch(`http://127.0.0.1:${proxyPort}${resource}`,{method:data===undefined?'GET':'POST',headers,body:data===undefined?undefined:JSON.stringify(data)});
      const setCookie=r.headers.get('set-cookie');if(setCookie)cookie=setCookie.split(';')[0];
      return r;
    }
    check('Root and VPN API URLs resolve correctly',appUrl('api/login','http://127.0.0.1:3000/')==='http://127.0.0.1:3000/api/login'&&appUrl('api/login',page)===origin+prefix+'api/login');
    const landing=await request(prefix+'?');const html=await landing.text();
    check('Login page survives reverse-proxy prefix',landing.status===200&&html.includes('loginSubmit'));
    for(const asset of ['style.css','bootstrap.js','urls.js','app.js','digital-twin.css','digital-twin.bundle.js','models/data_center_lab.glb']) {
      const resource=new URL('./'+asset,page).pathname;
      const r=await request(resource);
      check(asset+' loads under VPN prefix',r.status===200);
    }
    for(const file of ['digital-twin.bundle.js','models/data_center_lab.glb']) {
      const resource=prefix+file+'?v=cache-test';
      const expected=fs.readFileSync(path.join(__dirname,'public',file));
      const compressed=await request(resource,{headers:{'Accept-Encoding':'gzip'}});
      const tag=compressed.headers.get('etag');
      check(file+' transfers fewer bytes and decodes to the original',compressed.headers.get('content-encoding')==='gzip'&&Number(compressed.headers.get('content-length'))<expected.length&&Buffer.from(await compressed.arrayBuffer()).equals(expected));
      const fresh=await request(resource,{headers:{'Accept-Encoding':'gzip','If-None-Match':tag}});
      check(file+' revalidates without a response body',tag&&fresh.status===304&&fresh.headers.get('cache-control')==='private, no-cache'&&fresh.headers.get('vary')==='Accept-Encoding'&&(await fresh.arrayBuffer()).byteLength===0);
      const stale=await request(resource,{headers:{'Accept-Encoding':'gzip;q=0, *;q=1','If-None-Match':'"old-version"'}});
      check(file+' serves current bytes when the validator is stale',stale.status===200&&stale.headers.get('etag')===tag&&!stale.headers.has('content-encoding')&&Buffer.from(await stale.arrayBuffer()).equals(expected));
    }
    check('Assets are relative and login/guest entries wait for JavaScript',/href="\.\/style\.css(?:\?[^"\s]+)?"/.test(html)&&html.includes('src="./urls.js?v=')&&html.includes('src="./app.js?v=')&&html.includes('id="loginSubmit" disabled')&&/<button id="guestLoginSubmit"[^>]*\bdisabled\b/.test(html));
    check('CSP still restricts scripts',landing.headers.get('content-security-policy').includes("script-src 'self'")&&!landing.headers.get('content-security-policy').includes('unsafe-inline'));
    check('Only exact configured gateway fingerprints permitted',cfg.web.trusted_proxy_script_hashes.every(hash=>landing.headers.get('content-security-policy').includes(`'${hash}'`))&&!landing.headers.get('content-security-policy').includes('unsafe-eval'));
    const loginPath=new URL(appUrl('api/login',page)).pathname;
    check('Untrusted Origin rejected',(await request(loginPath,{data:{username:'admin',password},requestOrigin:'https://example.invalid'})).status===403);
    check('Lookalike VPN Origin rejected',(await request(loginPath,{data:{username:'admin',password},requestOrigin:origin+'.example.invalid'})).status===403);
    check('Wrong password still rejected',(await request(loginPath,{data:{username:'admin',password:'incorrect'}})).status===401);
    const guestPath=new URL(appUrl('api/guest-login',page)).pathname;
    check('Guest login rejects untrusted Origin',(await request(guestPath,{data:{},requestOrigin:'https://example.invalid'})).status===403);
    const guestLogin=await request(guestPath,{data:{}});const guestInfo=await guestLogin.json();
    check('Guest enters with one click and no credentials',guestLogin.status===200&&guestInfo.username==='guest'&&guestInfo.role==='guest'&&guestInfo.guest===true&&Boolean(guestInfo.csrf));
    check('Guest permissions are read-only and non-downloadable',JSON.stringify(guestInfo.permissions)===JSON.stringify({control:false,deploy:false,manage_users:false,download:false}));
    check('Guest cookie keeps HttpOnly and SameSite',guestLogin.headers.get('set-cookie').includes('HttpOnly')&&guestLogin.headers.get('set-cookie').includes('SameSite=Strict'));
    const guestReload=await request(prefix+'api/session');const guestSession=await guestReload.json();
    check('Guest session survives reload',guestReload.status===200&&guestSession.role==='guest'&&guestSession.csrf===guestInfo.csrf);
    for(const route of ['status','catalog','series?series=x','server-history','history?file=actions.csv','runs','policies']){
      const response=await request(prefix+'api/'+route);const view=await response.json();
      check('Guest can view /api/'+route,response.status===200&&!(route==='policies'&&(Object.hasOwn(view,'template')||JSON.stringify(view).includes('PRIVATE_'))));
      if(route==='policies')check('Guest policy metadata keeps versions but omits template and imported source',view.policies[0].versions[0].version==='abc'&&!Object.hasOwn(view.policies[0].versions[0],'source'));
    }
    const beforeBlocked=upstreamPaths.length;
    check('Guest cannot download CSV',(await request(prefix+'api/download?file=actions.csv')).status===403);
    check('Guest cannot use streaming CSV export',(await request(prefix+'api/export?series=sensor%3ADEV_20%3Atemperature%3ADEV_20&source=hardware')).status===403);
    check('Guest cannot read raw export metadata',(await request(prefix+'api/export/meta?series=sensor%3ADEV_20%3Atemperature%3ADEV_20&source=hardware')).status===403);
    check('Guest cannot read imported policy source',(await request(prefix+'api/policies/source?name=RBC')).status===403);
    assert.equal((await request(prefix+'api/users')).status,403);
    assert.equal((await request(prefix+'api/users/reset-password',{data:{username:'TAN Disheng'},csrf:guestInfo.csrf})).status,403);
    check('Guest session cannot use the password-change endpoint',(await request(prefix+'api/change-password',{data:{username:'TAN Disheng',current_password:'TDSTDS',new_password:'Guest-Pass-1',confirm_password:'Guest-Pass-1'},csrf:guestInfo.csrf})).status===403);
    const guestControlRoutes=['ac/manual','manual','control','intervals','policies/save','policies/deploy','policies/deactivate','align','disturbances'];
    for(const route of guestControlRoutes)assert.equal((await request(prefix+'api/'+route,{data:{test:true},csrf:guestInfo.csrf})).status,403,route);
    check('Guest is denied every control, strategy, download and account route even with valid CSRF',true);
    check('Blocked guest requests never reach the collector',!upstreamPaths.slice(beforeBlocked).some(path=>/ (\/download|\/export(?:\/meta)?|\/manual|\/ac\/manual|\/control|\/intervals|\/policies\/source|\/policies\/save|\/policies\/deploy|\/policies\/deactivate|\/align|\/disturbances|\/users)(\?|$)/.test(path)));
    check('Guest logout requires CSRF',(await request(prefix+'api/logout',{data:{}})).status===403);
    check('Guest logout invalidates session',(await request(prefix+'api/logout',{data:{},csrf:guestInfo.csrf})).status===200&&(await request(prefix+'api/session')).status===401);
    cookie='';
    const login=await request(loginPath,{data:{username:'admin',password}});const auth=await login.json();
    check('Configured school proxy can log in',login.status===200&&auth.csrf&&auth.role==='admin');
    check('HttpOnly and SameSite cookie retained',login.headers.get('set-cookie').includes('HttpOnly')&&login.headers.get('set-cookie').includes('SameSite=Strict'));
    check('Session survives next proxied request',(await request(prefix+'api/session')).status===200);
    check('Anonymous data remains protected',(await request(prefix+'api/status',{sendCookie:false})).status===401);
    const status=await request(prefix+'api/status');
    check('Authenticated status forwarded without caching',status.status===200&&status.headers.get('cache-control')==='no-store');
    const memberPolicies=await (await request(prefix+'api/policies')).json();
    check('Members still receive policy template and imported source',memberPolicies.template==='PRIVATE_TEMPLATE'&&memberPolicies.policies[0].versions[0].source==='PRIVATE_SOURCE');
    check('Missing CSRF remains rejected',(await request(prefix+'api/align',{data:{}})).status===403);
    check('Valid CSRF forwarded through proxy',(await request(prefix+'api/align',{data:{},csrf:auth.csrf})).status===200);
    check('CX manual route requires login',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'},sendCookie:false})).status===401);
    check('CX manual route requires CSRF',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'}})).status===403);
    check('CX manual command forwarded with authenticated CSRF',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'},csrf:auth.csrf})).status===200);
    const downloadUrl=new URL(appUrl('api/download?file=actions.csv',page));
    const download=await request(downloadUrl.pathname+downloadUrl.search);
    check('CSV download retains VPN prefix',download.status===200&&(await download.text()).startsWith('action_id,'));
    const exportUrl=new URL(appUrl('api/export?series=sensor%3ADEV_20%3Atemperature%3ADEV_20&source=hardware',page));
    const exported=await request(exportUrl.pathname+exportUrl.search);
    check('Streaming CSV export retains VPN prefix, filename and UTF-8 content',exported.status===200&&exported.headers.get('content-type').startsWith('text/csv')&&exported.headers.get('content-disposition').includes('runtime-raw-test.csv')&&(await exported.text()).startsWith('timestamp,series,key,value,unit,quality,source'));
    check('Logout invalidates session',(await request(prefix+'api/logout',{data:{},csrf:auth.csrf})).status===200&&(await request(prefix+'api/session')).status===401);
    // Direct LAN browsing must continue working without a gateway Origin.
    const direct=await fetch(`http://127.0.0.1:${port}/api/login`,{method:'POST',headers:{'Content-Type':'application/json',Origin:`http://127.0.0.1:${port}`},body:JSON.stringify({username:'admin',password})});
    check('Direct login still works',direct.status===200);
    for(const seed of seeds){
      const member=await request(loginPath,{data:{username:seed.username,password:seed.initials+seed.initials}});const info=await member.json();
      assert.equal(member.status,200);assert.equal(info.username,seed.username);assert.equal(info.role,'operator');
      assert.deepEqual(info.permissions,{control:true,deploy:true,manage_users:false,download:true});
      for(const route of ['manual','policies/save','policies/deploy'])assert.equal((await request(prefix+'api/'+route,{data:{test:true},csrf:info.csrf})).status,200);
      assert.equal((await request(prefix+'api/users')).status,403);
      assert.equal((await request(prefix+'api/users/reset-password',{data:{username:'TAN Disheng'},csrf:info.csrf})).status,403);
      check(seed.username+' logs in through VPN and can control/save/deploy, but cannot reset others',true);
    }
    let wu=await request(loginPath,{data:{username:'WU Yihui',password:'WYHWYH'}});let wuAuth=await wu.json();const firstWuCookie=cookie;
    wu=await request(loginPath,{data:{username:'WU Yihui',password:'WYHWYH'},sendCookie:false});wuAuth=await wu.json();const secondWuCookie=cookie;
    check('Logged-in password change requires CSRF',(await request(prefix+'api/change-password',{data:{username:'WU Yihui',current_password:'WYHWYH',new_password:'Proxy-test-current',confirm_password:'Proxy-test-current'}})).status===403);
    check('Wrong current password rejected',(await request(prefix+'api/change-password',{data:{username:'WU Yihui',current_password:'wrong',new_password:'Proxy-test-current',confirm_password:'Proxy-test-current'},csrf:wuAuth.csrf})).status===401);
    cookie=firstWuCookie;check('Wrong current password does not revoke active session',(await request(prefix+'api/session')).status===200);cookie=secondWuCookie;
    check('User can voluntarily change own password through school proxy',(await request(prefix+'api/change-password',{data:{username:'WU Yihui',current_password:'WYHWYH',new_password:'Proxy-test-current',confirm_password:'Proxy-test-current'},csrf:wuAuth.csrf})).status===200);
    cookie=firstWuCookie;check('Other old session invalidated after password change',(await request(prefix+'api/session')).status===401);cookie='';
    check('Initial password no longer authenticates after voluntary change',(await request(loginPath,{data:{username:'WU Yihui',password:'WYHWYH'}})).status===401);
    check('New password authenticates through proxy',(await request(loginPath,{data:{username:'WU Yihui',password:'Proxy-test-current'}})).status===200);
    const admin=await request(loginPath,{data:{username:'admin',password}});const adminInfo=await admin.json();
    const listing=await request(prefix+'api/users');const listingData=await listing.json();
    check('Admin lists all 10 accounts without password hashes',listing.status===200&&listingData.users.length===10&&!JSON.stringify(listingData).includes('hash')&&!JSON.stringify(listingData).includes('salt'));
    check('Admin reset requires current admin password',(await request(prefix+'api/users/reset-password',{data:{username:'WU Yihui',admin_password:'wrong'},csrf:adminInfo.csrf})).status===401);
    const reset=await request(prefix+'api/users/reset-password',{data:{username:'WU Yihui',admin_password:password},csrf:adminInfo.csrf});const resetData=await reset.json();
    check('Admin can reset a member password',reset.status===200&&resetData.temporary_password.length>=16);
    check('Temporary password not stored in clear text',!fs.readFileSync(path.join(folder,'users.json'),'utf8').includes(resetData.temporary_password)&&!fs.readFileSync(path.join(folder,'auth_events.jsonl'),'utf8').includes(resetData.temporary_password));
    check('Reset invalidates the replaced password',(await request(loginPath,{data:{username:'WU Yihui',password:'Proxy-test-current'}})).status===401);
    check('Temporary reset password authenticates',(await request(loginPath,{data:{username:'WU Yihui',password:resetData.temporary_password}})).status===200);
    check('Username and current password suffice for logged-out voluntary change',(await request(prefix+'api/change-password',{data:{username:'ZHU Qi',current_password:'ZQZQ',new_password:'Zhu-optional-123',confirm_password:'Zhu-optional-123'},sendCookie:false})).status===200);
    check('Logged-out change replaces initial password',(await request(loginPath,{data:{username:'ZHU Qi',password:'Zhu-optional-123'}})).status===200);
    const beforeRestart=fs.readFileSync(path.join(folder,'users.json'),'utf8');
    child.kill();await new Promise(resolve=>child.once('exit',resolve));
    child=spawn(process.execPath,[path.join(__dirname,'server.js')],{cwd:root,env:{...process.env,PLAYGROUND_CONFIG:path.relative(root,configFile),PLAYGROUND_API_TOKEN:token,PLAYGROUND_WEB_PASSWORD:'Different-startup-admin-password',PLAYGROUND_USER_STORE:path.relative(root,path.join(folder,'users.json'))},windowsHide:true,stdio:'pipe'});
    child.stderr.on('data',b=>childLog+=b);
    for(let i=0;i<100;i++){try{if((await fetch(`http://127.0.0.1:${port}/`)).ok)break;}catch{}if(child.exitCode!==null)throw Error(childLog);await new Promise(resolve=>setTimeout(resolve,50));}
    check('Restart does not overwrite the stored credentials',fs.readFileSync(path.join(folder,'users.json'),'utf8')===beforeRestart);
    check('Restart clears old login sessions',(await request(prefix+'api/session')).status===401);cookie='';
    check('Changed/reset member password survives Node restart',(await request(loginPath,{data:{username:'WU Yihui',password:resetData.temporary_password}})).status===200);
    check('Unchanged initial password survives restart',(await request(loginPath,{data:{username:'SUN Yuhan',password:'SYHSYH'}})).status===200);
    check('Fixed admin password survives a different startup environment',(await request(loginPath,{data:{username:'admin',password}})).status===200);
    const authAudit=fs.readFileSync(path.join(folder,'auth_events.jsonl'),'utf8');
    check('Audit records individual actors',authAudit.includes('YANG Yu'));
    check('Audit records guest login and logout without creating a guest account',authAudit.includes('"event":"guest_login"')&&authAudit.includes('"event":"guest_logout"')&&JSON.parse(fs.readFileSync(path.join(folder,'users.json'),'utf8')).users.every(user=>user.role!=='guest'));
    fs.writeFileSync(path.join(root,'runtime','web_proxy_report.json'),JSON.stringify({passed:checks.length,checks,scope:'Local proxy emulation only; real school gateway not yet verified'},null,2));
    console.log(`${checks.length} proxy checks passed.`);
  } finally {
    if(proxy)await close(proxy);
    if(child&&child.exitCode===null){child.kill();await new Promise(resolve=>child.once('exit',resolve));}
    await close(api);
    for(const name of fs.readdirSync(folder))fs.unlinkSync(path.join(folder,name));
    fs.rmdirSync(folder);
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
