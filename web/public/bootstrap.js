// ES5-compatible diagnostics, loaded before the application. No inline code or eval required.
(function () {
  function show(message) {
    var status = document.getElementById('loginScriptStatus');
    if (status && !status.hidden) {
      status.textContent = '页面初始化未完成（尚未登录）：' + message;
    }
  }
  window.addEventListener('error', function (event) {
    if (event.message) show(event.message);
    else if (event.target && event.target.tagName === 'SCRIPT') show('必要脚本加载失败，请强制刷新后重试。');
  }, true);
  window.addEventListener('securitypolicyviolation', function (event) {
    if (event.effectiveDirective && event.effectiveDirective.indexOf('script-src') === 0) {
      show('代理脚本被安全策略拦截，请提供最新控制台报错以核对脚本指纹。');
    }
  });
})();
