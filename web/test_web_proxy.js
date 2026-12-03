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
  const context = vm.createContext({window:browser,document:documentStub,URL,URLSearchParams,AbortSignal,setInterval:()=>0,setTimeout:()=>0,clearTimeout(){},fetch:async()=>({ok:false,status:401,headers:{get:()=> 'application/json'},json:async()=>({error:'Sign in required'})}),SF_FUNC_GETATT:(obj,key)=>key===1?element:key===4?obj.location:obj.href});
  for (const file of ['bootstrap.js','urls.js','app.js']) {
    let code = fs.readFileSync(path.join(__dirname,'public',file),'utf8');
    code = code.replaceAll('document.getElementById(', 'SF_FUNC_GETATT(document,0000+1)(');
    new vm.Script(code,{filename:file}).runInContext(context);
  }
  await new Promise(resolve=>setImmediate(resolve));
  check('Gateway-rewritten browser scripts initialize login button',element('loginSubmit').disabled===false&&element('loginScriptStatus').hidden===true);
  check('Browser API URL avoids virtualized location and stays in proxy prefix',browser.playgroundAppUrl('api/login')==='./api/login'&&new URL(browser.playgroundAppUrl('api/login'),page).href===origin+prefix+'api/login');
  for (const badHash of ["'unsafe-inline'",'sha256-not-a-hash',"sha256-'+anything"]) assert.throws(()=>contentSecurityPolicy({trusted_proxy_origins:[origin],trusted_proxy_script_hashes:[badHash]}));
  check('Malformed fingerprints and CSP directive injection rejected',true);
  check('Default CSP remains strict when no proxy fingerprints configured',contentSecurityPolicy({}).includes("script-src 'self';"));
  const token=crypto.randomBytes(24).toString('hex'), password=crypto.randomBytes(24).toString('hex');
  const api=http.createServer((req,res)=>{
    if(req.headers.authorization!=='Bearer '+token) {res.writeHead(401);res.end();return;}
    if(req.url.startsWith('/download')) {res.writeHead(200,{'Content-Type':'text/csv'});res.end('action_id,T_set\nsimulated,24\n');return;}
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify(req.url==='/status'?{points:[],simulation_mode:'simulated'}:{ok:true}));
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
    child=spawn(process.execPath,[path.join(__dirname,'server.js')],{cwd:root,env:{...process.env,PLAYGROUND_CONFIG:path.relative(root,configFile),PLAYGROUND_API_TOKEN:token,PLAYGROUND_WEB_PASSWORD:password,PLAYGROUND_USER_STORE:path.relative(root,path.join(folder,'users.json'))},windowsHide:true,stdio:'pipe'});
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
    check('Assets are relative and login waits for JavaScript',/href="\.\/style\.css(?:\?[^"\s]+)?"/.test(html)&&html.includes('src="./urls.js?v=')&&html.includes('src="./app.js?v=')&&html.includes('id="loginSubmit" disabled'));
    check('CSP still restricts scripts',landing.headers.get('content-security-policy').includes("script-src 'self'")&&!landing.headers.get('content-security-policy').includes('unsafe-inline'));
    check('Only exact configured gateway fingerprints permitted',cfg.web.trusted_proxy_script_hashes.every(hash=>landing.headers.get('content-security-policy').includes(`'${hash}'`))&&!landing.headers.get('content-security-policy').includes('unsafe-eval'));
    const loginPath=new URL(appUrl('api/login',page)).pathname;
    check('Untrusted Origin rejected',(await request(loginPath,{data:{username:'admin',password},requestOrigin:'https://example.invalid'})).status===403);
    check('Lookalike VPN Origin rejected',(await request(loginPath,{data:{username:'admin',password},requestOrigin:origin+'.example.invalid'})).status===403);
    check('Wrong password still rejected',(await request(loginPath,{data:{username:'admin',password:'incorrect'}})).status===401);
    const login=await request(loginPath,{data:{username:'admin',password}});const auth=await login.json();
    check('Configured school proxy can log in',login.status===200&&auth.csrf&&auth.role==='admin');
    check('HttpOnly and SameSite cookie retained',login.headers.get('set-cookie').includes('HttpOnly')&&login.headers.get('set-cookie').includes('SameSite=Strict'));
    check('Session survives next proxied request',(await request(prefix+'api/session')).status===200);
    check('Anonymous data remains protected',(await request(prefix+'api/status',{sendCookie:false})).status===401);
    const status=await request(prefix+'api/status');
    check('Authenticated status forwarded without caching',status.status===200&&status.headers.get('cache-control')==='no-store');
    check('Missing CSRF remains rejected',(await request(prefix+'api/align',{data:{}})).status===403);
    check('Valid CSRF forwarded through proxy',(await request(prefix+'api/align',{data:{},csrf:auth.csrf})).status===200);
    check('CX manual route requires login',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'},sendCookie:false})).status===401);
    check('CX manual route requires CSRF',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'}})).status===403);
    check('CX manual command forwarded with authenticated CSRF',(await request(prefix+'api/ac/manual',{data:{command:'fan',value:'5'},csrf:auth.csrf})).status===200);
    const downloadUrl=new URL(appUrl('api/download?file=actions.csv',page));
    const download=await request(downloadUrl.pathname+downloadUrl.search);
    check('CSV download retains VPN prefix',download.status===200&&(await download.text()).startsWith('action_id,'));
    check('Logout invalidates session',(await request(prefix+'api/logout',{data:{},csrf:auth.csrf})).status===200&&(await request(prefix+'api/session')).status===401);
    // Direct LAN browsing must continue working without a gateway Origin.
    const direct=await fetch(`http://127.0.0.1:${port}/api/login`,{method:'POST',headers:{'Content-Type':'application/json',Origin:`http://127.0.0.1:${port}`},body:JSON.stringify({username:'admin',password})});
    check('Direct login still works',direct.status===200);
    for(const seed of seeds){
      const member=await request(loginPath,{data:{username:seed.username,password:seed.initials+seed.initials}});const info=await member.json();
      assert.equal(member.status,200);assert.equal(info.username,seed.username);assert.equal(info.role,'operator');
      assert.deepEqual(info.permissions,{control:true,deploy:true,manage_users:false});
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
    check('Stored admin password survives a different startup environment',(await request(loginPath,{data:{username:'admin',password}})).status===200);
    check('Audit records individual actors',fs.readFileSync(path.join(folder,'auth_events.jsonl'),'utf8').includes('YANG Yu'));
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
