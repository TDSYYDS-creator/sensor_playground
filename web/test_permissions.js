'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {ROLE_PERMISSIONS,ROUTE_PERMISSIONS,GUEST_PRINCIPAL,permissionsFor,can,authorizeRoute}=require('./permissions');

const readRoutes=['/status','/catalog','/series','/server-history','/history','/runs','/policies'];
const controlRoutes=['/ac/manual','/manual','/control','/intervals','/policies/deactivate','/align','/disturbances'];
const deployRoutes=['/policies/save','/policies/deploy'];

test('Role capability matrix matches the documented permissions',()=>{
  assert.deepEqual(permissionsFor('admin'),{control:true,deploy:true,manage_users:true,download:true});
  assert.deepEqual(permissionsFor('operator'),{control:true,deploy:true,manage_users:false,download:true});
  assert.deepEqual(permissionsFor('guest'),{control:false,deploy:false,manage_users:false,download:false});
  assert.deepEqual(GUEST_PRINCIPAL,{kind:'guest',username:'guest',role:'guest'});
  assert.ok(Object.isFrozen(ROLE_PERMISSIONS)&&Object.isFrozen(ROLE_PERMISSIONS.guest));
  assert.throws(()=>permissionsFor('owner'),/Unknown role/);
  assert.equal(can('guest','control'),false);
  assert.equal(can('guest','deploy'),false);
  assert.equal(can('guest','download'),false);
  assert.equal(can('guest','manage_users'),false);
  assert.equal(can('guest','__proto__'),false);
  assert.equal(can('constructor','control'),false);
  assert.equal(can('operator','download'),true);
});

test('Guest can read viewed data, but never control, deploy, download, or read policy source',()=>{
  for(const route of readRoutes)assert.deepEqual(authorizeRoute('GET',route,'guest'),{known:true,allowed:true,permission:null});
  for(const route of controlRoutes)assert.deepEqual(authorizeRoute('POST',route,'guest'),{known:true,allowed:false,permission:'control',message:'访客仅可查看数据，不能操作空调或修改控制设置'});
  for(const route of deployRoutes)assert.deepEqual(authorizeRoute('POST',route,'guest'),{known:true,allowed:false,permission:'deploy',message:'访客仅可查看数据，不能保存、部署或读取控制策略'});
  assert.deepEqual(authorizeRoute('GET','/download','guest'),{known:true,allowed:false,permission:'download',message:'访客仅可查看数据，不能导出或下载数据'});
  assert.deepEqual(authorizeRoute('GET','/export','guest'),{known:true,allowed:false,permission:'download',message:'访客仅可查看数据，不能导出或下载数据'});
  assert.deepEqual(authorizeRoute('GET','/export/meta','guest'),{known:true,allowed:false,permission:'download',message:'访客仅可查看数据，不能导出或下载数据'});
  assert.deepEqual(authorizeRoute('GET','/policies/source','guest'),{known:true,allowed:false,permission:'deploy',message:'访客仅可查看数据，不能保存、部署或读取控制策略'});
  assert.equal(authorizeRoute('POST','/status','guest').known,false);
  assert.equal(authorizeRoute('GET','/manual','guest').known,false);
  assert.equal(authorizeRoute('POST','/unknown','guest').known,false);
});

test('Operators and administrators retain every control, deployment, and download route',()=>{
  for(const role of ['admin','operator']){
    assert.deepEqual(permissionsFor(role),{control:true,deploy:true,manage_users:role==='admin',download:true});
    for(const route of readRoutes)assert.equal(authorizeRoute('GET',route,role).allowed,true);
    for(const route of [...controlRoutes,...deployRoutes])assert.equal(authorizeRoute('POST',route,role).allowed,true);
    assert.equal(authorizeRoute('GET','/download',role).allowed,true);
    assert.equal(authorizeRoute('GET','/export',role).allowed,true);
    assert.equal(authorizeRoute('GET','/export/meta',role).allowed,true);
    assert.equal(authorizeRoute('GET','/policies/source',role).allowed,true);
    assert.equal(authorizeRoute('GET','/unknown',role).known,false);
    assert.equal(authorizeRoute('POST','/unknown',role).known,false);
  }
  assert.ok(Object.hasOwn(ROUTE_PERMISSIONS,'POST /manual'));
  assert.ok(Object.isFrozen(ROUTE_PERMISSIONS));
});
