// Classic script intentionally permits the legacy octal literals inserted by Sangfor WebVPN.
// Keep server-side code strict; do not convert this browser file to a module without gateway testing.

// Keep assets and API calls under the current application's path, including WebVPN prefixes.
(function (root) {
  function appUrl(route, pageUrl) {
    if (typeof route !== 'string' || !/^api(?:\/|\?)/.test(route)) {
      throw new Error('Invalid application route');
    }
    return new URL(route, new URL('./', pageUrl)).href;
  }
  if (typeof module === 'object' && module.exports) module.exports = {appUrl};
  else root.playgroundAppUrl = function (route) {
    // Relative references avoid the gateway's virtualized window.location object entirely.
    if (typeof route !== 'string' || !/^api(?:\/|\?)/.test(route)) throw new Error('Invalid application route');
    return './' + route;
  };
})(typeof window === 'undefined' ? globalThis : window);
