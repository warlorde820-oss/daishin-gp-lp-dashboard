```javascript
        : 'Analysis pending. Click Run Matching Analysis.') +
      '</td></tr>';

    $('m41Count').textContent = '';

    $('m41Detail').innerHTML = '<h3>' +
      (kr ? '후보별 평가 상세' : 'Candidate Assessment Details') +
      '</h3><p class="m41-note">' +
      (kr
        ? '분석 후 후보 행을 선택하면 점수와 산출 근거를 확인할 수 있습니다.'
        : 'After analysis, select a candidate row to review its score and rationale.') +
      '</p>';
  }

  function analyze() {
    direction = $('m41Direction').value;
    primaryRecord = selected();

    if (!primaryRecord) return;

    const candidates = direction === 'gp' ? DATA.lps : DATA.gps;
    const query = norm($('m41Filter').value);

    results = candidates.map(candidate => {
      const gp = direction === 'gp' ? primaryRecord : candidate;
      const lp = direction === 'gp' ? candidate : primaryRecord;

      return {
        candidate,
        gp,
        lp,
        assessment: evaluate(gp, lp)
      };
    }).filter(item => {
      if (!query) return true;

      const record = item.candidate;
      const text = direction === 'gp'
        ? [
            lpName(record),
            lpDisplayName(record),
            get(record, ['LP Name (KR)', 'Institution Type']),
            lpStrategy(record),
            lpGeo(record)
          ].join(' ')
        : [
            gpName(record),
            gpDisplayName(record),
            gpStrategy(record),
            gpGeo(record)
          ].join(' ');

      return norm(text).includes(query);
    }).sort((a, b) =>
      b.assessment.score - a.assessment.score ||
      b.assessment.knownWeight - a.assessment.knownWeight
    );

    selectedDetailIndex = null;
    renderResults();
  }

  function renderResults() {
    const kr = isKorean();
    const mainName = direction === 'gp'
      ? gpDisplayName(primaryRecord)
      : lpDisplayName(primaryRecord);
    const candidateType = direction === 'gp' ? 'LP' : 'GP';

    $('m41TopTitle').textContent = kr
      ? `${mainName} 기준 상위 ${candidateType} 후보`
      : `Top ${candidateType} Candidates for ${mainName}`;

    $('m41ResultsTitle').textContent = kr
      ? (direction === 'gp' ? 'LP 매칭 후보 순위' : 'GP 매칭 후보 순위')
      : (direction === 'gp' ? 'LP Candidate Ranking' : 'GP Candidate Ranking');

    $('m41Count').textContent = kr
      ? `${results.length}개 후보 평가`
      : `${results.length} candidates assessed`;

    $('m41Top').innerHTML = results.length
      ? results.slice(0, 5).map((item, i) => {
          const name = direction === 'gp'
            ? lpDisplayName(item.candidate)
            : gpDisplayName(item.candidate);

          return `<div class="m41-row">
            <span>${i + 1}. ${esc(name)}</span>
            <b>${item.assessment.score}/100</b>
          </div>`;
        }).join('')
      : (kr ? '검색 조건에 맞는 후보가 없습니다.' : 'No candidates match the search.');

    const headers = kr
      ? ['순위','후보','총점','전략','지역','기관 유형','데이터 범위']
      : ['Rank','Candidate','Total Score','Strategy','Geography','Institution Type','Data Coverage'];

    const headCells = $('m41Rows').closest('table').querySelectorAll('thead th');
    headCells.forEach((cell, i) => {
      if (headers[i]) cell.textContent = headers[i];
    });

    $('m41Rows').innerHTML = results.map((item, i) => {
      const a = item.assessment;
      const name = direction === 'gp'
        ? lpDisplayName(item.candidate)
        : gpDisplayName(item.candidate);

      const strategy = a.parts[0].result;
      const geo = a.parts[1].result;
      const type = a.parts[2].result;

      return `<tr data-m41-index="${i}">
        <td>${i + 1}</td>
        <td>
          <b>${esc(name)}</b><br>
          <span class="m41-note">${esc(
            direction === 'gp'
              ? get(item.candidate, ['Institution Type'])
              : get(item.candidate, ['HQ Country', 'HQ City'])
          )}</span>
        </td>
        <td>
          <span class="m41-score">${a.score}</span>/100
          <div class="m41-track"><span style="width:${a.score}%"></span></div>
        </td>
        <td>${strategy.score}/100</td>
        <td>${geo.score}/100</td>
        <td>${type.score}/100</td>
        <td><span class="m41-pill">${a.coverage} · ${a.knownWeight}%</span></td>
      </tr>`;
    }).join('') || `<tr><td colspan="7">${kr ? '후보가 없습니다.' : 'No candidates found.'}</td></tr>`;

    if (selectedDetailIndex !== null && results[selectedDetailIndex]) {
      detail(selectedDetailIndex);
    }
  }

  function refreshDisplayedNames() {
    if (!results.length || !primaryRecord) return;

    // Re-render the already calculated results without recalculating scores.
    // This updates names in the top-candidate list, ranking table and detail view.
    renderResults();
  }

  function detail(index) {
    const item = results[index];
    if (!item) return;

    selectedDetailIndex = index;

    const kr = isKorean();
    const a = item.assessment;

    const name = direction === 'gp'
      ? lpDisplayName(item.candidate)
      : gpDisplayName(item.candidate);

    const breakdown = a.parts.map(part => {
      const label = kr ? part.label : ({
        '투자 전략 적합성': 'Investment Strategy Fit',
        '지역 적합성': 'Geographic Fit',
        'LP 기관 유형': 'LP Institution Type',
        '데이터 완성도': 'Data Completeness',
        'Fundraising 진행 단계': 'Fundraising Stage'
      }[part.label] || part.label);

      return `
        <div class="m41-breakdown">
          <span>${esc(label)} (${part.weight}%)</span>
          <div class="m41-track"><span style="width:${part.result.score}%"></span></div>
          <b>${part.result.score}</b>
        </div>
        <p class="m41-note">${esc(part.result.note)}</p>
      `;
    }).join('');

    const gpSource = get(item.gp, ['Homepage', 'Website', 'Source']);
    const lpSource = get(item.lp, ['Homepage', 'Website', 'Source / Contact Page']);

    $('m41Detail').innerHTML = `
      <h3>${esc(name)} · ${a.score}/100</h3>
      <p class="m41-note">${kr ? '데이터 범위' : 'Data Coverage'}: ${a.coverage} (${a.knownWeight}% ${kr ? '가중치 항목 정보 확인' : 'of weighted fields available'})</p>
      ${breakdown}
      <div class="m41-detail">
        <div><b>${kr ? 'GP 전략' : 'GP Strategy'}</b>${esc(gpStrategy(item.gp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'GP 지역' : 'GP Geography'}</b>${esc(gpGeo(item.gp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'LP 투자 성향' : 'LP Investment Appetite'}</b>${esc(lpStrategy(item.lp) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'LP 기관 유형' : 'LP Institution Type'}</b>${esc(get(item.lp, ['Institution Type']) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>LP AUM</b>${esc(get(item.lp, ['Institutional AUM', 'Total AUM / FUM', 'AUM (USD)']) || (kr ? '미기록' : 'Not recorded'))}</div>
        <div><b>${kr ? 'GP 출처' : 'GP Source'}</b>${gpSource ? `<a href="${esc(gpSource)}" target="_blank" rel="noopener noreferrer">${kr ? '출처 열기' : 'Open Source'}</a>` : (kr ? '미기록' : 'Not recorded')}</div>
        <div><b>${kr ? 'LP 출처' : 'LP Source'}</b>${lpSource ? `<a href="${esc(lpSource)}" target="_blank" rel="noopener noreferrer">${kr ? '출처 열기' : 'Open Source'}</a>` : (kr ? '미기록' : 'Not recorded')}</div>
      </div>
      <p class="m41-note">${kr
        ? '점수는 공개 기록의 텍스트 기반 선별 지표입니다. 투자 위임·티켓·페이스·의사결정 권한은 별도 검증이 필요합니다.'
        : 'Scores are text-based screening indicators from recorded information. Mandates, ticket size, pacing and decision authority require separate verification.'}</p>
    `;
  }

  function csv() {
    if (!results.length) {
      const kr = isKorean();
      return alert(kr
        ? '먼저 매칭 분석을 실행해 주세요.'
        : 'Please run the matching analysis first.');
    }

    const mainName = direction === 'gp'
      ? gpDisplayName(primaryRecord)
      : lpDisplayName(primaryRecord);

    const headers = [
      'Rank','Primary Entity','Candidate','Total Score',
      'Strategy Score','Geography Score','Institution Profile Score',
      'Data Quality Score','Fundraising Readiness Score',
      'Data Coverage','Known Weight %','Assessment Notes'
    ];

    const rows = [headers];

    results.forEach((item, i) => {
      const a = item.assessment;
      const candidate = direction === 'gp'
        ? lpDisplayName(item.candidate)
        : gpDisplayName(item.candidate);

      rows.push([
        i + 1,
        mainName,
        candidate,
        a.score,
        ...a.parts.map(part => part.result.score),
        a.coverage,
        a.knownWeight,
        a.parts.map(part => `${part.label}: ${part.result.note}`).join(' | ')
      ]);
    });

    const quote = value => `"${String(value ?? '').replace(/"/g, '""')}"`;
    const content = '\ufeff' + rows.map(row => row.map(quote).join(',')).join('\r\n');
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');

    link.href = url;
    link.download = 'Daishin_GP_LP_Matching_4_1.csv';

    document.body.appendChild(link);
    link.click();
    link.remove();

    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }  function applyModuleLanguage() {
    const kr = isKorean();
    const selector = $('m41Primary');

    if (selector) {
      const selectedIndex = selector.value;
      const records = direction === 'gp' ? DATA.gps : DATA.lps;
      const label = direction === 'gp' ? gpDisplayName : lpDisplayName;

      selector.innerHTML = records.map((row, i) =>
        `<option value="${i}">${esc(label(row) || `Unnamed ${i + 1}`)}</option>`
      ).join('');

      if (selectedIndex !== '') selector.value = selectedIndex;
    }

    const box = $('matching40Panel');

    if (box) {
      const set = (id, value) => {
        const el = $(id);
        if (el) el.textContent = value;
      };

      set('m41Analyze', kr ? '매칭 분석 실행' : 'Run Matching Analysis');
      set('m41Export', kr ? '결과 CSV 다운로드' : 'Download Results CSV');
      set('m41TopTitle', kr ? '상위 매칭 후보' : 'Top Matching Candidates');

      set('m41ResultsTitle', kr
        ? (direction === 'gp' ? 'LP 매칭 후보 순위' : 'GP 매칭 후보 순위')
        : (direction === 'gp' ? 'LP Candidate Ranking' : 'GP Candidate Ranking'));

      const sub = box.querySelector(':scope > .sub');

      if (sub) sub.textContent = kr
        ? 'GP·LP 디렉터리와 Fundraising Pipeline을 결합한 후보 선별. 평가 점수와 데이터 범위, 산출 근거를 함께 제공합니다.'
        : 'Screens GP–LP candidates using the GP/LP directory and Fundraising Pipeline, with scores, data coverage and assessment rationale.';

      const labels = box.querySelectorAll('.m41-controls label');
      const labelsKo = ['매칭 방향','기준 GP / LP','후보 검색'];
      const labelsEn = ['Matching Direction','Primary GP / LP','Search Candidates'];

      labels.forEach((el, i) => {
        el.textContent = kr ? labelsKo[i] : labelsEn[i];
      });

      const dir = $('m41Direction');

      if (dir) {
        dir.options[0].textContent = kr
          ? 'GP 선택 → 적합 LP 찾기'
          : 'Select GP → Find Suitable LPs';

        dir.options[1].textContent = kr
          ? 'LP 선택 → 적합 GP 찾기'
          : 'Select LP → Find Suitable GPs';
      }

      const filter = $('m41Filter');

      if (filter) {
        filter.placeholder = kr
          ? '이름, 전략, 지역 검색'
          : 'Search by name, strategy or region';
      }

      const cards = box.querySelectorAll('.m41-card');
      const weight = cards[1];

      if (weight) {
        const heading = weight.querySelector('h3');

        if (heading) {
          heading.textContent = kr ? '평가 가중치' : 'Assessment Weights';
        }

        const ko = [
          '투자 전략 적합성',
          '지역 적합성',
          'LP 기관 유형',
          '데이터 완성도',
          'Fundraising 진행 단계'
        ];

        const en = [
          'Investment Strategy Fit',
          'Geographic Fit',
          'LP Institution Type',
          'Data Completeness',
          'Fundraising Stage'
        ];

        weight.querySelectorAll('.m41-row span').forEach((el, i) => {
          if (ko[i]) el.textContent = kr ? ko[i] : en[i];
        });

        const note = weight.querySelector('.m41-note');

        if (note) note.textContent = kr
          ? '미확인 항목은 0점이며 데이터 범위에 별도 반영됩니다. 높은 점수는 투자 가능성이나 LP의 투자 의사를 의미하지 않습니다.'
          : 'Unverified items receive zero points and are reflected separately in data coverage. A high score does not indicate investment capacity or LP intent.';
      }

      const heads = box.querySelectorAll('.m41-table thead th');
      const kh = ['순위','후보','총점','전략','지역','기관 유형','데이터 범위'];
      const eh = ['Rank','Candidate','Total Score','Strategy','Geography','Institution Type','Data Coverage'];

      heads.forEach((el, i) => {
        if (kh[i]) el.textContent = kr ? kh[i] : eh[i];
      });

      if (!results.length) resetResults();
    }

    refreshDisplayedNames();

    // PA CRM translation. Does not modify CRM records or storage.
    const crm = $('crmView');
    if (!crm) return;

    const pairs = [
      ['PA Mandate & Relationship CRM','PA 위임 및 관계 CRM'],
      ['Track prospective and signed PA mandates. Records are saved in this browser using local storage; export a backup before changing devices or clearing browser data.','잠재 및 체결된 PA 위임을 관리합니다. 기록은 이 브라우저의 로컬 저장소에 저장되므로 기기를 변경하거나 브라우저 데이터를 삭제하기 전에 백업하세요.'],
      ['GP / Manager','GP / 운용사'],
      ['Pipeline stage','파이프라인 단계'],
      ['Primary contact / role','주요 연락처 / 직책'],
      ['Last interaction','최근 접촉일'],
      ['Next action / due date','다음 조치 / 기한'],
      ['Owner','담당자'],
      ['Evidence / notes','근거 / 메모'],
      ['Add CRM record','CRM 기록 추가'],
      ['Cancel edit','수정 취소'],
      ['Export CRM CSV','CRM CSV 내보내기'],
      ['Download CRM backup','CRM 백업 다운로드'],
      ['Import backup','백업 가져오기'],
      ['Stage','단계'],
      ['Contact','연락처'],
      ['Next action','다음 조치'],
      ['Actions','작업'],
      ['Select date','날짜 선택'],
      ['Name, title (public / verified information only)','이름, 직책 (공개·검증된 정보만)'],
      ['e.g. Confirm Korea mandate scope · 2027-01-15','예: 한국 위임 범위 확인 · 2027-01-15'],
      ['Internal owner','내부 담당자'],
      ['Record source, date, mandate evidence and follow-up context. Separate confirmed facts from hypotheses.','출처, 날짜, 위임 근거 및 후속 조치 내용을 기록하세요. 확인된 사실과 가설을 구분하세요.'],
      ['Target identified','타깃 확인'],
      ['Initial research','초기 조사'],
      ['Contact identified','연락처 확인'],
      ['Initial outreach','초기 접촉'],
      ['Meeting','미팅'],
      ['Due diligence','실사'],
      ['PA proposal','PA 제안'],
      ['Mandate negotiation','위임 협상'],
      ['Mandate signed','위임 계약 체결'],
      ['LP fundraising','LP 펀드레이징'],
      ['On hold','보류'],
      ['Closed - not proceeding','종료 - 진행 안 함']
    ];

    const toKo = new Map(pairs);
    const toEn = new Map(pairs.map(([en, ko]) => [ko, en]));

    const walker = document.createTreeWalker(crm, NodeFilter.SHOW_TEXT);
    const nodes = [];

    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach(node => {
      const raw = node.nodeValue;
      const trimmed = raw.trim();

      if (!trimmed) return;

      const mapped = kr ? toKo.get(trimmed) : toEn.get(trimmed);

      if (mapped) {
        node.nodeValue = raw.replace(trimmed, mapped);
      }
    });

    crm.querySelectorAll('input,textarea').forEach(el => {
      const placeholders = [
        ['Select date','날짜 선택'],
        ['Name, title (public / verified information only)','이름, 직책 (공개·검증된 정보만)'],
        ['e.g. Confirm Korea mandate scope · 2027-01-15','예: 한국 위임 범위 확인 · 2027-01-15'],
        ['Internal owner','내부 담당자'],
        ['Record source, date, mandate evidence and follow-up context. Separate confirmed facts from hypotheses.','출처, 날짜, 위임 근거 및 후속 조치 내용을 기록하세요. 확인된 사실과 가설을 구분하세요.']
      ];

      const found = placeholders.find(([en, ko]) =>
        el.placeholder === en || el.placeholder === ko
      );

      if (found) {
        el.placeholder = kr ? found[1] : found[0];
      }
    });

    const th = crm.querySelectorAll('table thead th');

    const khcrm = [
      'GP / 운용사','단계','연락처','최근 접촉일',
      '다음 조치','담당자','근거 / 메모','작업'
    ];

    const ehcrm = [
      'GP / Manager','Stage','Contact','Last interaction',
      'Next action','Owner','Evidence / notes','Actions'
    ];

    th.forEach((el, i) => {
      if (khcrm[i]) el.textContent = kr ? khcrm[i] : ehcrm[i];
    });

    const submit = $('crmSubmit');

    if (submit) {
      submit.textContent = kr
        ? (submit.dataset.editing === '1' ? '변경사항 저장' : 'CRM 기록 추가')
        : (submit.dataset.editing === '1' ? 'Save changes' : 'Add CRM record');
    }

    const cancel = $('crmCancel');

    if (cancel) {
      cancel.textContent = kr ? '수정 취소' : 'Cancel edit';
    }
  }

  function init() {
    if (
      typeof DATA === 'undefined' ||
      !DATA ||
      !Array.isArray(DATA.gps) ||
      !Array.isArray(DATA.lps)
    ) {
      console.error(`[GP-LP Matching ${VERSION}] DATA.gps / DATA.lps not found; verify script order.`);
      return;
    }

    if (!$('matchView')) {
      console.error(`[GP-LP Matching ${VERSION}] #matchView not found.`);
      return;
    }

    styles();
    panel();
    populate();
    applyModuleLanguage();

    // Observe the main dashboard language toggle.
    const languageObserver = new MutationObserver(() => {
      applyModuleLanguage();
    });

    languageObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['lang']
    });

    const languageButton = $('langBtn');
    if (languageButton) {
      const buttonObserver = new MutationObserver(() => applyModuleLanguage());
      buttonObserver.observe(languageButton, { childList: true, characterData: true, subtree: true });
    }
    document.addEventListener('daishin:languagechange', applyModuleLanguage);

    // Input changes clear stale results; they do not calculate scores.
    $('m41Direction').addEventListener('change', () => {
      populate();
      resetResults();
    });

    $('m41Primary').addEventListener('change', resetResults);
    $('m41Filter').addEventListener('input', resetResults);

    // The analysis button is always enabled and is the only scoring trigger.
    $('m41Analyze').disabled = false;
    $('m41Analyze').addEventListener('click', analyze);

    $('m41Export').addEventListener('click', csv);

    $('m41Rows').addEventListener('click', event => {
      const row = event.target.closest('[data-m41-index]');
      if (row) detail(Number(row.dataset.m41Index));
    });

    resetResults();

    console.info(
      `[GP-LP Matching ${VERSION}] Initialized: ${DATA.gps.length} GPs / ${DATA.lps.length} LPs`
    );
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
