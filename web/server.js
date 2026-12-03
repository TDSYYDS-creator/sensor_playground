// Node owns browser accounts; Python exclusively owns device communication.
'use strict';
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {promisify}=require('node:util');
const gzip=promisify(require('node:zlib').gzip);
const {contentSecurityPolicy}=require('./security');
const {UserStore,AuthLimiter,AuthError,publicUser}=require('./auth');
const root=path.resolve(__dirname,'..');
const cfg=JSON.parse(fs.readFileSync(path.resolve(root,process.env.PLAYGROUND_CONFIG||'configs/settings.json'),'utf8'));
const apiToken=process.env.PLAYGROUND_API_TOKEN;
if(!apiToken)throw new Error('Start with launch.py to supply the private API credential');
const userFile=path.resolve(root,process.env.PLAYGROUND_USER_STORE||cfg.web.user_store||'data/auth/users.json');
const userRelative=path.relative(root,userFile);
if(userRelative.startsWith('..')||path.isAbsolute(userRelative))throw new Error('User database must remain inside project');
const users=new UserStore(userFile),limiter=new AuthLimiter(),sessions=new Map();
const assets={'/':['index.html','text/html; charset=utf-8'],'/bootstrap.js':['bootstrap.js','application/javascript; charset=utf-8'],'/app.js':['app.js','application/javascript; charset=utf-8'],'/urls.js':['urls.js','application/javascript; charset=utf-8'],'/style.css':['style.css','text/css; charset=utf-8']};
Object.assign(assets, {'/digital-twin.css':['digital-twin.css','text/css; charset=utf-8'],'/digital-twin.bundle.js':['digital-twin.bundle.js','application/javascript; charset=utf-8'],'/models/data_center_lab.glb':['models/data_center_lab.glb','model/gltf-binary'],'/vendor/echarts.min.js':['vendor/echarts.min.js','application/javascript; charset=utf-8']});
const cacheableAssets=new Set(['digital-twin.bundle.js','models/data_center_lab.glb','vendor/echarts.min.js']);
const assetCache=new Map();
const trustedProxyOrigins=new Set(cfg.web.trusted_proxy_origins||[]);
for(const origin of trustedProxyOrigins){const parsed=new URL(origin);if(parsed.protocol!=='https:'||parsed.origin!==origin)throw new Error('Trusted proxy origins require an exact HTTPS origin');}
const getRoutes=new Set(['/status','/server-history','/policies','/policies/source','/runs','/history','/download','/catalog','/series']);
const postRoutes=new Set(['/ac/manual','/manual','/control','/intervals','/policies/save','/policies/deploy','/policies/deactivate','/align','/disturbances']);
const csp=contentSecurityPolicy(cfg.web);
function equal(a,b){const x=Buffer.from(a||''),y=Buffer.from(b||'');return x.length===y.length&&crypto.timingSafeEqual(x,y);}
function reply(res,status,body,type='application/json',extra={}){res.writeHead(status,{'X-Playground-Instance':process.env.PLAYGROUND_INSTANCE_ID||'','Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':csp,...extra});res.end(Buffer.isBuffer(body)||typeof body==='string'?body:JSON.stringify(body));}
function acceptsGzip(header=''){
  const encodings=new Map(header.toLowerCase().split(',').map(value=>{
    const [name,quality='q=1']=value.trim().split(/\s*;\s*/);
    return [name,Number(quality.slice(2))];
  }));
  return (encodings.get('gzip')??encodings.get('*')??0)>0;
}
async function serveCachedAsset(req,res,file,type){
  const stat=fs.statSync(file,{bigint:true});
  const version=`${stat.ino}:${stat.size}:${stat.mtimeNs}:${stat.ctimeNs}`;
  let asset=assetCache.get(file);
  if(asset?.version!==version){
    const content=fs.readFileSync(file);
    const hash=crypto.createHash('sha256').update(content).digest('hex');
    // Both encodings have the same decoded content and share a weak validator.
    asset={version,content,tag:`"${hash}"`};
    assetCache.set(file,asset);
  }
  const headers={'Cache-Control':'private, no-cache',Vary:'Accept-Encoding',ETag:`W/${asset.tag}`};
  const validators=(req.headers['if-none-match']||'').split(',').map(tag=>tag.trim().replace(/^W\//,''));
  if(validators.includes('*')||validators.includes(asset.tag))return reply(res,304,'',type,headers);

  let content=asset.content;
  if(acceptsGzip(req.headers['accept-encoding'])){
    asset.compressed??=gzip(content).catch(error=>{
      asset.compressed=undefined;
      throw error;
    });
    content=await asset.compressed;
    headers['Content-Encoding']='gzip';
  }
  headers['Content-Length']=content.length;
  return reply(res,200,content,type,headers);
}
async function body(req){let size=0,parts=[];for await(const part of req){size+=part.length;if(size>100000)throw new AuthError('请求内容过大');parts.push(part);}let data;try{data=JSON.parse(Buffer.concat(parts).toString('utf8')||'{}');}catch{throw new AuthError('请求必须是有效JSON');}if(!data||typeof data!=='object'||Array.isArray(data))throw new AuthError('请求必须是JSON对象');return data;}
async function forward(route,method='GET',data,actor){return fetch(`http://${cfg.api.host}:${cfg.api.port}${route}`,{method,headers:{Authorization:`Bearer ${apiToken}`,'Content-Type':'application/json',...(actor?{'X-Playground-Actor':encodeURIComponent(actor.username),'X-Playground-Role':actor.role}:{})},body:data===undefined?undefined:JSON.stringify(data),signal:AbortSignal.timeout(15000)});}
async function audit(event,actor,target=''){
  await users.audit(event,actor,target);
  // Account management remains available if the collector is temporarily offline.
  forward('/audit','POST',{operation:event,actor,target}).catch(()=>{});
}
function invalidate(username){for(const [id,session] of sessions)if(session.username===username)sessions.delete(id);}
function cookie(value,maxAge=28800){return `playground_session=${value}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${maxAge}`;}
function authResponse(user,csrf){return {...publicUser(user),csrf};}
const server=http.createServer(async(req,res)=>{
  try{
    const url=new URL(req.url,'http://localhost'),host=req.headers.host||'';
    const hostname=host.startsWith('[')?host.slice(1,host.indexOf(']')):host.split(':')[0];
    if(cfg.web.host==='127.0.0.1'&&!['127.0.0.1','localhost','::1'].includes(hostname))return reply(res,403,{error:'Invalid host'});
    if(req.method==='GET'&&assets[url.pathname]){
      const [name,type]=assets[url.pathname];
      const file=path.join(__dirname,'public',name);
      if(cacheableAssets.has(name))return await serveCachedAsset(req,res,file,type);
      return reply(res,200,fs.readFileSync(file),type);
    }
    if(req.method==='POST'&&req.headers.origin&&req.headers.origin!==`http://${host}`&&req.headers.origin!==`https://${host}`&&!trustedProxyOrigins.has(req.headers.origin))return reply(res,403,{error:'Origin rejected'});
    const id=(req.headers.cookie||'').split(';').map(s=>s.trim()).find(s=>s.startsWith('playground_session='))?.split('=')[1];
    const candidate=sessions.get(id);
    const activeUser=candidate&&candidate.expires>Date.now()?users.sessionUser(candidate):null;
    const session=activeUser?candidate:null;
    if(!session&&id)sessions.delete(id);
    if(req.method==='POST'&&(url.pathname==='/api/login'||url.pathname==='/api/change-password')){
      const input=await body(req),ip=req.socket.remoteAddress;
      if(!limiter.allowed(ip,input.username))return reply(res,429,{error:'尝试失败次数过多，请5分钟后重试'});
      if(url.pathname==='/api/login'){
        const user=await users.authenticate(input.username,input.password);
        if(!user){limiter.fail(ip,input.username);await audit('login_failed',String(input.username||'').slice(0,100));return reply(res,401,{error:'用户名或密码错误'});}
        limiter.success(ip,user.username);
        const nextId=crypto.randomBytes(32).toString('hex'),csrf=crypto.randomBytes(24).toString('hex');
        if(id)sessions.delete(id);
        sessions.set(nextId,{csrf,username:user.username,credential_version:user.credential_version,expires:Date.now()+8*3600*1000});
        await audit('login',user.username);
        return reply(res,200,authResponse(user,csrf),'application/json',{'Set-Cookie':cookie(nextId)});
      }
      if(session&&!equal(req.headers['x-csrf-token'],session.csrf))return reply(res,403,{error:'Invalid CSRF token'});
      try{
        const user=await users.changePassword(input.username,input.current_password,input.new_password,input.confirm_password);
        limiter.success(ip,user.username);invalidate(user.username);
        await audit('password_changed',user.username,user.username);
        return reply(res,200,{ok:true,username:user.username,message:'密码已更新，请使用新密码登录'},'application/json',{'Set-Cookie':cookie('',0)});
      }catch(error){if(error.status===401)limiter.fail(ip,input.username);throw error;}
    }
    if(!session)return reply(res,401,{error:'请先登录'});
    if(req.method==='POST'&&!equal(req.headers['x-csrf-token'],session.csrf))return reply(res,403,{error:'Invalid CSRF token'});
    if(url.pathname==='/api/session'&&req.method==='GET')return reply(res,200,authResponse(activeUser,session.csrf));
    if(url.pathname==='/api/logout'&&req.method==='POST'){sessions.delete(id);await audit('logout',activeUser.username);return reply(res,200,{ok:true},'application/json',{'Set-Cookie':cookie('',0)});}
    if(url.pathname==='/api/users'&&req.method==='GET'){
      if(activeUser.role!=='admin')return reply(res,403,{error:'仅管理员可以查看账号管理'});
      return reply(res,200,{users:users.list()});
    }
    if(url.pathname==='/api/users/reset-password'&&req.method==='POST'){
      if(activeUser.role!=='admin')return reply(res,403,{error:'仅管理员可以重置密码'});
      const input=await body(req);
      const ip=req.socket.remoteAddress;
      if(!limiter.allowed(ip,activeUser.username))return reply(res,429,{error:'尝试失败次数过多，请5分钟后重试'});
      if(!await users.authenticate(activeUser.username,input.admin_password)){limiter.fail(ip,activeUser.username);return reply(res,401,{error:'管理员当前密码错误'});}
      limiter.success(ip,activeUser.username);
      const result=await users.resetMember(input.username);invalidate(result.user.username);
      await audit('password_reset',activeUser.username,result.user.username);
      return reply(res,200,result);
    }
    const route=url.pathname.replace(/^\/api/,'');
    if(!(req.method==='GET'&&getRoutes.has(route))&&!(req.method==='POST'&&postRoutes.has(route)&&['admin','operator'].includes(activeUser.role)))return reply(res,404,{error:'Unknown or unauthorized operation'});
    const data=req.method==='POST'?await body(req):undefined;
    if(data)await audit(`operation:${route}`,activeUser.username);
    const upstream=await forward(route+url.search,req.method,data,activeUser);
    const bytes=Buffer.from(await upstream.arrayBuffer());
    return reply(res,upstream.status,bytes,upstream.headers.get('Content-Type')||'application/json',route==='/download'?{'Content-Disposition':`attachment; filename="${url.searchParams.get('file')?.replace(/[^a-z_.]/g,'')||'data.csv'}"`}:{});
  }catch(error){
    if(error instanceof AuthError)return reply(res,error.status,{error:error.message});
    if(error.cause||error.message==='fetch failed')return reply(res,502,{error:'数据服务未连接，请重新启动平台，并保持启动窗口打开。'});
    console.error('Dashboard request failed:',error.message);
    return reply(res,500,{error:'操作未完成，请检查服务日志'});
  }
});
server.requestTimeout=20000;
async function main(){
  const seeds=JSON.parse(fs.readFileSync(path.join(__dirname,'users_seed.json'),'utf8'));
  const created=await users.initialize(seeds,process.env.PLAYGROUND_WEB_PASSWORD);
  if(created.length)console.log(`Initialized ${created.length} accounts; existing passwords retained.`);
  server.listen(cfg.web.port,cfg.web.host,()=>console.log(`Dashboard: http://${cfg.web.host}:${cfg.web.port}`));
}
process.on('SIGTERM',()=>server.close(()=>process.exit(0)));
main().catch(error=>{console.error('Account startup failed:',error.message);process.exitCode=1;});
