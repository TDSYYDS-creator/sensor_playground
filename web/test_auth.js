'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const {UserStore,AuthLimiter}=require('./auth');
const seeds=require('./users_seed.json');
const root=path.resolve(__dirname,'..','runtime');
const adminPassword='admin';

async function fixture(work){
  await fs.mkdir(root,{recursive:true});
  const folder=await fs.mkdtemp(path.join(root,'auth-unit-'));
  const file=path.join(folder,'users.json');
  try{const users=new UserStore(file);await users.initialize(seeds);await work(users,file,folder);}
  finally{for(const name of await fs.readdir(folder))await fs.unlink(path.join(folder,name));await fs.rmdir(folder);}
}

test('All 9 specified accounts initialized with exact passwords and full control/deployment access',async()=>fixture(async users=>{
  assert.equal(seeds.length,9);assert.equal(users.list().length,10);
  for(const seed of seeds){const user=await users.authenticate(seed.username,seed.initials+seed.initials);assert.equal(user.username,seed.username);const publicData=users.list().find(u=>u.username===seed.username);assert.deepEqual(publicData.permissions,{control:true,deploy:true,manage_users:false,download:true});assert.equal(publicData.initial_password,true);}
  assert.ok(await users.authenticate('  wu   YIHUI ','WYHWYH'));
  assert.equal(await users.authenticate('WU Yihui','wyhwyh'),null);
  assert.ok(await users.authenticate('ZHU Qi','ZQZQ'));
  assert.ok(await users.authenticate('YANG Yu','YYYY'));
}));

test('Store contains independently salted scrypt hashes, not plain passwords',async()=>fixture(async(users,file)=>{
  const db=JSON.parse(await fs.readFile(file,'utf8'));
  assert.equal(new Set(db.users.map(u=>u.password.salt)).size,10);
  for(const u of db.users){assert.equal(u.password.scheme,'scrypt');assert.equal(u.password.hash.length,128);assert.equal(typeof u.password,'object');}
  const text=JSON.stringify(db);for(const seed of seeds)assert.ok(!text.includes('"'+seed.initials+seed.initials+'"'));
  assert.ok(!JSON.stringify(users.list()).includes('salt'));
  assert.ok(!JSON.stringify(users.list()).includes('hash'));
}));

test('Optional change requires current password; later changes cannot use the initial password',async()=>fixture(async users=>{
  await assert.rejects(()=>users.changePassword('WU Yihui','wrong','Changed-123','Changed-123'),/当前密码/);
  await assert.rejects(()=>users.changePassword('WU Yihui','WYHWYH','Changed-123','Mismatch'),/不一致/);
  const user=await users.changePassword('WU Yihui','WYHWYH','Changed-123','Changed-123');
  assert.equal(await users.authenticate('WU Yihui','WYHWYH'),null);
  assert.ok(await users.authenticate('WU Yihui','Changed-123'));
  await assert.rejects(()=>users.changePassword('WU Yihui','WYHWYH','Changed-456','Changed-456'),/当前密码/);
  await users.changePassword('WU Yihui','Changed-123','Changed-456','Changed-456');
  assert.equal(user.initial_password,false);
}));

test('Restart migrates the old admin password once and retains member passwords',async()=>fixture(async(users,file)=>{
  await users.changePassword('WU Yihui','WYHWYH','Persistent-123','Persistent-123');
  assert.ok(await users.authenticate('admin',adminPassword));
  const previousAdmin=await users.replacePassword('admin','Legacy-admin-password');
  const restarted=new UserStore(file);
  assert.deepEqual(await restarted.initialize(seeds),[]);
  assert.ok(await restarted.authenticate('WU Yihui','Persistent-123'));
  assert.equal(await restarted.authenticate('WU Yihui','WYHWYH'),null);
  assert.ok(await restarted.authenticate('SUN Yuhan','SYHSYH'));
  const admin=await restarted.authenticate('admin',adminPassword);
  assert.equal(admin.credential_version,previousAdmin.credential_version+1);
  assert.equal(await restarted.authenticate('admin','Legacy-admin-password'),null);
  await assert.rejects(()=>restarted.changePassword('admin',adminPassword,'Other-password','Other-password'),{status:403});
  const migrated=await fs.readFile(file,'utf8');
  assert.deepEqual(await new UserStore(file).initialize(seeds),[]);
  assert.equal(await fs.readFile(file,'utf8'),migrated);
}));

test('Password changes and reset invalidate old credential versions',async()=>fixture(async users=>{
  const user=await users.authenticate('SUN Yuhan','SYHSYH');
  const session={username:user.username,credential_version:user.credential_version};
  assert.ok(users.sessionUser(session));
  await users.changePassword(user.username,'SYHSYH','Sun-current-123','Sun-current-123');
  assert.equal(users.sessionUser(session),null);
  const reset=await users.resetMember(user.username);
  assert.ok(await users.authenticate(user.username,reset.temporary_password));
  assert.equal(await users.authenticate(user.username,'Sun-current-123'),null);
  await assert.rejects(()=>users.resetMember('admin'),/管理员/);
  assert.ok(!JSON.stringify(users.list()).includes(reset.temporary_password));
}));

test('Concurrent old-password changes cannot overwrite each other',async()=>fixture(async users=>{
  const results=await Promise.allSettled([users.changePassword('LI Xinyue','LXYLXY','Concurrent-A','Concurrent-A'),users.changePassword('LI Xinyue','LXYLXY','Concurrent-B','Concurrent-B')]);
  assert.equal(results.filter(r=>r.status==='fulfilled').length,1);
  const accepted=await Promise.all(['Concurrent-A','Concurrent-B'].map(p=>users.authenticate('LI Xinyue',p)));
  assert.equal(accepted.filter(Boolean).length,1);
}));

test('Corrupt database fails closed and is never replaced by seed passwords',async()=>fixture(async(users,file)=>{
  await fs.writeFile(file,'{corrupt');
  const restarted=new UserStore(file);
  await assert.rejects(()=>restarted.initialize(seeds));
  assert.equal(await fs.readFile(file,'utf8'),'{corrupt');
}));

test('Shared school proxy permits group successes; failures are limited per account',()=>{
  const limiter=new AuthLimiter(),ip='school-vpn-gateway';
  for(let i=0;i<50;i++){assert.ok(limiter.allowed(ip,'WU Yihui'));limiter.success(ip,'WU Yihui');}
  for(let i=0;i<8;i++)limiter.fail(ip,'WU Yihui');
  assert.equal(limiter.allowed(ip,'WU Yihui'),false);
  assert.equal(limiter.allowed(ip,'SUN Yuhan'),true);
});

test('Authentication audit records actors without password material',async()=>fixture(async(users,file,folder)=>{
  await users.audit('password_changed','WU Yihui','WU Yihui');
  const text=await fs.readFile(path.join(folder,'auth_events.jsonl'),'utf8');
  const event=JSON.parse(text.trim().split('\n').at(-1));
  const {timestamp,...details}=event;
  assert.ok(Date.parse(timestamp));
  assert.deepEqual(details,{event:'password_changed',actor:'WU Yihui',target:'WU Yihui'});
}));
