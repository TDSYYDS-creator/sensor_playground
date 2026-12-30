'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const {promisify} = require('node:util');
const {permissionsFor} = require('./permissions');
const scrypt = promisify(crypto.scrypt);
const OPTIONS = {N:16384,r:8,p:1,maxmem:64*1024*1024};
const ADMIN_PASSWORD = 'admin';

class AuthError extends Error {
  constructor(message,status=400) {super(message);this.status=status;}
}
function normalizeUsername(value) {
  if(typeof value!=='string'||value.length>100)return '';
  return value.trim().replace(/\s+/g,' ').toLowerCase();
}
function validPassword(value) {
  return typeof value==='string'&&value.length>=4&&value.length<=128&&value.trim().length>0&&!value.includes('\0');
}
async function hashPassword(value) {
  const salt=crypto.randomBytes(16).toString('hex');
  const derived=await scrypt(value,salt,64,OPTIONS);
  return {scheme:'scrypt',N:OPTIONS.N,r:OPTIONS.r,p:OPTIONS.p,salt,hash:derived.toString('hex')};
}
async function verifyPassword(value,stored) {
  if(typeof value!=='string'||value.length>128)return false;
  const derived=await scrypt(value,stored.salt,64,OPTIONS);
  return crypto.timingSafeEqual(derived,Buffer.from(stored.hash,'hex'));
}
function validateRecord(record) {
  const p=record.password;
  if(!normalizeUsername(record.username)||!['admin','operator'].includes(record.role)||!Number.isSafeInteger(record.credential_version)||record.credential_version<1||!p||p.scheme!=='scrypt'||p.N!==OPTIONS.N||p.r!==8||p.p!==1||!/[a-f0-9]{32}/.test(p.salt)||p.salt.length!==32||!/[a-f0-9]{128}/.test(p.hash)||p.hash.length!==128)throw new Error('Invalid user database; existing passwords were not overwritten');
}
function publicUser(record) {
  return {username:record.username,role:record.role,initial_password:record.initial_password,password_changed_at:record.updated_at,permissions:permissionsFor(record.role)};
}

