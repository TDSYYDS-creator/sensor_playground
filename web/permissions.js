'use strict';

// Single source of truth for browser capabilities and API authorization.
const ROLE_PERMISSIONS = Object.freeze({
  admin: Object.freeze({control:true,deploy:true,manage_users:true,download:true}),
  operator: Object.freeze({control:true,deploy:true,manage_users:false,download:true}),
  guest: Object.freeze({control:false,deploy:false,manage_users:false,download:false})
});

const GUEST_PRINCIPAL = Object.freeze({kind:'guest',username:'guest',role:'guest'});

// A null permission permits any authenticated role to read the endpoint.
const ROUTE_PERMISSIONS = Object.freeze({
  'GET /status':null,
  'GET /catalog':null,
  'GET /series':null,
  'GET /server-history':null,
  'GET /history':null,
  'GET /runs':null,
  'GET /policies':null,
  'GET /download':'download',
  'GET /export':'download',
  'GET /export/meta':'download',
  'GET /policies/source':'deploy',
  'POST /ac/manual':'control',
  'POST /manual':'control',
  'POST /control':'control',
  'POST /intervals':'control',
  'POST /policies/save':'deploy',
  'POST /policies/deploy':'deploy',
  'POST /policies/deactivate':'control',
  'POST /align':'control',
  'POST /disturbances':'control'
});

const DENIED_MESSAGES = Object.freeze({
  control:'访客仅可查看数据，不能操作空调或修改控制设置',
  deploy:'访客仅可查看数据，不能保存、部署或读取控制策略',
  download:'访客仅可查看数据，不能导出或下载数据',
  manage_users:'仅管理员可以管理账号'
});

function isRole(role) {
  return typeof role==='string'&&Object.hasOwn(ROLE_PERMISSIONS,role);
}
function permissionsFor(role) {
  if(!isRole(role))throw new Error('Unknown role');
  return {...ROLE_PERMISSIONS[role]};
}
function can(role,permission) {
  return isRole(role)&&Object.hasOwn(ROLE_PERMISSIONS[role],permission)&&ROLE_PERMISSIONS[role][permission]===true;
}
function authorizeRoute(method,route,role) {
  const key=`${method} ${route}`;
  if(!Object.hasOwn(ROUTE_PERMISSIONS,key))return {known:false,allowed:false,permission:null,message:'Unknown or unauthorized operation'};
  const permission=ROUTE_PERMISSIONS[key];
  if(!isRole(role))return {known:true,allowed:false,permission,message:'Unknown or unauthorized operation'};
  if(permission===null||can(role,permission))return {known:true,allowed:true,permission};
  return {known:true,allowed:false,permission,message:DENIED_MESSAGES[permission]||'当前账号无权执行此操作'};
}

module.exports={ROLE_PERMISSIONS,ROUTE_PERMISSIONS,GUEST_PRINCIPAL,permissionsFor,can,authorizeRoute};
