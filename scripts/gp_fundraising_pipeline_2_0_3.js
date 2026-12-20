
/* Daishin GP Fundraising Intelligence Dashboard 3.0.1
 * Fix: separate PA KPI and PA form element IDs.
 * Keeps the existing Local Storage key and JSON backup format.
 */
(() => {
  'use strict';

  const STORE_KEY = 'daishin_gp_fundraising_pipeline_v203';
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  }[c]));
  const today = () => new Date().toISOString().slice(0,10);

  const stages = [
    'Pre-marketing','Marketing','First Close','Fundraising Ongoing',
    'Final Close','Fundraising Completed','On Hold','Unknown / Not Verified'
  ];
  const paStatuses = [
    'Not Verified','Not Appointed','Under Discussion','Appointed',
    'Exclusive Mandate','Non-exclusive Mandate','Not Applicable'
  ];
  const columns = [
    ['GP / Manager','gp'],['Fund / Strategy','fund'],['Target Size','target'],
    ['Current Raised','raised'],['Stage','stage'],['Expected Close','close'],
    ['PA Status','paStatus'],['Placement Agent','agent'],['Target LPs','lp'],
    ['Owner','owner'],['Next Action','next'],['Due','due'],['Source','source'],
    ['Verified','verified'],['Evidence / Notes','notes']
  ];

  let rows = readStore();
  let editing = null;
  let query = '';

  function readStore() {
    try {
      const data = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
      return Array.isArray(data) ? data.filter(x => x && typeof x === 'object') : [];
    } catch (_) {
      return [];
    }
  }

  function persist() {
    localStorage.setItem(STORE_KEY, JSON.stringify(rows));
    render();
  }

  function download(name, content, type) {
    const url = URL.createObjectURL(new Blob([content], {type}));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function injectStyles() {
    if ($('gpi30Styles')) return;
    const s = document.createElement('style');
    s.id = 'gpi30Styles';
    s.textContent = `
      #gp203View .g30-analytics {
        display:grid; grid-template-columns:1fr 1fr;
        gap:14px; margin:14px 0;
      }
      #gp203View .g30-card {
        background:#fff; border:1px solid #dce4eb;
        border-radius:11px; padding:14px; min-width:0;
      }
      #gp203View .g30-card h3 {
        margin:0 0 12px; color:#17334d; font-size:15px;
      }
      #gp203View .g30-barrow {
        display:grid; grid-template-columns:minmax(105px,1fr) 3fr 34px;
        gap:8px; align-items:center; margin:8px 0; font-size:12px;
      }
      #gp203View .g30-track {
        height:10px; background:#edf2f6; border-radius:20px; overflow:hidden;
      }
      #gp203View .g30-fill {
        height:100%; background:#137b78; border-radius:20px;
      }
      #gp203View .g30-quality {
        display:grid; grid-template-columns:repeat(4,1fr); gap:8px;
      }
      #gp203View .g30-quality div {
        background:#f4f7fa; border:1px solid #dce4eb;
        border-radius:8px; padding:10px;
      }
      #gp203View .g30-quality strong {
        display:block; font-size:20px; color:#17334d;
      }
      #gp203View .g30-quality span {
        font-size:11px; color:#64748b;
      }
      #gp203View .g30-actions {
        display:flex; gap:8px; flex-wrap:wrap; margin:10px 0;
      }
      #gp203View .g30-table {
        width:100%; min-width:900px; border-collapse:collapse;
      }
      #gp203View .g30-table th {
        background:#17334d; color:white; text-align:left;
        padding:9px; font-size:12px;
      }
      #gp203View .g30-table td {
        padding:9px; border-bottom:1px solid #e5ebf0;
        font-size:12px; vertical-align:top;
      }
      #gp203View .g30-muted {
        font-size:12px; color:#64748b;
      }
      #gp203View .g30-form {
        display:grid; grid-template-columns:repeat(3,minmax(0,1fr));
        gap:10px;
      }
      #gp203View .g30-form label {
        display:block; font-size:11px; font-weight:700;
        color:#526579; margin-bottom:4px;
      }
      #gp203View .g30-form input,
      #gp203View .g30-form select,
      #gp203View .g30-form textarea {
        width:100%; padding:9px; border:1px solid #cbd5df;
        border-radius:7px; font:inherit;
      }
      #gp203View .g30-wide { grid-column:1/-1; }
      #gp203View .g30-form textarea { min-height:65px; }
      #gp203View .g30-pill {
        display:inline-block; border-radius:20px; padding:3px 8px;
        background:#e8eef5; font-size:11px;
      }
      #gp203View .g30-btn {
        border:1px solid #cbd5df; background:white;
        border-radius:7px; padding:7px 10px; cursor:pointer;
        font-weight:700; color:#17334d;
      }
      #gp203View .g30-primary { background:#17334d; color:white; }
      @media(max-width:800px) {
        #gp203View .g30-analytics { grid-template-columns:1fr; }
        #gp203View .g30-quality { grid-template-columns:1fr 1fr; }
        #gp203View .g30-form { grid-template-columns:1fr 1fr; }
      }
      @media(max-width:540px) {
        #gp203View .g30-form { grid-template-columns:1fr; }
      }
    `;
    document.head.appendChild(s);
  }

  function addTabAndView() {
    const nav = document.querySelector('nav.tabs');
    const crm = $('crmView');
    if (!nav || !crm) return;

    let tab = $('gp203Tab');
    if (!tab) {
      tab = document.createElement('button');
      tab.className = 'tab';
      tab.id = 'gp203Tab';
      tab.dataset.tab = 'gp203';
      tab.textContent = 'GP Fundraising';
      nav.insertBefore(tab, nav.querySelector('[data-tab="match"]') || null);
    }

    let view = $('gp203View');
    if (!view) {
      view = document.createElement('section');
      view.id = 'gp203View';
      view.className = 'view';
      view.hidden = true;

      view.innerHTML = `
        <div class="panel">
          <h2>GP Fundraising Intelligence Dashboard 3.0</h2>
          <p class="sub">
            Pipeline analytics, PA appointment evidence, data quality and
            follow-up control. All records remain browser-local.
          </p>
          <div class="g30-quality">
            <div><strong id="g30Total">0</strong><span>Total opportunities</span></div>
            <div><strong id="g30Active">0</strong><span>Active fundraising stages</span></div>
            <div><strong id="g30PAKpi">0</strong><span>PA appointed / mandated</span></div>
            <div><strong id="g30Overdue">0</strong><span>Overdue actions</span></div>
          </div>
          <div class="g30-analytics">
            <div class="g30-card">
              <h3>Fundraising stage distribution</h3>
              <div id="g30StageBars"></div>
            </div>
            <div class="g30-card">
              <h3>PA appointment status</h3>
              <div id="g30PABars"></div>
            </div>
            <div class="g30-card">
              <h3>Data quality coverage</h3>
              <div id="g30QualityBars"></div>
              <p class="g30-muted">
                Completeness measures whether a field is populated;
                it does not verify that the information is true.
              </p>
            </div>
            <div class="g30-card">
              <h3>Next actions — due soon</h3>
              <div class="table-wrap">
                <table class="g30-table">
                  <thead>
                    <tr><th>Due</th><th>GP / Fund</th><th>Next action</th><th>Owner</th></tr>
                  </thead>
                  <tbody id="g30DueRows"></tbody>
                </table>
              </div>
            </div>
          </div>
        </div>

        <div class="panel">
          <h3 id="g30FormHeading">Add fundraising opportunity</h3>
          <form id="g30Form" class="g30-form">
            <div>
              <label>GP / Manager *</label>
              <input id="g30GP" required list="g30GPList">
              <datalist id="g30GPList"></datalist>
            </div>
            <div>
              <label>Fund / Strategy *</label>
              <input id="g30Fund" required>
            </div>
            <div>
              <label>Target Fund Size</label>
              <input id="g30Target" placeholder="e.g. US$1.5bn">
            </div>
            <div>
              <label>Current Raised</label>
              <input id="g30Raised" placeholder="Not disclosed / not verified">
            </div>
            <div>
              <label>Fundraising Stage</label>
              <select id="g30Stage"></select>
            </div>
            <div>
              <label>Expected Final Close</label>
              <input id="g30Close" placeholder="e.g. H2 2027">
            </div>
            <div>
              <label>PA Appointment Status</label>
              <select id="g30PA"></select>
            </div>
            <div>
              <label>Placement Agent</label>
              <input id="g30Agent" placeholder="Only if publicly confirmed">
            </div>
            <div>
              <label>Target LPs / Segment</label>
              <input id="g30LP">
            </div>
            <div>
              <label>Relationship Owner</label>
              <input id="g30Owner">
            </div>
            <div>
              <label>Next Action</label>
              <input id="g30Next">
            </div>
            <div>
              <label>Next Action Due Date</label>
              <input id="g30Due" type="date">
            </div>
            <div>
              <label>Source URL</label>
              <input id="g30Source" type="url" placeholder="https://">
            </div>
            <div>
              <label>Last Verified</label>
              <input id="g30Verified" type="date">
            </div>
            <div class="g30-wide">
              <label>Evidence / Notes</label>
              <textarea id="g30Notes"
                placeholder="Source, publication date, mandate evidence and open verification points"></textarea>
            </div>
            <div class="g30-wide g30-actions">
              <button class="g30-btn g30-primary" type="submit" id="g30Save">
                Save opportunity
              </button>
              <button class="g30-btn" type="button" id="g30Cancel" hidden>
                Cancel edit
              </button>
            </div>
          </form>
        </div>

        <div class="panel">
          <div class="g30-actions">
            <input id="g30Search" type="search"
              placeholder="Search GP, fund, PA, LP or next action">
            <select id="g30StageFilter"></select>
            <select id="g30PAFilter"></select>
            <button class="g30-btn" id="g30CSV">Export CSV</button>
            <button class="g30-btn" id="g30XLS">Export Excel</button>
            <button class="g30-btn" id="g30Backup">Backup JSON</button>
            <label class="g30-btn" for="g30Import">Import JSON</label>
            <input id="g30Import" type="file" accept=".json,application/json" hidden>
          </div>
          <p class="g30-muted">
            Import merges matching record IDs and retains other records.
            Export JSON regularly; records do not sync to GitHub or other devices.
          </p>
          <div class="table-wrap">
            <table class="g30-table">
              <thead>
                <tr>
                  ${columns.map(c=>`<th>${esc(c[0])}</th>`).join('')}
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody id="g30Rows"></tbody>
            </table>
          </div>
          <p class="g30-muted" id="g30Count"></p>
        </div>
      `;
      crm.parentNode.insertBefore(view, crm.nextSibling);
    }

    const addOptions = (id, values) => {
      const el = $(id);
      if (el) {
        el.innerHTML = values.map(v =>
          `<option value="${esc(v)}">${esc(v)}</option>`
        ).join('');
      }
    };

    addOptions('g30Stage', stages);
    addOptions('g30PA', paStatuses);

    $('g30StageFilter').innerHTML =
      `<option value="">All stages</option>` +
      stages.map(v=>`<option>${esc(v)}</option>`).join('');

    $('g30PAFilter').innerHTML =
      `<option value="">All PA statuses</option>` +
      paStatuses.map(v=>`<option>${esc(v)}</option>`).join('');

    try {
      $('g30GPList').innerHTML =
        [...new Set((DATA.gps||[]).map(x=>x['GP Name']).filter(Boolean))]
          .sort()
          .map(v=>`<option value="${esc(v)}"></option>`)
          .join('');
    } catch (_) {}
  }

  function recordFromForm() {
    return {
      id: editing || `gp203_${Date.now()}_${Math.random().toString(36).slice(2,8)}`,
      gp:$('g30GP').value.trim(),
      fund:$('g30Fund').value.trim(),
      target:$('g30Target').value.trim(),
      raised:$('g30Raised').value.trim(),
      stage:$('g30Stage').value,
      close:$('g30Close').value.trim(),
      paStatus:$('g30PA').value,
      agent:$('g30Agent').value.trim(),
      lp:$('g30LP').value.trim(),
      owner:$('g30Owner').value.trim(),
      next:$('g30Next').value.trim(),
      due:$('g30Due').value,
      source:$('g30Source').value.trim(),
      verified:$('g30Verified').value,
      notes:$('g30Notes').value.trim(),
      updated:new Date().toISOString()
    };
  }

  function resetForm() {
    editing = null;
    $('g30Form').reset();
    $('g30FormHeading').textContent = 'Add fundraising opportunity';
    $('g30Save').textContent = 'Save opportunity';
    $('g30Cancel').hidden = true;
  }

  function distribution(containerId, values, key) {
    const el = $(containerId);
    const total = rows.length || 1;

    el.innerHTML = values.map(v => {
      const n = rows.filter(r => (r[key] || 'Unknown / Not Verified') === v).length;
      return `
        <div class="g30-barrow">
          <span>${esc(v)}</span>
          <div class="g30-track">
            <div class="g30-fill" style="width:${n/total*100}%"></div>
          </div>
          <b>${n}</b>
        </div>
      `;
    }).join('');
  }

  function render() {
    if (!$('g30Rows')) return;

    const active = rows.filter(r =>
      ['Pre-marketing','Marketing','First Close','Fundraising Ongoing'].includes(r.stage)
    ).length;

    const appointed = rows.filter(r =>
      ['Appointed','Exclusive Mandate','Non-exclusive Mandate'].includes(r.paStatus)
    ).length;

    const overdue = rows.filter(r =>
      r.due && r.due < today() && r.stage !== 'Fundraising Completed'
    ).length;

    $('g30Total').textContent = rows.length;
    $('g30Active').textContent = active;

    // 3.0.1 FIX: KPI ID is distinct from the PA form select ID.
    $('g30PAKpi').textContent = appointed;

    $('g30Overdue').textContent = overdue;

    distribution('g30StageBars', stages, 'stage');
    distribution('g30PABars', paStatuses, 'paStatus');

    const quality = [
      ['Source URL',r=>r.source],
      ['Last verified date',r=>r.verified],
      ['Next action',r=>r.next],
      ['Relationship owner',r=>r.owner],
      ['Evidence / notes',r=>r.notes]
    ];

    $('g30QualityBars').innerHTML = quality.map(([label,fn]) => {
      const n = rows.filter(fn).length;
      const pct = rows.length ? Math.round(n/rows.length*100) : 0;
      return `
        <div class="g30-barrow">
          <span>${label}</span>
          <div class="g30-track">
            <div class="g30-fill" style="width:${pct}%"></div>
          </div>
          <b>${pct}%</b>
        </div>
      `;
    }).join('') || '<p class="g30-muted">No records yet.</p>';

    const due = rows
      .filter(r=>r.due && r.stage!=='Fundraising Completed')
      .sort((a,b)=>a.due.localeCompare(b.due))
      .slice(0,8);

    $('g30DueRows').innerHTML = due.map(r=>`
      <tr>
        <td>${esc(r.due)}</td>
        <td>${esc(r.gp)}<br>${esc(r.fund)}</td>
        <td>${esc(r.next)}</td>
        <td>${esc(r.owner)}</td>
      </tr>
    `).join('') || '<tr><td colspan="4">No dated actions recorded.</td></tr>';

    const sf = $('g30StageFilter').value;
    const pf = $('g30PAFilter').value;
    const q = query.toLowerCase();

    const filtered = rows.filter(r => {
      const hay = [
        r.gp,r.fund,r.agent,r.lp,r.owner,r.next,r.notes
      ].join(' ').toLowerCase();

      return (!q || hay.includes(q)) &&
        (!sf || r.stage===sf) &&
        (!pf || r.paStatus===pf);
    }).sort((a,b)=>(b.updated||'').localeCompare(a.updated||''));

    $('g30Rows').innerHTML = filtered.map(r => `
      <tr>
        ${columns.map(([label,key]) => {
          const val = key==='source' && r[key]
            ? `<a href="${esc(r[key])}" target="_blank" rel="noopener noreferrer">Open</a>`
            : esc(r[key]);

          return `<td>${
            key==='stage'
              ? `<span class="g30-pill">${val||'Unknown'}</span>`
              : val
          }</td>`;
        }).join('')}
        <td>
          <button class="g30-btn" data-edit="${esc(r.id)}">Edit</button>
          <button class="g30-btn" data-delete="${esc(r.id)}">Delete</button>
        </td>
      </tr>
    `).join('') || '<tr><td colspan="16">No matching records.</td></tr>';

    $('g30Count').textContent =
      `Showing ${filtered.length} of ${rows.length} records`;
  }

  function edit(id) {
    const r = rows.find(x=>x.id===id);
    if (!r) return;

    editing = id;

    const map = {
      GP:'gp', Fund:'fund', Target:'target', Raised:'raised',
      Stage:'stage', Close:'close', PA:'paStatus', Agent:'agent',
      LP:'lp', Owner:'owner', Next:'next', Due:'due',
      Source:'source', Verified:'verified', Notes:'notes'
    };

    Object.entries(map).forEach(([suffix,key]) => {
      $('g30'+suffix).value = r[key] || '';
    });

    $('g30FormHeading').textContent = 'Edit fundraising opportunity';
    $('g30Save').textContent = 'Save changes';
    $('g30Cancel').hidden = false;

    $('gp203View').scrollIntoView({behavior:'smooth',block:'start'});
  }

  function exportCSV() {
    const keys = columns.map(c=>c[1]).concat('updated');
    const csv = [
      keys.join(','),
      ...rows.map(r=>keys.map(k =>
        '"' + String(r[k]??'').replace(/"/g,'""') + '"'
      ).join(','))
    ].join('\r\n');

    download(
      'Daishin_GP_Fundraising_Pipeline_3_0.csv',
      '\ufeff'+csv,
      'text/csv;charset=utf-8'
    );
  }

  function exportExcel() {
    const keys = columns.map(c=>c[1]).concat('updated');
    const headers = columns.map(c=>c[0]).concat('Last Updated');
    const x = v => esc(v);
    const row = r =>
      '<Row>' + keys.map(k =>
        `<Cell><Data ss:Type="String">${x(r[k]||'')}</Data></Cell>`
      ).join('') + '</Row>';

    const xml =
      '<?xml version="1.0"?>' +
      '<?mso-application progid="Excel.Sheet"?>' +
      '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" ' +
      'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">' +
      '<Worksheet ss:Name="Fundraising"><Table><Row>' +
      headers.map(h=>`<Cell><Data ss:Type="String">${x(h)}</Data></Cell>`).join('') +
      '</Row>' + rows.map(row).join('') +
      '</Table></Worksheet></Workbook>';

    download(
      'Daishin_GP_Fundraising_Pipeline_3_0.xls',
      xml,
      'application/vnd.ms-excel;charset=utf-8'
    );
  }

  function bind() {
    $('g30Form').addEventListener('submit',e=>{
      e.preventDefault();

      const r = recordFromForm();
      if (!r.gp || !r.fund) {
        alert('GP and Fund are required.');
        return;
      }

      if (editing) {
        const i = rows.findIndex(x=>x.id===editing);
        if (i>=0) rows[i] = r;
      } else {
        rows.unshift(r);
      }

      persist();
      resetForm();
    });

    $('g30Cancel').onclick = resetForm;
    $('g30Search').oninput = e => {
      query = e.target.value;
      render();
    };

    $('g30StageFilter').onchange = render;
    $('g30PAFilter').onchange = render;
    $('g30CSV').onclick = exportCSV;
    $('g30XLS').onclick = exportExcel;

    $('g30Backup').onclick = () => download(
      'Daishin_GP_Fundraising_Pipeline_Backup.json',
      JSON.stringify({
        version:1,
        exported_at:new Date().toISOString(),
        records:rows
      },null,2),
      'application/json'
    );

    $('g30Import').onchange = async e => {
      const f = e.target.files && e.target.files[0];
      if (!f) return;

      try {
        const obj = JSON.parse(await f.text());
        const incoming = Array.isArray(obj) ? obj : obj.records;

        if (!Array.isArray(incoming)) {
          throw new Error('JSON must contain a records array.');
        }

        if (!confirm(
          `Import ${incoming.length} records? Matching IDs will be updated; other records will be retained.`
        )) return;

        const map = new Map(rows.map(r=>[r.id,r]));

        incoming.forEach((r,i)=>{
          if (r && typeof r==='object') {
            const id = r.id || `import_${Date.now()}_${i}`;
            map.set(id,{...r,id});
          }
        });

        rows = [...map.values()];
        persist();
        alert('Import completed.');
      } catch(err) {
        alert('Import failed: '+err.message);
      } finally {
        e.target.value = '';
      }
    };

    $('g30Rows').addEventListener('click',e=>{
      const ed = e.target.closest('[data-edit]');
      const del = e.target.closest('[data-delete]');

      if (ed) edit(ed.dataset.edit);

      if (del && confirm('Delete this record?')) {
        rows = rows.filter(r=>r.id!==del.dataset.delete);
        persist();
      }
    });

    document.querySelectorAll('nav.tabs .tab').forEach(btn=>{
      btn.addEventListener('click',()=>{
        if (btn.dataset.tab==='gp203') {
          document.querySelectorAll('nav.tabs .tab').forEach(x=>
            x.classList.toggle('active',x===btn)
          );

          document.querySelectorAll('main .view').forEach(x=>
            x.hidden = x.id!=='gp203View'
          );

          render();
        } else {
          if ($('gp203View')) $('gp203View').hidden = true;
          if ($('gp203Tab')) $('gp203Tab').classList.remove('active');
        }
      });
    });

    $('langBtn')?.addEventListener('click',()=>setTimeout(()=>render(),0));
  }

  function init() {
    injectStyles();
    addTabAndView();
    bind();
    render();
  }

  if (document.readyState==='loading') {
    document.addEventListener('DOMContentLoaded',init);
  } else {
    init();
  }
})();
