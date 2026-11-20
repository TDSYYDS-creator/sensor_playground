'use strict';

// Only exact SHA-256 fingerprints from explicitly configured trusted gateways are allowed.
// Never allow arbitrary inline/eval code or learn new fingerprints from browser reports.
function contentSecurityPolicy(web) {
  const hashes = web.trusted_proxy_script_hashes || [];
  if (!Array.isArray(hashes)) throw new Error('Proxy script hashes must be an array');
  if (hashes.length && !(web.trusted_proxy_origins || []).length) throw new Error('Proxy script hashes require configured trusted origins');
  for (const hash of hashes) {
    if (typeof hash !== 'string' || !/^sha256-[A-Za-z0-9+/]{43}=$/.test(hash) || Buffer.from(hash.slice(7),'base64').length !== 32) {
      throw new Error('Invalid proxy script SHA-256 fingerprint');
    }
  }
  const scripts = ["'self'", ...new Set(hashes.map(hash => `'${hash}'`))].join(' ');
  return `default-src 'self'; script-src ${scripts}; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; form-action 'self'`;
}
module.exports = {contentSecurityPolicy};
