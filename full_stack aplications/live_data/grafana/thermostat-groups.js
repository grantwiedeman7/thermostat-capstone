/* Named browser-local thermostat groups; hidden Grafana variable filters its query. */
(() => {
  'use strict';
  const storageKey = 'thermostat-data.groups.v1';
  const make = (tag, text) => { const e = document.createElement(tag); if (text) e.textContent = text; return e; };
  function read() {
    try {
      const value = JSON.parse(localStorage.getItem(storageKey) || '[]');
      return Array.isArray(value) ? value.filter(g => typeof g.id === 'string' && typeof g.name === 'string' && Array.isArray(g.members)) : [];
    } catch { return []; }
  }
  function write(groups) { localStorage.setItem(storageKey, JSON.stringify(groups)); }
  const activeId = () => new URLSearchParams(location.search).get('thermostat-group');
  function apply(group) {
    const url = new URL(location.href);
    url.searchParams.delete('var-group_ids');
    if (group) {
      url.searchParams.set('thermostat-group', group.id);
      group.members.forEach(id => url.searchParams.append('var-group_ids', id));
      url.searchParams.set('var-thermostat', '__group');
    } else {
      url.searchParams.delete('thermostat-group');
      url.searchParams.set('var-group_ids', '__all');
      url.searchParams.set('var-thermostat', '__group');
    }
    location.assign(url.href);
  }
  async function devices() {
    const response = await fetch('api/ds/query', {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ from: 'now-6h', to: 'now', queries: [{
        refId: 'A', datasource: { type: 'grafana-postgresql-datasource', uid: 'thermostat-live' },
        format: 'table', editorMode: 'code', rawQuery: true,
        rawSql: 'SELECT thermostat_id, name FROM thermostats ORDER BY name, thermostat_id;',
      }] }),
    });
    const payload = await response.json();
    if (!response.ok || payload.results?.A?.error) throw new Error(payload.results?.A?.error || 'Could not load thermostats.');
    return (payload.results?.A?.frames || []).flatMap(frame => {
      const fields = frame.schema.fields;
      const id = fields.findIndex(f => f.name === 'thermostat_id');
      const name = fields.findIndex(f => f.name === 'name');
      return (frame.data.values[id] || []).map((value, row) => ({ id: String(value), name: frame.data.values[name][row] }));
    });
  }
  async function editor(existing, status) {
    status.textContent = 'Loading thermostats...';
    try {
      const list = await devices();
      status.textContent = '';
      const dialog = make('dialog');
      dialog.style.cssText = 'width:520px;max-width:90vw;background:#ffffff;color:#202020;border:1px solid #c9c9c9;border-radius:8px;padding:24px;';
      dialog.setAttribute('aria-label', existing ? 'Edit thermostat group' : 'Create thermostat group');
      const form = make('form');
      form.appendChild(make('h2', existing ? 'Edit group' : 'Create group'));
      const nameLabel = make('label', 'Group name ');
      const name = make('input');
      name.required = true; name.maxLength = 80; name.value = existing?.name || '';
      name.style.cssText = 'display:block;width:100%;margin:8px 0 16px;padding:8px;';
      nameLabel.appendChild(name); form.appendChild(nameLabel);
      const search = make('input'); search.type = 'search'; search.placeholder = 'Find a thermostat';
      search.setAttribute('aria-label', 'Find a thermostat');
      search.style.cssText = 'width:100%;padding:8px;margin-bottom:10px;';
      form.appendChild(search);
      const choices = make('div'); choices.style.cssText = 'max-height:300px;overflow:auto;border:1px solid #dedede;padding:8px;';
      const selected = new Set(existing?.members || []);
      const rows = list.map(device => {
        const row = make('label'); row.style.cssText = 'display:block;padding:6px;cursor:pointer;';
        const box = make('input'); box.type = 'checkbox'; box.checked = selected.has(device.id); box.value = device.id;
        box.addEventListener('change', () => { box.checked ? selected.add(device.id) : selected.delete(device.id); count.textContent = selected.size + ' selected'; });
        row.append(box, document.createTextNode(' ' + device.name + ' (' + device.id + ')'));
        choices.appendChild(row); return row;
      });
      search.addEventListener('input', () => rows.forEach(row => { row.style.display = row.textContent.toLowerCase().includes(search.value.toLowerCase()) ? 'block' : 'none'; }));
      const count = make('p', selected.size + ' selected');
      const error = make('p'); error.setAttribute('role', 'alert');
      form.append(choices, count, error);
      const save = make('button', 'Save group'); save.type = 'submit';
      const cancel = make('button', 'Cancel'); cancel.type = 'button'; cancel.style.marginLeft = '12px';
      cancel.addEventListener('click', () => dialog.close());
      form.append(save, cancel);
      form.addEventListener('submit', event => {
        event.preventDefault();
        const label = name.value.trim();
        if (!label || !selected.size) { error.textContent = 'Enter a name and select at least one thermostat.'; return; }
        const groups = read();
        if (groups.some(g => g.id !== existing?.id && g.name.toLowerCase() === label.toLowerCase())) { error.textContent = 'A group with that name already exists.'; return; }
        const group = { id: existing?.id || crypto.randomUUID(), name: label, members: [...selected].filter(id => list.some(d => d.id === id)) };
        if (!group.members.length) { error.textContent = 'Select an available thermostat.'; return; }
        try { write([...groups.filter(g => g.id !== group.id), group]); dialog.close(); apply(group); }
        catch { error.textContent = 'Browser storage is unavailable. The group was not saved.'; }
      });
      dialog.appendChild(form); dialog.addEventListener('close', () => dialog.remove());
      document.body.appendChild(dialog); dialog.showModal(); name.focus();
    } catch (error) { status.textContent = error.message; }
  }
  function button(text, primary) {
    const b = make('button', text); b.type = 'button';
    b.style.cssText = 'height:32px;padding:0 14px;border-radius:6px;font-size:13px;font-weight:500;cursor:pointer;white-space:nowrap;' +
      (primary ? 'background:#e6b321;color:#202020;border:1px solid #e6b321;' : 'background:transparent;color:#202020;border:1px solid #c9c9c9;');
    b.addEventListener('mouseenter', () => { if (!b.disabled) b.style.filter = 'brightness(1.15)'; });
    b.addEventListener('mouseleave', () => { b.style.filter = ''; });
    return b;
  }

  /* ---------- Saved warnings (browser-local; passed to SQL via hidden custom_rules variable) ---------- */
  const rulesKey = 'thermostat-data.warnings.v1';
  const DEFAULT_RULES = [{ n: 'Cold and not heating', ro: 'below', rv: 65, oo: 'below', ov: 40, s: 'not_heating', min: 30 }];
  const MODE_TEXT = { '0': 'Off', '1': 'Heat', '2': 'Cool', '3': 'Auto', not_off: 'anything but Off' };
  const EXAMPLES = [
    ['Mode is Heat but state is Cooling', { n: 'Heat mode but cooling', m: '1', s: 'cooling', min: 5 }],
    ['Mode is Cool but state is Heating', { n: 'Cool mode but heating', m: '2', s: 'heating', min: 5 }],
    ['Heat mode but room keeps getting colder', { n: 'Heat mode, room falling', m: '1', tr: 'falling', min: 30 }],
    ['Cold room and not heating', { n: 'Cold and not heating', ro: 'below', rv: 65, oo: 'below', ov: 40, s: 'not_heating', min: 30 }],
    ['Thermostat turned off while cold outside', { n: 'Off in cold weather', m: '0', oo: 'below', ov: 35, min: 0 }],
    ['Too warm while cooling', { n: 'Warm while cooling', ro: 'above', rv: 76, s: 'cooling', min: 30 }],
  ];
  const STATE_TEXT = { heating: 'heating', cooling: 'cooling', idle: 'idle', not_heating: 'not heating', not_cooling: 'not cooling' };
  const DURATIONS = [[0, 'Latest reading'], [5, '5 minutes'], [15, '15 minutes'], [30, '30 minutes'], [60, '1 hour'], [120, '2 hours'], [240, '4 hours'], [480, '8 hours']];
  function durationText(m) { const d = DURATIONS.find(x => x[0] === m); return d && m ? d[1] : m + ' minutes'; }
  function readRules() {
    try {
      const raw = localStorage.getItem(rulesKey);
      if (raw === null) return DEFAULT_RULES.slice();
      const v = JSON.parse(raw);
      return Array.isArray(v) ? v.filter(r => r && typeof r.n === 'string') : DEFAULT_RULES.slice();
    } catch { return DEFAULT_RULES.slice(); }
  }
  function describe(r) {
    const parts = [];
    if (r.ro) parts.push('room is ' + r.ro + ' ' + r.rv + '\u00b0F');
    if (r.oo) parts.push('outside is ' + r.oo + ' ' + r.ov + '\u00b0F');
    if (r.m !== undefined && r.m !== '') parts.push('mode is ' + MODE_TEXT[r.m]);
    if (r.s) parts.push('state is ' + STATE_TEXT[r.s]);
    if (r.tr) parts.push('room temperature is ' + r.tr);
    if (!parts.length) return 'No conditions yet: choose at least one.';
    const m = r.min === undefined ? 30 : r.min;
    return 'Flag a unit when ' + parts.join(', and ') + (m === 0 ? ', based on the latest reading.' : ', for at least ' + durationText(m) + '.');
  }
  function applyRules(rules) {
    localStorage.setItem(rulesKey, JSON.stringify(rules));
    const url = new URL(location.href);
    url.searchParams.set('var-custom_rules', JSON.stringify(rules));
    location.assign(url.href);
  }
  function syncRulesToUrl() {
    // Make the dashboard use this browser's saved warnings. Guarded so it can never loop.
    const wanted = JSON.stringify(readRules());
    const url = new URL(location.href);
    const current = url.searchParams.get('var-custom_rules');
    if (current === wanted) return;
    if (current === null && wanted === JSON.stringify(DEFAULT_RULES)) return; // dashboard default already matches
    const guard = 'thermostat-warnings-sync';
    const last = Number(sessionStorage.getItem(guard) || 0);
    if (Date.now() - last < 10000) return;
    sessionStorage.setItem(guard, String(Date.now()));
    url.searchParams.set('var-custom_rules', wanted);
    location.replace(url.href);
  }
  function field(labelText, control, suffix) {
    const wrap = make('label'); wrap.style.cssText = 'display:flex;align-items:center;gap:8px;margin:10px 0;font-size:14px;';
    const l = make('span', labelText); l.style.cssText = 'width:230px;flex:0 0 230px;color:#353535;';
    wrap.append(l, ...control);
    if (suffix) { const s = make('span', suffix); s.style.color = '#5e5e5e'; wrap.append(s); }
    return wrap;
  }
  const inputStyle = 'height:34px;background:#ffffff;color:#202020;border:1px solid #c9c9c9;border-radius:6px;padding:4px 8px;font-size:14px;';
  function sel(options, value) {
    const s = make('select'); s.style.cssText = inputStyle + 'appearance:auto;min-width:150px;';
    options.forEach(([v, t]) => { const o = make('option', t); o.value = v; s.appendChild(o); });
    s.value = value ?? options[0][0]; return s;
  }
  function num(value, width) {
    const n = make('input'); n.type = 'number'; n.step = '1'; n.style.cssText = inputStyle + 'width:' + (width || 80) + 'px;';
    if (value !== undefined && value !== null) n.value = value; return n;
  }
  function warningEditor(index) {
    const rules = readRules();
    const existing = index === null ? null : rules[index];
    const dialog = make('dialog');
    dialog.style.cssText = 'width:620px;max-width:92vw;background:#ffffff;color:#202020;border:1px solid #c9c9c9;border-radius:12px;padding:26px 28px;';
    const form = make('form');
    const h = make('h2', existing ? 'Edit warning' : 'New warning'); h.style.cssText = 'margin:0 0 4px;font-size:20px;';
    const intro = make('p', 'Pick the conditions that matter. A unit is flagged in the Units table when ALL the conditions you choose stay true for the whole time period.');
    intro.style.cssText = 'margin:0 0 14px;color:#555555;font-size:13px;line-height:1.45;';
    const name = make('input'); name.required = true; name.maxLength = 60; name.placeholder = 'e.g. Cold and not heating';
    name.style.cssText = inputStyle + 'flex:1;'; name.value = existing?.n || '';
    const roomOp = sel([['', 'Any'], ['below', 'Below'], ['above', 'Above']], existing?.ro || '');
    const roomVal = num(existing?.rv ?? 65);
    const outOp = sel([['', 'Any'], ['below', 'Below'], ['above', 'Above']], existing?.oo || '');
    const outVal = num(existing?.ov ?? 40);
    const mode = sel([['', 'Any mode'], ['1', 'Heat'], ['2', 'Cool'], ['3', 'Auto'], ['0', 'Off'], ['not_off', 'Anything but Off']], existing?.m ?? '');
    const trend = sel([['', 'Any'], ['rising', 'Rising'], ['falling', 'Falling']], existing?.tr || '');
    const example = sel([['', 'Choose an example (optional)']].concat(EXAMPLES.map((e, i) => [String(i), e[0]])), '');
    example.addEventListener('change', () => {
      const ex = EXAMPLES[Number(example.value)]; if (!ex) return; const r = ex[1];
      name.value = r.n; roomOp.value = r.ro || ''; if (r.rv !== undefined) roomVal.value = r.rv;
      outOp.value = r.oo || ''; if (r.ov !== undefined) outVal.value = r.ov;
      mode.value = r.m ?? ''; state.value = r.s || ''; trend.value = r.tr || ''; minutes.value = String(r.min);
      update();
    });
    const state = sel([['', 'Anything'], ['not_heating', 'Not heating'], ['not_cooling', 'Not cooling'], ['heating', 'Heating'], ['cooling', 'Cooling'], ['idle', 'Idle']], existing?.s || '');
    const current = existing?.min ?? 30;
    const opts = DURATIONS.map(([v, t]) => [String(v), t]);
    if (!DURATIONS.some(d => d[0] === current)) opts.push([String(current), current + ' minutes']);
    const minutes = sel(opts, String(current));
    const preview = make('div'); preview.style.cssText = 'margin:16px 0 6px;padding:12px 14px;background:#f7f2e3;border-left:3px solid #e6b321;border-radius:6px;font-size:14px;line-height:1.45;';
    const error = make('p'); error.setAttribute('role', 'alert'); error.style.cssText = 'color:#a82025;font-size:13px;min-height:18px;margin:6px 0;';
    const toggle = () => { roomVal.style.visibility = roomOp.value ? 'visible' : 'hidden'; outVal.style.visibility = outOp.value ? 'visible' : 'hidden'; };
    const build = () => {
      const r = { n: name.value.trim() };
      if (roomOp.value && roomVal.value !== '') { r.ro = roomOp.value; r.rv = Number(roomVal.value); }
      if (outOp.value && outVal.value !== '') { r.oo = outOp.value; r.ov = Number(outVal.value); }
      if (mode.value !== '') r.m = mode.value;
      if (state.value) r.s = state.value;
      if (trend.value) r.tr = trend.value;
      r.min = Math.min(1440, Math.max(0, Math.round(Number(minutes.value))));
      if (!Number.isFinite(r.min)) r.min = 30;
      return r;
    };
    const update = () => { toggle(); preview.textContent = describe(build()); };
    [name, roomOp, roomVal, outOp, outVal, mode, state, trend, minutes].forEach(c => c.addEventListener('input', update));
    form.append(h, intro,
      field('Start from an example', [example]),
      field('Warning name', [name]),
      field('Room temperature is', [roomOp, roomVal], '\u00b0F'),
      field('Outside temperature is', [outOp, outVal], '\u00b0F (airport weather)'),
      field('Mode (what a person set) is', [mode]),
      field('State (what it is actually doing) is', [state]),
      field('Room temperature trend is', [trend]),
      field('How long before flagging', [minutes]),
      preview, error);
    const actions = make('div'); actions.style.cssText = 'display:flex;gap:10px;margin-top:10px;';
    const save = button('Save warning', true); save.type = 'submit';
    const cancel = button('Cancel', false); cancel.addEventListener('click', () => dialog.close());
    actions.append(save, cancel);
    if (existing) {
      const del = button('Delete warning', false); del.style.marginLeft = 'auto'; del.style.color = '#a82025';
      del.addEventListener('click', () => {
        if (confirm('Delete the warning "' + existing.n + '"?')) { const next = readRules(); next.splice(index, 1); dialog.close(); applyRules(next); }
      });
      actions.append(del);
    }
    form.append(actions);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const r = build();
      if (!r.n) { error.textContent = 'Give the warning a name.'; return; }
      if (!r.ro && !r.oo && r.m === undefined && !r.s && !r.tr) { error.textContent = 'Choose at least one condition.'; return; }
      const next = readRules();
      if (next.some((x, i) => i !== index && x.n.toLowerCase() === r.n.toLowerCase())) { error.textContent = 'A warning with that name already exists.'; return; }
      if (index === null) next.push(r); else next[index] = r;
      try { dialog.close(); applyRules(next); } catch { error.textContent = 'Browser storage is unavailable. The warning was not saved.'; }
    });
    update();
    dialog.appendChild(form); dialog.addEventListener('close', () => dialog.remove());
    document.body.appendChild(dialog); dialog.showModal(); name.focus();
  }
  function warningsRow() {
    const row = make('div'); row.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;width:100%;padding-top:12px;border-top:1px solid #dedede;';
    const label = make('span', 'Your warnings'); label.style.cssText = 'font-size:13px;color:#505050;font-weight:500;margin-right:4px;';
    row.appendChild(label);
    const rules = readRules();
    if (!rules.length) { const none = make('span', 'None yet.'); none.style.cssText = 'font-size:13px;color:#5e5e5e;'; row.appendChild(none); }
    rules.forEach((r, i) => {
      const chip = make('button', '\u26a0 ' + r.n); chip.type = 'button'; chip.title = describe(r) + ' Click to edit or delete.';
      chip.style.cssText = 'height:30px;padding:0 12px;border-radius:15px;font-size:13px;cursor:pointer;background:#fff0ed;color:#8d2427;border:1px solid #e3b5b5;';
      chip.addEventListener('click', () => warningEditor(i));
      row.appendChild(chip);
    });
    const add = button('+ New warning', true); add.style.height = '30px';
    add.addEventListener('click', () => warningEditor(null));
    const hint = make('small', 'Flagged units appear at the top of the Units table.'); hint.style.cssText = 'font-size:12px;color:#5e5e5e;margin-left:6px;';
    row.append(add, hint);
    return row;
  }

  const panelOutlines = document.createElement('style');
  panelOutlines.textContent = `
    body.thermostat-gold-panels a[data-testid="data-testid Home breadcrumb"] img {
      position: absolute;
      opacity: 0;
    }
    body.thermostat-gold-panels a[data-testid="data-testid Home breadcrumb"]::after {
      content: "MUFO" / "";
      display: inline-grid;
      place-items: center;
      box-sizing: border-box;
      width: 32px;
      height: 32px;
      border: 2px solid #e6b321;
      border-radius: 50%;
      background: #202020;
      color: #e6b321;
      font: 800 9px Arial, sans-serif;
    }
    body.thermostat-gold-panels .react-grid-item:not(.react-grid-placeholder) {
      outline: 1px solid #e6b321;
      outline-offset: -1px;
      border-radius: 8px;
    }
    body.thermostat-gold-panels [data-viz-panel-key] section[data-testid^="data-testid Panel header"] {
      border-color: #e6b321 !important;
      border-radius: 8px;
    }
  `;
  document.head.appendChild(panelOutlines);

  function attach() {
    // The configured home dashboard is also served at / before dashboard navigation.
    const isThermostatDashboard = location.pathname === '/' || /^\/d\/(?:unit-detail|default-home-dashboard)(?:\/|$)/.test(location.pathname);
    document.body.classList.toggle('thermostat-gold-panels', isThermostatDashboard);
    if (!isThermostatDashboard || document.querySelector('[data-thermostat-groups]')) return;
    const main = document.querySelector('main');
    if (!main || !main.querySelector('[role="combobox"]')) return;
    const bar = make('div'); bar.dataset.thermostatGroups = 'true';
    bar.style.cssText = 'display:flex;flex-direction:column;gap:12px;margin:12px 16px 4px;padding:14px 18px;' +
      'background:#f2f2f2;border:1px solid #e6b321;border-top-width:4px;border-radius:10px;color:#202020;';
    const top = make('div'); top.style.cssText = 'display:flex;align-items:center;gap:20px;flex-wrap:wrap;';
    const brand = make('div');
    const title = make('div', 'Thermostat Monitor'); title.style.cssText = 'background:#202020;color:#fff;padding:6px 10px;border-radius:4px;font-size:17px;font-weight:600;line-height:1.2;';
    const sub = make('div', 'Mizzou General Services'); sub.style.cssText = 'font-size:12px;color:#5e5e5e;';
    brand.append(title, sub);
    const groupBox = make('div'); groupBox.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1 1 auto;min-width:0;';
    const label = make('label', 'Group'); label.style.cssText = 'font-size:13px;color:#505050;font-weight:500;';
    const select = make('select'); select.setAttribute('aria-label', 'Thermostat group'); select.id = 'thermostat-group-select';
    label.htmlFor = select.id;
    select.style.cssText = 'box-sizing:border-box;width:200px;height:34px;font-size:14px;appearance:auto;background:#ffffff;color:#202020;border:1px solid #c9c9c9;border-radius:6px;padding:4px 8px;';
    const all = make('option', 'All thermostats'); all.value = ''; select.appendChild(all);
    const groups = read();
    groups.forEach(group => { const option = make('option', group.name); option.value = group.id; select.appendChild(option); });
    select.value = activeId() || '';
    select.addEventListener('change', () => apply(groups.find(g => g.id === select.value)));
    const status = make('span'); status.setAttribute('role', 'status'); status.style.cssText = 'font-size:12px;color:#765700;';
    const create = button('+ New group', false); create.addEventListener('click', () => editor(null, status));
    const edit = button('Edit', false); edit.disabled = !select.value;
    edit.addEventListener('click', () => editor(read().find(g => g.id === select.value), status));
    const remove = button('Delete', false); remove.disabled = !select.value;
    [edit, remove].forEach(b => { if (b.disabled) { b.style.opacity = '0.45'; b.style.cursor = 'default'; } });
    remove.addEventListener('click', () => {
      const group = read().find(g => g.id === select.value);
      if (group && confirm('Delete the saved group "' + group.name + '"?')) {
        try { write(read().filter(g => g.id !== group.id)); apply(null); }
        catch { status.textContent = 'Could not update browser storage.'; }
      }
    });
    groupBox.append(label, select, create, edit, remove, status);
    const exportSlot = make('div'); exportSlot.dataset.thermostatExportSlot = 'true';
    exportSlot.style.cssText = 'margin-left:auto;display:flex;align-items:center;gap:10px;flex:0 0 auto;';
    top.append(brand, groupBox, exportSlot);
    bar.append(top, warningsRow()); main.prepend(bar);
  }
  if (/^\/d\/unit-detail(?:\/|$)/.test(location.pathname)) syncRulesToUrl();
  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; attach(); }); } }).observe(document.body, { childList: true, subtree: true });
  attach();
})();
