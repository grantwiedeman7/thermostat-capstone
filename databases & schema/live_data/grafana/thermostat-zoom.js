/* Grafana 13.2.1: expose native shared-time-range shortcuts on graph headers. */
(() => {
  'use strict';
  const titles = new Set([
    'Room temperature and setpoints', 'Distance from active setpoint',
    'Heating, cooling, and fan activity by hour',
    'Selected room versus KCOU outdoor temperature',
  ]);
  function zoom(inward) {
    if (!inward) {
      document.querySelector('[data-testid="data-testid explore-toolbar-timepicker-zoom-out-button"]')?.click();
      return;
    }
    // KeybindingSrv binds keydown sequences t = (half) and t - (double).
    // Dispatch on body so an input or button focus cannot swallow the shortcut.
    for (const [key, code, keyCode] of [
      ['t', 'KeyT', 84], inward ? ['=', 'Equal', 187] : ['-', 'Minus', 189],
    ]) {
      for (const type of ['keydown', 'keyup']) {
        document.body.dispatchEvent(new KeyboardEvent(type, {
          key, code, keyCode, which: keyCode, bubbles: true, cancelable: true,
        }));
      }
    }
  }
  function attach() {
    if (!/^\/d\/unit-detail(?:\/|$)/.test(location.pathname)) return;
    document.querySelectorAll('[data-testid="data-testid header-container"]').forEach(header => {
      const section = header.closest('section');
      const heading = header.querySelector('h2');
      if (!heading || header.querySelector('[data-thermostat-zoom]')) return;
      if (!titles.has(heading.textContent.trim()) && !section?.querySelector('.uplot')) return;
      const group = document.createElement('div');
      group.dataset.thermostatZoom = 'true';
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', 'Zoom dashboard time range');
      group.style.cssText = 'display:flex;gap:4px;align-items:center;margin-left:8px;margin-right:8px;flex-shrink:0;';
      for (const [symbol, inward, label] of [
        ['+', true, 'Zoom in: halve dashboard time range'],
        ['\u2212', false, 'Zoom out: double dashboard time range'],
      ]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = symbol;
        button.title = label + ' (all graphs)';
        button.setAttribute('aria-label', label);
        button.style.cssText = 'width:28px;height:26px;border:1px solid #72767d;border-radius:4px;background:transparent;color:inherit;font-size:20px;line-height:20px;cursor:pointer;';
        button.addEventListener('pointerdown', event => event.stopPropagation());
        button.addEventListener('click', event => {
          event.stopPropagation();
          zoom(inward);
        });
        group.appendChild(button);
      }
      header.appendChild(group);
    });
  }
  let scheduled = false;
  const observer = new MutationObserver(() => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; attach(); });
  });
  observer.observe(document.body, { childList: true, subtree: true });
  attach();
})();
