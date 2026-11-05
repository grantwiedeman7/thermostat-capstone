/* Export the current dashboard selection through Grafana's authenticated query API. */
(() => {
  'use strict';
  const source = { type: 'grafana-postgresql-datasource', uid: 'thermostat-live' };
  const quote = value => "'" + value.replaceAll("'", "''") + "'";
  const boundary = value => /^\d+$/.test(value) || value.startsWith('now') ? value : String(Date.parse(value));
  async function download(button, status, scope) {
    scope.disabled = true;
    button.disabled = true;
    button.textContent = 'Preparing Excel...';
    status.textContent = '';
    try {
      const params = new URLSearchParams(location.search);
      const groupScope = scope.value === 'group';
      const selected = params.getAll('var-thermostat').filter(Boolean);
      const useGroup = groupScope || selected.includes('__group');
      const ids = params.getAll(useGroup ? 'var-group_ids' : 'var-thermostat').filter(Boolean);
      const allThermostats = useGroup && (!ids.length || ids.includes('__all'));
      if (!useGroup && (!ids.length || ids.includes('$__all'))) throw new Error('Choose one thermostat, or select Current group as the export scope.');
      const predicate = allThermostats ? 'TRUE' : 'r.thermostat_id IN (' + ids.map(quote).join(',') + ')';
      const groupName = document.querySelector('select[aria-label="Thermostat group"]')?.selectedOptions[0]?.textContent || 'All thermostats';
      const from = boundary(params.get('from') || 'now-6h');
      const to = boundary(params.get('to') || 'now');
      if (from === 'NaN' || to === 'NaN') throw new Error('Select a valid time range before downloading.');
      const sql = `SELECT t.thermostat_id AS "Thermostat ID", t.name AS "Thermostat",
        r.recorded_at AS "Time", r.spacetemp AS "Room temperature", r.tempunits AS "Temperature units",
        r.heattemp AS "Heat setpoint", r.cooltemp AS "Cool setpoint",
        r.mode AS "Mode", r.state AS "State", r.fan AS "Fan setting", r.fanstate AS "Fan running"
        FROM thermostat_readings r JOIN thermostats t USING (thermostat_id)
        WHERE $__timeFilter(r.recorded_at) AND ${predicate}
        ORDER BY r.recorded_at DESC, r.thermostat_id;`;
      const response = await fetch('api/ds/query', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify({ from, to, queries: [{ refId: 'A', datasource: source,
          editorMode: 'code', format: 'table', rawQuery: true, rawSql: sql }] }),
      });
      const result = await response.json();
      const query = result.results?.A;
      if (!response.ok || query?.error) throw new Error(query?.error || result.message || 'The export query failed.');
      if (!query?.frames?.length) throw new Error('No readings returned for this selection.');
      if (!window.ExcelJS) throw new Error('The Excel library did not load. Refresh the dashboard and try again.');
      const workbook = new ExcelJS.Workbook();
      workbook.creator = 'Thermostat Data';
      const sheet = workbook.addWorksheet('Readings', { views: [{ state: 'frozen', ySplit: 1 }] });
      let count = 0;
      for (const frame of query.frames) {
        const fields = frame.schema.fields;
        if (sheet.rowCount === 0) sheet.addRow(fields.map(field => field.name));
        const values = frame.data.values;
        for (let row = 0; row < (values[0]?.length || 0); row++) {
          if (++count > 1048575) throw new Error('This selection exceeds Excel\'s row limit. Select a shorter time range.');
          sheet.addRow(fields.map((field, column) => {
            const value = values[column][row];
            if (value == null) return null;
            if (field.type === 'time') return new Date(value);
            if (field.type === 'number') return Number(value);
            return String(value);
          }));
        }
      }
      if (!count) throw new Error('No readings in this selection. Choose another time range.');
      sheet.getRow(1).font = { bold: true };
      sheet.getRow(1).fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFDDEBF7' } };
      sheet.autoFilter = { from: 'A1', to: 'K1' };
      sheet.columns.forEach((column, index) => { column.width = index === 2 ? 25 : 20; });
      sheet.getColumn(3).numFmt = 'yyyy-mm-dd hh:mm:ss.000';
      const info = workbook.addWorksheet('Selection');
      info.addRows([
        ['Export scope', groupScope ? 'Current group' : 'Selected thermostat'],
        ['Group', useGroup ? groupName : ''],
        ['Thermostats', allThermostats ? 'All thermostats' : ids.join(', ')], ['From', params.get('from') || 'now-6h'],
        ['To', params.get('to') || 'now'], ['Time column timezone', 'UTC'],
        ['Temperature units codes', '0 = Fahrenheit; 1 = Celsius; blank/other = unknown'],
        ['Mode codes', '0 = Off; 1 = Heat; 2 = Cool; 3 = Auto'],
        ['State codes', '0 = Idle; 1 = Heating; 2 = Cooling; 3 = Lockout; 4 = Error'],
        ['Rows exported', count], ['Exported at (UTC)', new Date().toISOString()],
      ]);
      info.getColumn(1).width = 28;
      info.getColumn(2).width = 80;
      const buffer = await workbook.xlsx.writeBuffer();
      const url = URL.createObjectURL(new Blob([buffer], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'Thermostat-Data-' + new Date().toISOString().replace(/[:.]/g, '-') + '.xlsx';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      status.textContent = count.toLocaleString() + ' readings exported';
    } catch (error) {
      status.textContent = error.message || 'Export failed. Please try again.';
    } finally {
      button.disabled = false;
      scope.disabled = false;
      button.textContent = 'Download Excel';
    }
  }
  function attach() {
    if (!/^\/d\/unit-detail(?:\/|$)/.test(location.pathname)) return;
    if (sessionStorage.getItem('thermostat-export-reopen') === 'yes') {
      const row = document.querySelector('button[aria-label="Expand row Raw readings and Excel export"]');
      if (row) { sessionStorage.removeItem('thermostat-export-reopen'); row.click(); }
    }
    document.querySelectorAll('[data-testid="data-testid header-container"]').forEach(header => {
      if (header.querySelector('h2')?.textContent.trim() !== 'Raw readings' || header.querySelector('[data-thermostat-export]')) return;
      const group = document.createElement('div');
      group.dataset.thermostatExport = 'true';
      group.style.cssText = 'display:flex;gap:8px;align-items:center;margin-left:8px;';
      const scope = document.createElement('select');
      scope.setAttribute('aria-label', 'Export scope');
      scope.title = 'Both options export the selected time range. Current group exports all thermostats when All thermostats is selected.';
      scope.style.cssText = 'display:inline-block;box-sizing:border-box;width:185px;height:32px;min-height:32px;font-size:14px;line-height:22px;appearance:auto;background:#202328;color:#eee;border:1px solid #72767d;border-radius:4px;padding:3px 8px;';
      for (const [value, label] of [['thermostat', 'Selected thermostat'], ['group', 'Current group']]) {
        const option = document.createElement('option'); option.value = value; option.textContent = label; scope.appendChild(option);
      }
      scope.value = new URLSearchParams(location.search).get('var-export_scope') === 'thermostat' ? 'thermostat' : 'group';
      scope.addEventListener('change', () => {
        const url = new URL(location.href);
        url.searchParams.set('var-export_scope', scope.value);
        sessionStorage.setItem('thermostat-export-reopen', 'yes');
        location.assign(url.href);
      });
      scope.addEventListener('pointerdown', event => event.stopPropagation());
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Download Excel';
      button.title = 'Export the chosen scope and dashboard time range (.xlsx)';
      button.style.cssText = 'border:1px solid #72767d;border-radius:4px;background:transparent;color:inherit;padding:4px 10px;cursor:pointer;white-space:nowrap;';
      const status = document.createElement('span');
      status.setAttribute('role', 'status');
      status.style.cssText = 'font-size:12px;max-width:360px;';
      button.addEventListener('pointerdown', event => event.stopPropagation());
      button.addEventListener('click', event => { event.stopPropagation(); download(button, status, scope); });
      group.append(scope, button, status);
      header.appendChild(group);
    });
  }
  let pending = false;
  new MutationObserver(() => {
    if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; attach(); }); }
  }).observe(document.body, { childList: true, subtree: true });
  attach();
})();
