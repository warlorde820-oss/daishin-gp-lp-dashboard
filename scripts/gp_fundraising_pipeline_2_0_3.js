/* Daishin PA Dashboard 2.0.3 — GP Fundraising Pipeline & PA Appointment Tracker
 * Standalone enhancement module. Preserves existing GP/LP/PA/CRM data.
 * Data is stored locally in this browser; use JSON backup to move it.
 */
(() => {
  'use strict';
  const STORE_KEY = 'daishin_gp_fundraising_pipeline_v203';
  const $id = id => document.getElementById(id);
  const safe = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
  }[c]));
  const local = () => (typeof lang !== 'undefined' && lang === 'kr');
  const t = (en, ko) => local() ? ko : en;
  const fields = [
    'GP / Manager','Fund Name / Strategy','Target Fund Size','Current Raised',
    'Fundraising Stage','Expected Final Close','PA Appointment Status',
    'Placement Agent','Target LPs / Investor Segment','Relationship Owner',
    'Next Action','Next Action Due Date','Source URL','Last Verified',
    'Evidence / Notes'
  ];
  const stages = ['Pre-marketing','Marketing','First Close','Fundraising Ongoing','Final Close','Fundraising Completed','On Hold','Unknown / Not Verified'];
  const paStatuses = ['Not Verified','Not Appointed','Under Discussion','Appointed','Exclusive Mandate','Non-exclusive Mandate','Not Applicable'];
  let rows = load();
  let editingId = null;
  let searchText = '';

  function load() {
    try {
      const v = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
      return Array.isArray(v) ? v.filter(x => x && typeof x === 'object') : [];
    } catch (_) { return []; }
  }
  function save() {
    localStorage.setItem(STORE_KEY, JSON.stringify(rows));
    render();
  }
  function gpNames() {
    try {
      return [...new Set((DATA.gps || []).map(x => x['GP Name']).filter(Boolean))].sort();
    } catch (_) { return []; }
  }
  function options(list, selected, placeholder) {
    return `<option value="">${safe(placeholder)}</option>` + list.map(v =>
      `<option value="${safe(v)}" ${v === selected ? 'selected' : ''}>${safe(v)}</option>`
    ).join('');
  }
  function injectStyles() {
    if ($id('gp203Styles')) return;
    const style = document.createElement('style');
    style.id = 'gp203Styles';
    style.textContent = `
      #gp203View .g203-grid{display:grid;grid-template-columns:repeat(3,minmax(180px,1fr));gap:12px}
      #gp203View .g203-field{display:flex;flex-direction:column;gap:5px}
      #gp203View .g203-field.wide{grid-column:1/-1}
      #gp203View input,#gp203View select,#gp203View textarea{width:100%;padding:9px;border:1px solid #cbd5e1;border-radius:7px;font:inherit;background:#fff;color:#1c2d3d}
      #gp203View textarea{min-height:72px;resize:vertical}
      #gp203View label{font-size:12px;font-weight:700;color:#475569}
      #gp203View .g203-kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0}
      #gp203View .g203-kpi{background:#f4f7fa;border:1px solid #dce4eb;border-radius:9px;padding:12px}
      #gp203View .g203-kpi strong{display:block;font-size:22px;color:#17334d}
      #gp203View .g203-kpi span{font-size:12px;color:#64748b}
      #gp203View .g203-toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:12px 0}
      #gp203View .g203-toolbar input{max-width:340px}
      #gp203View table{min-width:1650px}
      #gp203View .g203-muted{color:#64748b;font-size:12px}
      #gp203View .g203-actions{white-space:nowrap}
      #gp203View .g203-pill{display:inline-block;border-radius:20px;padding:3px 8px;background:#e8eef5;font-size:11px}
      @media(max-width:850px){#gp203View .g203-grid{grid-template-columns:1fr 1fr}#gp203View .g203-kpis{grid-template-columns:1fr 1fr}}
      @media(max-width:560px){#gp203View .g203-grid{grid-template-columns:1fr}}
    `;
    document.head.appendChild(style);
  }
  function injectUI() {
    const nav = document.querySelector('nav.tabs');
    const crm = $id('crmView');
    if (!nav || !crm || $id('gp203Tab')) return;
    const tab = document.createElement('button');
    tab.className = 'tab';
    tab.id = 'gp203Tab';
    tab.dataset.tab = 'gp203';
    tab.textContent = t('GP Fundraising','GP 펀드레이징');
    nav.insertBefore(tab, nav.querySelector('[data-tab="match"]') || null);

    const section = document.createElement('section');
    section.id = 'gp203View';
    section.className = 'view';
    section.hidden = true;
    section.innerHTML = `
      <div class="panel">
        <h2>${t('GP Fundraising Pipeline & PA Appointment Tracking','GP 펀드레이징 파이프라인 및 PA 선임 관리')}</h2>
        <p class="sub">${t(
          'Track sourced fundraising opportunities and placement-agent appointment evidence. Unknown information must remain unverified; closed funds are not automatically active mandates.',
          '공개 출처로 확인한 펀드레이징 기회와 Placement Agent 선임 근거를 관리합니다. 확인되지 않은 정보는 미확인으로 유지하며, 클로징된 펀드를 현재 위임으로 간주하지 않습니다.'
        )}</p>
        <div class="g203-kpis">
          <div class="g203-kpi"><strong id="g203Total">0</strong><span>${t('Pipeline records','파이프라인 기록')}</span></div>
          <div class="g203-kpi"><strong id="g203Active">0</strong><span>${t('Pre-marketing / Marketing','모집 준비 / 마케팅')}</span></div>
          <div class="g203-kpi"><strong id="g203Unappointed">0</strong><span>${t('PA not appointed / unverified','PA 미선임 / 미확인')}</span></div>
          <div class="g203-kpi"><strong id="g203Overdue">0</strong><span>${t('Overdue next actions','기한 경과 후속 조치')}</span></div>
        </div>
      </div>
      <div class="panel">
        <h3 id="g203FormTitle">${t('Add fundraising opportunity','펀드레이징 기회 추가')}</h3>
        <form id="g203Form">
          <div class="g203-grid">
            <div class="g203-field"><label>${t('GP / Manager','GP / 운용사')}</label><input id="g203GP" list="g203GPList" required placeholder="${t('Select or enter GP','GP 선택 또는 입력')}"><datalist id="g203GPList"></datalist></div>
            <div class="g203-field"><label>${t('Fund Name / Strategy','펀드명 / 전략')}</label><input id="g203Fund" required></div>
            <div class="g203-field"><label>${t('Target Fund Size','목표 펀드 규모')}</label><input id="g203Target" placeholder="e.g. US$1.5bn"></div>
            <div class="g203-field"><label>${t('Current Raised','현재 모집액')}</label><input id="g203Raised" placeholder="${t('Not disclosed / not verified','미공개 / 미확인')}"></div>
            <div class="g203-field"><label>${t('Fundraising Stage','모집 단계')}</label><select id="g203Stage">${options(stages,'',t('Select stage','단계 선택'))}</select></div>
            <div class="g203-field"><label>${t('Expected Final Close','예상 최종 클로징')}</label><input id="g203Close" placeholder="e.g. H2 2027 / Not disclosed"></div>
            <div class="g203-field"><label>${t('PA Appointment Status','PA 선임 상태')}</label><select id="g203PA">${options(paStatuses,'Not Verified',t('Select status','상태 선택'))}</select></div>
            <div class="g203-field"><label>${t('Placement Agent','Placement Agent')}</label><input id="g203Agent" placeholder="${t('Name only if publicly confirmed','공개 확인된 경우에만 기재')}"></div>
            <div class="g203-field"><label>${t('Target LPs / Investor Segment','목표 LP / 투자자 유형')}</label><input id="g203LP" placeholder="${t('e.g. Korean pensions / insurers','예: 한국 연기금 / 보험사')}"></div>
            <div class="g203-field"><label>${t('Relationship Owner','담당자')}</label><input id="g203Owner"></div>
            <div class="g203-field"><label>${t('Next Action','다음 조치')}</label><input id="g203Next"></div>
            <div class="g203-field"><label>${t('Next Action Due Date','후속 조치 기한')}</label><input id="g203Due" type="date"></div>
            <div class="g203-field"><label>${t('Source URL','출처 URL')}</label><input id="g203Source" type="url" placeholder="https://"></div>
            <div class="g203-field"><label>${t('Last Verified','최종 확인일')}</label><input id="g203Verified" type="date"></div>
            <div class="g203-field wide"><label>${t('Evidence / Notes','근거 / 메모')}</label><textarea id="g203Notes" placeholder="${t('Record source, publication date, whether the mandate is confirmed, and what remains to verify.','출처, 게시일, 위임 확인 여부 및 추가 확인 사항을 기록하세요.')}"></textarea></div>
            <div class="g203-field wide"><div class="g203-toolbar"><button class="btn primary" type="submit" id="g203Submit">${t('Save opportunity','기회 저장')}</button><button class="btn" type="button" id="g203Cancel" hidden>${t('Cancel edit','수정 취소')}</button></div></div>
          </div>
        </form>
      </div>
      <div class="panel">
        <div class="g203-toolbar">
          <input id="g203Search" type="search" placeholder="${t('Search GP, fund, PA or next action','GP, 펀드, PA 또는 후속 조치 검색')}">
          <select id="g203StageFilter">${options(['All stages',...stages],'All stages',t('Filter by stage','모집 단계 필터'))}</select>
          <select id="g203PAFilter">${options(['All PA statuses',...paStatuses],'All PA statuses',t('Filter by PA status','PA 상태 필터'))}</select>
          <button class="btn" id="g203CSV">${t('Export CSV','CSV 내보내기')}</button>
          <button class="btn" id="g203Excel">${t('Export Excel','Excel 내보내기')}</button>
          <button class="btn" id="g203Backup">${t('Backup JSON','JSON 백업')}</button>
          <label class="btn" for="g203Import" style="display:inline-block">${t('Import JSON','JSON 가져오기')}</label><input id="g203Import" type="file" accept="application/json,.json" hidden>
        </div>
        <p class="g203-muted">${t('Browser-local records. Export JSON regularly; records do not sync to GitHub or other devices.','브라우저 로컬 저장 데이터입니다. 정기적으로 JSON 백업을 하세요. GitHub 또는 다른 기기와 자동 동기화되지 않습니다.')}</p>
        <div class="table-wrap"><table><thead><tr>
          <th>GP / Manager</th><th>Fund / Strategy</th><th>Target Size</th><th>Current Raised</th><th>Stage</th><th>Expected Close</th><th>PA Status</th><th>Placement Agent</th><th>Target LPs</th><th>Owner</th><th>Next Action</th><th>Due</th><th>Source</th><th>Verified</th><th>Evidence / Notes</th><th>Actions</th>
        </tr></thead><tbody id="g203Body"></tbody></table></div>
        <p class="g203-muted" id="g203Count"></p>
      </div>`;
    crm.parentNode.insertBefore(section, crm.nextSibling);
    populateGPList();
  }
  function populateGPList() {
    const list = $id('g203GPList');
    if (list) list.innerHTML = gpNames().map(n => `<option value="${safe(n)}"></option>`).join('');
  }
  function readForm() {
    return {
      id: editingId || ('gp203_' + Date.now() + '_' + Math.random().toString(36).slice(2,8)),
      gp: $id('g203GP').value.trim(), fund: $id('g203Fund').value.trim(),
      target: $id('g203Target').value.trim(), raised: $id('g203Raised').value.trim(),
      stage: $id('g203Stage').value, close: $id('g203Close').value.trim(),
      paStatus: $id('g203PA').value, agent: $id('g203Agent').value.trim(),
      lp: $id('g203LP').value.trim(), owner: $id('g203Owner').value.trim(),
      next: $id('g203Next').value.trim(), due: $id('g203Due').value,
      source: $id('g203Source').value.trim(), verified: $id('g203Verified').value,
      notes: $id('g203Notes').value.trim(), updated: new Date().toISOString()
    };
  }
  function resetForm() {
    editingId = null;
    $id('g203Form').reset();
    $id('g203PA').value = 'Not Verified';
    $id('g203FormTitle').textContent = t('Add fundraising opportunity','펀드레이징 기회 추가');
    $id('g203Submit').textContent = t('Save opportunity','기회 저장');
    $id('g203Cancel').hidden = true;
  }
  function csvExport() {
    const cols = ['gp','fund','target','raised','stage','close','paStatus','agent','lp','owner','next','due','source','verified','notes','updated'];
    const csv = [cols.join(','), ...rows.map(r => cols.map(k => '"' + String(r[k] ?? '').replace(/"/g,'""') + '"').join(','))].join('\r\n');
    const blob = new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'});
    download('Daishin_GP_Fundraising_Pipeline.csv',blob);
  }
  function excelExport() {
    const cols = [
      ['GP / Manager','GP / 운용사','gp'],['Fund Name / Strategy','펀드명 / 전략','fund'],
      ['Target Fund Size','목표 펀드 규모','target'],['Current Raised','현재 모집액','raised'],
      ['Fundraising Stage','모집 단계','stage'],['Expected Final Close','예상 최종 클로징','close'],
      ['PA Appointment Status','PA 선임 상태','paStatus'],['Placement Agent','Placement Agent','agent'],
      ['Target LPs / Investor Segment','목표 LP / 투자자 유형','lp'],['Relationship Owner','담당자','owner'],
      ['Next Action','다음 조치','next'],['Next Action Due Date','후속 조치 기한','due'],
      ['Source URL','출처 URL','source'],['Last Verified','최종 확인일','verified'],
      ['Evidence / Notes','근거 / 메모','notes'],['Last Updated','최종 수정','updated']
    ];
    const escXML = v => String(v ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&apos;');
    const ko = local(), title = ko ? 'GP 펀드레이징 파이프라인' : 'GP Fundraising Pipeline';
    const headers = cols.map(c=>`<Cell ss:StyleID="Header"><Data ss:Type="String">${escXML(ko?c[1]:c[0])}</Data></Cell>`).join('');
    const body = rows.map((r,i)=>'<Row>'+cols.map(c=>`<Cell ss:StyleID="${i%2?'Alt':'Body'}"><Data ss:Type="String">${escXML(r[c[2]]||'')}</Data></Cell>`).join('')+'</Row>').join('');
    const styles = '<Styles><Style ss:ID="Default" ss:Name="Normal"><Alignment ss:Vertical="Top" ss:WrapText="1"/><Font ss:FontName="Aptos" ss:Size="10"/></Style><Style ss:ID="Title"><Font ss:Bold="1" ss:Size="16" ss:Color="#FFFFFF"/><Interior ss:Color="#17365D" ss:Pattern="Solid"/></Style><Style ss:ID="Header"><Font ss:Bold="1" ss:Color="#FFFFFF"/><Interior ss:Color="#137B78" ss:Pattern="Solid"/><Alignment ss:WrapText="1"/></Style><Style ss:ID="Body"><Alignment ss:Vertical="Top" ss:WrapText="1"/></Style><Style ss:ID="Alt"><Interior ss:Color="#F1F5F9" ss:Pattern="Solid"/><Alignment ss:Vertical="Top" ss:WrapText="1"/></Style></Styles>';
    const xml='<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'+styles+'<Worksheet ss:Name="'+escXML(title)+'"><Table><Row><Cell ss:MergeAcross="'+(cols.length-1)+'" ss:StyleID="Title"><Data ss:Type="String">'+escXML(title)+'</Data></Cell></Row><Row>'+headers+'</Row>'+body+'</Table></Worksheet></Workbook>';
    download(ko?'Daishin_GP_Fundraising_Pipeline_KR.xls':'Daishin_GP_Fundraising_Pipeline_EN.xls',new Blob([xml],{type:'application/vnd.ms-excel;charset=utf-8'}));
  }
  function download(name, blob) {
    const u = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = u; a.download = name; a.click(); setTimeout(()=>URL.revokeObjectURL(u),2000);
  }
  function render() {
    if (!$id('g203Body')) return;
    const q = searchText.toLowerCase();
    const sf = $id('g203StageFilter').value, pf = $id('g203PAFilter').value;
    const visible = rows.filter(r => {
      const text = [r.gp,r.fund,r.agent,r.lp,r.owner,r.next,r.notes].join(' ').toLowerCase();
      return (!q || text.includes(q)) && (sf==='All stages'||r.stage===sf) && (pf==='All PA statuses'||r.paStatus===pf);
    }).sort((a,b)=>(b.updated||'').localeCompare(a.updated||''));
    const today = new Date().toISOString().slice(0,10);
    $id('g203Total').textContent = rows.length;
    $id('g203Active').textContent = rows.filter(r=>['Pre-marketing','Marketing','Fundraising Ongoing','First Close'].includes(r.stage)).length;
    $id('g203Unappointed').textContent = rows.filter(r=>['Not Verified','Not Appointed','Under Discussion'].includes(r.paStatus)).length;
    $id('g203Overdue').textContent = rows.filter(r=>r.due && r.due<today && r.stage!=='Fundraising Completed').length;
    $id('g203Body').innerHTML = visible.map(r=>`<tr>
      <td>${safe(r.gp)}</td><td>${safe(r.fund)}</td><td>${safe(r.target)}</td><td>${safe(r.raised)}</td>
      <td><span class="g203-pill">${safe(r.stage||'Unknown')}</span></td><td>${safe(r.close)}</td>
      <td>${safe(r.paStatus)}</td><td>${safe(r.agent)}</td><td>${safe(r.lp)}</td><td>${safe(r.owner)}</td>
      <td>${safe(r.next)}</td><td>${safe(r.due)}</td>
      <td>${r.source?`<a href="${safe(r.source)}" target="_blank" rel="noopener noreferrer">${t('Open source','출처 열기')}</a>`:''}</td>
      <td>${safe(r.verified)}</td><td>${safe(r.notes)}</td>
      <td class="g203-actions"><button class="btn" data-g203-edit="${safe(r.id)}">${t('Edit','수정')}</button> <button class="btn danger" data-g203-del="${safe(r.id)}">${t('Delete','삭제')}</button></td>
    </tr>`).join('') || `<tr><td colspan="16">${t('No fundraising opportunities recorded yet. Add only sourced or explicitly verified opportunities.','아직 등록된 펀드레이징 기회가 없습니다. 출처가 있거나 명시적으로 확인된 기회만 추가하세요.')}</td></tr>`;
    $id('g203Count').textContent = t(`Showing ${visible.length} of ${rows.length} records`,`전체 ${rows.length}건 중 ${visible.length}건 표시`);
    $id('gp203Tab').textContent = t('GP Fundraising','GP 펀드레이징');
  }
  function editRecord(id) {
    const r = rows.find(x=>x.id===id); if(!r) return;
    editingId=id;
    const map={GP:'gp',Fund:'fund',Target:'target',Raised:'raised',Stage:'stage',Close:'close',PA:'paStatus',Agent:'agent',LP:'lp',Owner:'owner',Next:'next',Due:'due',Source:'source',Verified:'verified',Notes:'notes'};
    Object.entries(map).forEach(([suffix,key])=>{ const el=$id('g203'+suffix); if(el) el.value=r[key]||''; });
    $id('g203FormTitle').textContent=t('Edit fundraising opportunity','펀드레이징 기회 수정');
    $id('g203Submit').textContent=t('Save changes','변경사항 저장');
    $id('g203Cancel').hidden=false;
    $id('g203View').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function bind() {
    $id('g203Form').addEventListener('submit',e=>{
      e.preventDefault();
      const r=readForm();
      if(!r.gp||!r.fund){alert(t('GP and Fund are required.','GP와 펀드명은 필수입니다.'));return;}
      if(editingId){const i=rows.findIndex(x=>x.id===editingId);if(i>=0)rows[i]=r;} else rows.unshift(r);
      save();resetForm();
    });
    $id('g203Cancel').onclick=resetForm;
    $id('g203Search').oninput=e=>{searchText=e.target.value;render()};
    $id('g203StageFilter').onchange=render;
    $id('g203PAFilter').onchange=render;
    $id('g203CSV').onclick=csvExport;
    $id('g203Excel').onclick=excelExport;
    $id('g203Backup').onclick=()=>download('Daishin_GP_Fundraising_Pipeline_Backup.json',new Blob([JSON.stringify({version:1,exported_at:new Date().toISOString(),records:rows},null,2)],{type:'application/json'}));
    $id('g203Import').onchange=async e=>{
      const f=e.target.files?.[0]; if(!f)return;
      try{
        const obj=JSON.parse(await f.text()), incoming=Array.isArray(obj)?obj:obj.records;
        if(!Array.isArray(incoming))throw new Error('JSON must contain a records array.');
        if(!confirm(t(`Import ${incoming.length} records? Matching IDs will be updated; other records will be retained.`,`기록 ${incoming.length}건을 가져올까요? 동일 ID는 갱신하고 나머지 기록은 유지합니다.`)))return;
        const map=new Map(rows.map(r=>[r.id,r]));
        incoming.forEach((r,i)=>{if(r&&typeof r==='object'){const id=r.id||('import_'+Date.now()+'_'+i);map.set(id,{...r,id});}});
        rows=[...map.values()];save();alert(t('Import completed.','가져오기가 완료되었습니다.'));
      }catch(err){alert(t('Import failed: ','가져오기 실패: ')+err.message);}
      finally{e.target.value='';}
    };
    $id('g203Body').addEventListener('click',e=>{
      const edit=e.target.closest('[data-g203-edit]'), del=e.target.closest('[data-g203-del]');
      if(edit)editRecord(edit.dataset.g203Edit);
      if(del&&confirm(t('Delete this record?','이 기록을 삭제할까요?'))){rows=rows.filter(r=>r.id!==del.dataset.g203Del);save();}
    });
    // Existing app language toggle runs first; refresh the injected labels after it completes.
    $id('langBtn')?.addEventListener('click',()=>setTimeout(()=>{injectUI();render()},0));
    // Hook into the existing tab navigation without replacing its handler.
    document.querySelectorAll('nav.tabs .tab').forEach(btn=>btn.addEventListener('click',()=>{
      if(btn.dataset.tab==='gp203'){
        document.querySelectorAll('nav.tabs .tab').forEach(x=>x.classList.toggle('active',x===btn));
        document.querySelectorAll('main .view').forEach(x=>x.hidden=x.id!=='gp203View');
        render();
      } else {
        const extra=$id('gp203View'); if(extra)extra.hidden=true;
        const extraTab=$id('gp203Tab'); if(extraTab)extraTab.classList.remove('active');
      }
    }));
  }
  function init() {
    injectStyles(); injectUI(); bind(); render();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',init);
  else init();
})();