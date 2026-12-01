/* Open the provisioned dashboard itself when Grafana displays its file-based home. */
(() => {
  'use strict';
  let redirecting = false;
  function openDashboard() {
    if (redirecting || !/^\/d\/default-home-dashboard(?:\/|$)/.test(location.pathname)) return;
    redirecting = true;
    const target = new URL(location.href);
    target.pathname = '/d/unit-detail/thermostat-data';
    location.replace(target.href);
  }
  new MutationObserver(openDashboard).observe(document.documentElement, { childList: true, subtree: true });
  window.addEventListener('popstate', openDashboard);
  openDashboard();
})();