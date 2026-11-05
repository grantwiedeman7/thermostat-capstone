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
      dialog.style.cssText = 'width:520px;max-width:90vw;background:#181b1f;color:#eee;border:1px solid #777;border-radius:8px;padding:24px;';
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
      const choices = make('div'); choices.style.cssText = 'max-height:300px;overflow:auto;border:1px solid #666;padding:8px;';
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
  function attach() {
    // The configured home dashboard is also served at / before dashboard navigation.
    const isThermostatDashboard = location.pathname === '/' || /^\/d\/(?:unit-detail|default-home-dashboard)(?:\/|$)/.test(location.pathname);
    if (!isThermostatDashboard || document.querySelector('[data-thermostat-groups]')) return;
    const main = document.querySelector('main');
    if (!main || !main.querySelector('[role="combobox"]')) return;
    const bar = make('div'); bar.dataset.thermostatGroups = 'true';
    bar.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 16px;border-bottom:1px solid #444;';
    const label = make('label', 'Group ');
    const select = make('select'); select.setAttribute('aria-label', 'Thermostat group');
    select.style.cssText = 'display:inline-block;box-sizing:border-box;width:220px;height:34px;min-height:34px;line-height:22px;font-size:14px;appearance:auto;background:#202328;color:#eee;border:1px solid #72767d;border-radius:4px;padding:4px 8px;max-width:240px;vertical-align:middle;';
    const all = make('option', 'All thermostats'); all.value = ''; select.appendChild(all);
    const groups = read();
    groups.forEach(group => { const option = make('option', group.name); option.value = group.id; select.appendChild(option); });
    select.value = activeId() || '';
    select.addEventListener('change', () => apply(groups.find(g => g.id === select.value)));
    label.appendChild(select);
    const status = make('span'); status.setAttribute('role', 'status');
    const create = make('button', 'Create group'); create.type = 'button'; create.addEventListener('click', () => editor(null, status));
    const edit = make('button', 'Edit group'); edit.type = 'button'; edit.disabled = !select.value;
    edit.addEventListener('click', () => editor(read().find(g => g.id === select.value), status));
    const remove = make('button', 'Delete group'); remove.type = 'button'; remove.disabled = !select.value;
    remove.addEventListener('click', () => {
      const group = read().find(g => g.id === select.value);
      if (group && confirm('Delete the saved group "' + group.name + '"?')) {
        try { write(read().filter(g => g.id !== group.id)); apply(null); }
        catch { status.textContent = 'Could not update browser storage.'; }
      }
    });
    const hint = make('small', 'Saved in this browser. Groups filter the Thermostat dropdown.');
    bar.append(label, create, edit, remove, hint, status); main.prepend(bar);
  }
  let pending = false;
  new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; attach(); }); } }).observe(document.body, { childList: true, subtree: true });
  attach();
})();