class UserStore {
  constructor(filename) {
    this.filename=filename;
    this.auditFile=path.join(path.dirname(filename),'auth_events.jsonl');
    this.users=new Map();this.queue=Promise.resolve();this.auditQueue=Promise.resolve();
  }
  async initialize(seeds) {
    let records=[];
    try {
      const database=JSON.parse(await fs.readFile(this.filename,'utf8'));
      if(database.schema_version!==1||!Array.isArray(database.users))throw new Error('Unsupported user database');
      records=database.users;
    } catch(error) {if(error.code!=='ENOENT')throw error;}
    for(const record of records) {
      validateRecord(record);
      const key=normalizeUsername(record.username);
      if(this.users.has(key))throw new Error('Duplicate user database entry');
      this.users.set(key,record);
    }
    const created=[];
    async function create(store,username,password,role) {
      if(store.users.has(normalizeUsername(username)))return;
      const now=new Date().toISOString();
      store.users.set(normalizeUsername(username),{username,role,password:await hashPassword(password),credential_version:1,created_at:now,updated_at:now,initial_password:true});
      created.push(username);
    }
    await create(this,'admin',ADMIN_PASSWORD,'admin');
    const admin=this.users.get('admin');
    if(admin.role!=='admin')throw new Error('Admin account role is invalid');
    for(const seed of seeds) {
      if(!normalizeUsername(seed.username)||normalizeUsername(seed.username)==='admin'||!/^[A-Z]{2,4}$/.test(seed.initials))throw new Error('Invalid member seed');
      await create(this,seed.username,seed.initials+seed.initials,'operator');
    }
    this.dummy=await hashPassword(crypto.randomBytes(24).toString('hex'));
    if(!created.includes('admin')&&!(await verifyPassword(ADMIN_PASSWORD,admin.password))){
      await this.replacePassword('admin',ADMIN_PASSWORD,admin.credential_version);
      await this.audit('password_reset','system','admin');
    } else if(created.length){
      await this.persist(this.users);
    }
    if(created.length)await this.audit('accounts_initialized','system','',{created});
    return created;
  }
  async persist(users) {
    await fs.mkdir(path.dirname(this.filename),{recursive:true});
    const temp=this.filename+'.tmp-'+crypto.randomBytes(8).toString('hex');
    try {
      await fs.writeFile(temp,JSON.stringify({schema_version:1,users:[...users.values()]},null,2),{flag:'wx',mode:0o600});
      await fs.rename(temp,this.filename);
    } finally {await fs.unlink(temp).catch(error=>{if(error.code!=='ENOENT')throw error;});}
  }
  async authenticate(username,password) {
    const record=this.users.get(normalizeUsername(username));
    const matched=await verifyPassword(password,record?record.password:this.dummy);
    if(!record||!matched)return null;
    // A password may have changed while scrypt was running.
    if(this.users.get(normalizeUsername(username)).credential_version!==record.credential_version)return null;
    return record;
  }
  sessionUser(session) {
    const user=session&&this.users.get(normalizeUsername(session.username));
    return user&&user.credential_version===session.credential_version?user:null;
  }
  list() {return [...this.users.values()].map(publicUser);}
  async replacePassword(username,password,expectedVersion) {
    const nextPassword=await hashPassword(password);
    const work=async()=>{
      const key=normalizeUsername(username),old=this.users.get(key);
      if(!old)throw new AuthError('账号不存在',404);
      if(expectedVersion!==undefined&&old.credential_version!==expectedVersion)throw new AuthError('密码已更新，请使用当前密码重试',409);
      const next={...old,password:nextPassword,credential_version:old.credential_version+1,updated_at:new Date().toISOString(),initial_password:false};
      const users=new Map(this.users);users.set(key,next);
      await this.persist(users);this.users=users;
      return next;
    };
    const result=this.queue.then(work,work);this.queue=result.catch(()=>{});return result;
  }
  async changePassword(username,currentPassword,newPassword,confirmPassword) {
    if(!validPassword(newPassword))throw new AuthError('新密码须为4～128个字符，不能全为空格');
    if(newPassword!==confirmPassword)throw new AuthError('两次输入的新密码不一致');
    const record=await this.authenticate(username,currentPassword);
    if(!record)throw new AuthError('用户名或当前密码错误',401);
    if(record.role==='admin')throw new AuthError('管理员密码固定，无法通过网页修改',403);
    if(currentPassword===newPassword)throw new AuthError('新密码应与当前密码不同');
    return this.replacePassword(record.username,newPassword,record.credential_version);
  }
  async resetMember(username) {
    const record=this.users.get(normalizeUsername(username));
    if(!record)throw new AuthError('账号不存在',404);
    if(record.role==='admin')throw new AuthError('管理员密码固定，无法重置');
    const password=crypto.randomBytes(12).toString('base64url');
    const updated=await this.replacePassword(record.username,password);
    return {user:publicUser(updated),temporary_password:password};
  }
  async audit(event,actor,target='',details={}) {
    const row={timestamp:new Date().toISOString(),event,actor,target,...details};
    const work=async()=>{
      await fs.mkdir(path.dirname(this.auditFile),{recursive:true});
      await fs.appendFile(this.auditFile,JSON.stringify(row)+'\n',{mode:0o600});
    };
    const result=this.auditQueue.then(work,work);this.auditQueue=result.catch(()=>{});return result;
  }
}

// Successful group logins do not consume a shared school VPN gateway's failure quota.
class AuthLimiter {
  constructor(){this.failures=new Map();}
  key(ip,username){return ip+'\0'+normalizeUsername(username);}
  entry(key){const old=this.failures.get(key);if(old&&Date.now()-old.started<300000)return old;this.failures.delete(key);return {count:0,started:Date.now()};}
  allowed(ip,username){return this.entry(this.key(ip,username)).count<8&&this.entry(ip).count<120;}
  fail(ip,username){for(const key of [this.key(ip,username),ip]){const item=this.entry(key);item.count++;this.failures.set(key,item);}}
  success(ip,username){this.failures.delete(this.key(ip,username));}
}
module.exports={UserStore,AuthLimiter,AuthError,normalizeUsername,publicUser};
